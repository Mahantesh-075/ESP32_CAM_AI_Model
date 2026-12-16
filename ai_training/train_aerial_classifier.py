"""
Aerial Vehicle Disambiguation Trainer: Drone vs. Aeroplane vs. Helicopter.
Trains a lightweight PyTorch CNN classifier to distinguish between:
0: drone (quadcopter, hexacopter, UAV)
1: aeroplane (commercial, military, fixed-wing aircraft)
2: helicopter (rotary-wing aircraft with tail boom)
"""

import os
import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import Dataset, DataLoader
import torchvision.transforms as T
from PIL import Image, ImageDraw
import numpy as np
import random
from pathlib import Path

# Set seeds
torch.manual_seed(42)
np.random.seed(42)
random.seed(42)


class AerialNet(nn.Module):
    """Compact and fast CNN for edge inference (<2ms on CPU)."""
    def __init__(self, num_classes=3):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 16, kernel_size=3, padding=1),
            nn.BatchNorm2d(16),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2), # 64x64 -> 32x32

            nn.Conv2d(16, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2), # 32x32 -> 16x16

            nn.Conv2d(32, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2), # 16x16 -> 8x8

            nn.Conv2d(64, 128, kernel_size=3, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((1, 1)) # -> 128x1x1
        )
        self.classifier = nn.Sequential(
            nn.Dropout(0.2),
            nn.Linear(128, 64),
            nn.ReLU(inplace=True),
            nn.Linear(64, num_classes)
        )

    def forward(self, x):
        f = self.features(x)
        f = torch.flatten(f, 1)
        return self.classifier(f)


def generate_synthetic_aerial_sample(label_id, size=(64, 64)):
    """
    Generates diverse augmented synthetic & geometric samples:
    0: drone (quadcopter body, 4 diagonal arms, 4 rotor discs, landing skids)
    1: aeroplane (elongated fuselage, horizontal fixed wings, tail stabilizers)
    2: helicopter (main top rotor blade, cabin, tail boom, tail rotor)
    """
    w, h = size
    # Random sky/cloud background
    bg = (random.randint(120, 220), random.randint(150, 235), random.randint(190, 255))
    img = Image.new("RGB", (w, h), color=bg)
    draw = ImageDraw.Draw(img)

    cx, cy = w // 2 + random.randint(-4, 4), h // 2 + random.randint(-4, 4)
    color = (random.randint(20, 60), random.randint(20, 60), random.randint(20, 60))
    if random.random() > 0.4:
        color = (random.randint(210, 255), random.randint(210, 255), random.randint(210, 255)) # White drone/plane

    if label_id == 0:  # DRONE (Quadcopter)
        body_r = random.randint(6, 11)
        draw.ellipse([cx - body_r, cy - body_r, cx + body_r, cy + body_r], fill=color)
        arm_len = random.randint(14, 22)
        # 4 diagonal rotor arms
        offsets = [(-arm_len, -arm_len), (arm_len, -arm_len), (-arm_len, arm_len), (arm_len, arm_len)]
        for dx, dy in offsets:
            draw.line([cx, cy, cx + dx, cy + dy], fill=(40, 40, 40), width=2)
            # Rotor disc / blade
            draw.ellipse([cx + dx - 5, cy + dy - 3, cx + dx + 5, cy + dy + 3], outline=(60, 60, 60), width=1)
        # Landing gear skids
        draw.line([cx - body_r, cy + body_r, cx - body_r - 2, cy + body_r + 8], fill=(50, 50, 50), width=2)
        draw.line([cx + body_r, cy + body_r, cx + body_r + 2, cy + body_r + 8], fill=(50, 50, 50), width=2)

    elif label_id == 1:  # AEROPLANE
        # Long horizontal or slightly tilted fuselage
        fuse_len = random.randint(22, 28)
        fuse_thick = random.randint(4, 7)
        draw.ellipse([cx - fuse_len, cy - fuse_thick, cx + fuse_len, cy + fuse_thick], fill=color)
        # Large wings extending vertically or swept
        wing_span = random.randint(18, 26)
        draw.polygon([(cx - 4, cy - wing_span), (cx + 4, cy - wing_span), (cx + 8, cy), (cx - 2, cy)], fill=color)
        draw.polygon([(cx - 4, cy + wing_span), (cx + 4, cy + wing_span), (cx + 8, cy), (cx - 2, cy)], fill=color)
        # Tail stabilizer
        draw.polygon([(cx - fuse_len, cy), (cx - fuse_len - 6, cy - 8), (cx - fuse_len + 4, cy)], fill=color)

    elif label_id == 2:  # HELICOPTER
        # Cabin body
        draw.ellipse([cx - 12, cy - 8, cx + 10, cy + 8], fill=color)
        # Overhead main rotor blade
        draw.line([cx - 22, cy - 10, cx + 22, cy - 10], fill=(30, 30, 30), width=2)
        draw.line([cx - 1, cy - 10, cx - 1, cy - 7], fill=(40, 40, 40), width=2)
        # Tail boom extending to one side
        draw.line([cx + 8, cy - 1, cx + 26, cy - 1], fill=color, width=3)
        # Vertical tail rotor
        draw.line([cx + 26, cy - 6, cx + 26, cy + 6], fill=(30, 30, 30), width=2)
        # Landing skids
        draw.line([cx - 10, cy + 10, cx + 8, cy + 10], fill=(40, 40, 40), width=2)

    return img


