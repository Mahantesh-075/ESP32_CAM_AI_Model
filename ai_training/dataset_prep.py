"""
Dataset Preparation and Formatting Utility for ESP32-CAM OV3660 Detection.
Supports converting Kaggle annotations to normalized YOLO format,
mapping classes, and preparing training/validation splits.
"""

import os
import sys
import glob
import shutil
import random
import xml.etree.ElementTree as ET
from pathlib import Path
from PIL import Image, ImageDraw

CLASSES = ["person", "hand", "drone", "airplane", "bottle", "cup", "chair", "bag"]
CLASS_TO_ID = {name: i for i, name in enumerate(CLASSES)}


def create_directory_structure(base_dir="dataset"):
    """Creates the YOLO standard dataset directory structure."""
    paths = [
        os.path.join(base_dir, "images", "train"),
        os.path.join(base_dir, "images", "val"),
        os.path.join(base_dir, "images", "test"),
        os.path.join(base_dir, "labels", "train"),
        os.path.join(base_dir, "labels", "val"),
        os.path.join(base_dir, "labels", "test"),
    ]
    for p in paths:
        os.makedirs(p, exist_ok=True)
    print(f"[INFO] Created directory structure in '{base_dir}'")
    return base_dir


def convert_voc_xml_to_yolo(xml_path, img_width, img_height):
    """Converts a Pascal VOC XML annotation file to YOLO format list of tuples."""
    tree = ET.parse(xml_path)
    root = tree.getroot()
    yolo_labels = []

    for obj in root.iter("object"):
        class_name = obj.find("name").text.lower().strip()
        if class_name not in CLASS_TO_ID:
            # Map aliases
            alias_map = {
                "uav": "drone",
                "quadcopter": "drone",
                "palm": "hand",
                "aeroplane": "airplane",
                "plane": "airplane",
                "backpack": "bag",
                "handbag": "bag"
            }
            class_name = alias_map.get(class_name, None)
            if not class_name or class_name not in CLASS_TO_ID:
                continue

        class_id = CLASS_TO_ID[class_name]
        bndbox = obj.find("bndbox")
        xmin = float(bndbox.find("xmin").text)
        ymin = float(bndbox.find("ymin").text)
        xmax = float(bndbox.find("xmax").text)
        ymax = float(bndbox.find("ymax").text)

        # Normalize coordinates
        x_center = ((xmin + xmax) / 2.0) / img_width
        y_center = ((ymin + ymax) / 2.0) / img_height
        width = (xmax - xmin) / img_width
        height = (ymax - ymin) / img_height

        # Clip values to 0.0 - 1.0
        x_center = max(0.0, min(1.0, x_center))
        y_center = max(0.0, min(1.0, y_center))
        width = max(0.0, min(1.0, width))
        height = max(0.0, min(1.0, height))

        yolo_labels.append(f"{class_id} {x_center:.6f} {y_center:.6f} {width:.6f} {height:.6f}")

    return yolo_labels


def generate_synthetic_samples(base_dir="dataset", count_train=40, count_val=10):
    """
    Generates synthetic QVGA (320x240) training and validation samples
    for immediate training verification and pipeline testing.
    """
    create_directory_structure(base_dir)
    print(f"[INFO] Generating {count_train} train and {count_val} val synthetic samples...")

    color_map = {
        0: (60, 100, 240),   # person
        1: (240, 180, 140),  # hand
        2: (220, 50, 50),    # drone
        3: (180, 180, 220),  # airplane
        4: (50, 200, 50),    # bottle
        5: (220, 200, 50),   # cup
        6: (150, 100, 50),   # chair
        7: (200, 100, 220),  # bag
    }

    for split, count in [("train", count_train), ("val", count_val)]:
        img_dir = os.path.join(base_dir, "images", split)
        lbl_dir = os.path.join(base_dir, "labels", split)

        for i in range(count):
            w, h = 320, 240
            bg_color = (random.randint(20, 60), random.randint(20, 60), random.randint(20, 60))
            img = Image.new("RGB", (w, h), color=bg_color)
            draw = ImageDraw.Draw(img)

            # Random noise background elements
            for _ in range(15):
                x1 = random.randint(0, w)
                y1 = random.randint(0, h)
                x2 = x1 + random.randint(5, 40)
                y2 = y1 + random.randint(5, 40)
                draw.rectangle([x1, y1, x2, y2], fill=(random.randint(30, 80), random.randint(30, 80), random.randint(30, 80)))

            num_objects = random.randint(1, 3)
            labels = []

            for _ in range(num_objects):
                class_id = random.choice([0, 1, 2, 4, 7]) # person, hand, drone, bottle, bag
                obj_w = random.randint(30, 90)
                obj_h = random.randint(30, 90)
                obj_x = random.randint(10, w - obj_w - 10)
                obj_y = random.randint(10, h - obj_h - 10)

                # Draw shape for object
                col = color_map[class_id]
                if class_id == 2:  # Drone shape (cross/quadcopter style)
                    draw.ellipse([obj_x, obj_y, obj_x + obj_w, obj_y + obj_h], fill=col)
                    draw.line([obj_x, obj_y, obj_x + obj_w, obj_y + obj_h], fill=(255, 255, 255), width=2)
                    draw.line([obj_x, obj_y + obj_h, obj_x + obj_w, obj_y], fill=(255, 255, 255), width=2)
                elif class_id == 4:  # Bottle shape
                    draw.rectangle([obj_x + obj_w//4, obj_y, obj_x + 3*obj_w//4, obj_y + obj_h], fill=col)
                else:
                    draw.rectangle([obj_x, obj_y, obj_x + obj_w, obj_y + obj_h], fill=col)

                # Normalized YOLO format
                x_center = (obj_x + obj_w / 2.0) / w
                y_center = (obj_y + obj_h / 2.0) / h
                nw = obj_w / float(w)
                nh = obj_h / float(h)
                labels.append(f"{class_id} {x_center:.6f} {y_center:.6f} {nw:.6f} {nh:.6f}")

            # Save image
            img_path = os.path.join(img_dir, f"sample_{split}_{i:04d}.jpg")
            img.save(img_path, "JPEG", quality=90)

            # Save label
            lbl_path = os.path.join(lbl_dir, f"sample_{split}_{i:04d}.txt")
            with open(lbl_path, "w") as f:
                f.write("\n".join(labels) + "\n")

    print(f"[SUCCESS] Synthetic dataset generated with {count_train} train and {count_val} val images.")


if __name__ == "__main__":
    generate_synthetic_samples()