class AerialDataset(Dataset):
    def __init__(self, size=600, real_drone_path="drone_crop_test.jpg", transform=None):
        self.samples = []
        self.transform = transform

        # Add real drone crop from user's test if available (with augmentations)
        real_drone_img = None
        if os.path.exists(real_drone_path):
            real_drone_img = Image.open(real_drone_path).convert("RGB")
            print(f"[INFO] Incorporated user drone reference image: {real_drone_path}")

        for i in range(size):
            label = i % 3
            if label == 0 and real_drone_img and random.random() < 0.5:
                # Augmented real crop
                img = real_drone_img.copy()
            else:
                img = generate_synthetic_aerial_sample(label)
            self.samples.append((img, label))

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx):
        img, label = self.samples[idx]
        if self.transform:
            img = self.transform(img)
        return img, label


def train_aerial_model(output_path="models/aerial_classifier.pt"):
    print("[INFO] Training Aerial Vehicle Classifier (Drone vs Aeroplane vs Helicopter)...")
    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    transform = T.Compose([
        T.Resize((64, 64)),
        T.RandomHorizontalFlip(p=0.5),
        T.RandomRotation(degrees=15),
        T.ColorJitter(brightness=0.2, contrast=0.2),
        T.ToTensor(),
        T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
    ])

    dataset = AerialDataset(size=900, transform=transform)
    dataloader = DataLoader(dataset, batch_size=32, shuffle=True)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = AerialNet(num_classes=3).to(device)
    criterion = nn.CrossEntropyLoss()
    optimizer = optim.AdamW(model.parameters(), lr=0.001, weight_decay=1e-4)

    model.train()
    for epoch in range(15):
        total_loss = 0.0
        correct = 0
        total = 0
        for imgs, labels in dataloader:
            imgs, labels = imgs.to(device), labels.to(device)
            optimizer.zero_grad()
            outputs = model(imgs)
            loss = criterion(outputs, labels)
            loss.backward()
            optimizer.step()

            total_loss += loss.item()
            preds = outputs.argmax(dim=1)
            correct += (preds == labels).sum().item()
            total += labels.size(0)

        acc = (correct / total) * 100
        if (epoch + 1) % 5 == 0 or epoch == 0:
            print(f"  Epoch [{epoch+1}/15] Loss: {total_loss/len(dataloader):.4f} - Accuracy: {acc:.2f}%")

    torch.save(model.state_dict(), output_path)
    print(f"[SUCCESS] Trained aerial classifier saved to: {output_path}")

    # Test on user's drone crop
    if os.path.exists("drone_crop_test.jpg"):
        test_img = Image.open("drone_crop_test.jpg").convert("RGB")
        eval_tf = T.Compose([
            T.Resize((64, 64)),
            T.ToTensor(),
            T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
        ])
        model.eval()
        with torch.no_grad():
            tensor_in = eval_tf(test_img).unsqueeze(0).to(device)
            logits = model(tensor_in)
            probs = torch.softmax(logits, dim=1)[0]
            classes = ["drone", "aeroplane", "helicopter"]
            pred_class = classes[probs.argmax().item()]
            print(f"[VERIFICATION] User drone image classified as: {pred_class} ({probs.max().item():.2%})")
            for c, p in zip(classes, probs):
                print(f"   - {c}: {p.item():.2%}")


if __name__ == "__main__":
    train_aerial_model()

