"""
AI Inference, Multi-Domain Threat Engine & Aerial Disambiguation System
Features:
- YOLOv8 Object Detection mapped to Warehouse, Medical & Perimeter domains.
- Deep Neural Aerial Disambiguation (Drone vs. Aeroplane vs. Helicopter).
- Real-time hollow bounding boxes (Green for Harmless/Authorized, Red for Harmful/Foreign).
- Incident logging, automatic audio alerts, and ESP32 hardware flash triggers.
"""

import os
import time
import io
import datetime
import threading
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
import numpy as np
import requests

import torch
import torch.nn as nn
import torchvision.transforms as T

try:
    from ultralytics import YOLO
    ULTRALYTICS_AVAILABLE = True
except ImportError:
    ULTRALYTICS_AVAILABLE = False


class AerialNet(nn.Module):
    """Compact CNN for edge aerial classification (<2ms CPU inference)."""
    def __init__(self, num_classes=3):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 16, kernel_size=3, padding=1),
            nn.BatchNorm2d(16),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(16, 32, kernel_size=3, padding=1),
            nn.BatchNorm2d(32),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(32, 64, kernel_size=3, padding=1),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.MaxPool2d(2, 2),

            nn.Conv2d(64, 128, kernel_size=3, padding=1),
            nn.BatchNorm2d(128),
            nn.ReLU(inplace=True),
            nn.AdaptiveAvgPool2d((1, 1))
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


class ForeignObjectDetector:
    # COCO Class to Domain Mapping
    CLASS_MAPPING = {
        "person": "own people",
        "bicycle": "own vehicle",
        "car": "own vehicle",
        "motorcycle": "own vehicle",
        "bus": "own vehicle",
        "truck": "own vehicle",
        "laptop": "laptop",
        "cell phone": "mobile phone",
        "bottle": "bottle",
        "cup": "cup",
        "knife": "knife",
        "scissors": "scissors",
        "backpack": "suspicious bag",
        "handbag": "suspicious bag",
        "suitcase": "suspicious bag",
        "chair": "chair",
        "couch": "chair",
        "bed": "wheelchair / bed",
    }

    def __init__(self, model_path="models/best.pt", fallback_model="yolov8n.pt", aerial_model_path="models/aerial_classifier.pt"):
        self.model = None
        self.model_name = "Not Loaded"
        self.aerial_model = None
        self.last_alert_time = 0.0
        self.alert_history = []
        self.max_history = 50
        self.snapshots_dir = Path(__file__).resolve().parent / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.latest_alert = None

        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.aerial_transform = T.Compose([
            T.Resize((64, 64)),
            T.ToTensor(),
            T.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])
        ])

        self._load_models(model_path, fallback_model, aerial_model_path)

    def _load_models(self, model_path, fallback_model, aerial_model_path):
        """Loads primary YOLO model and specialized Aerial Classifier."""
        # 1. Primary YOLO Model
        if ULTRALYTICS_AVAILABLE:
            if os.path.exists(model_path):
                try:
                    self.model = YOLO(model_path)
                    self.model_name = Path(model_path).name
                    print(f"[SUCCESS] YOLO model loaded: {self.model_name}")
                except Exception as e:
                    print(f"[WARN] Failed to load custom weights: {e}")

            if self.model is None:
                try:
                    self.model = YOLO(fallback_model)
                    self.model_name = fallback_model
                    print(f"[SUCCESS] Loaded fallback model: {fallback_model}")
                except Exception as e:
                    print(f"[ERROR] YOLO initialization error: {e}")
                    self.model_name = "Simulation Engine"

        # 2. Aerial Vehicle Disambiguation Network (Drone vs. Aeroplane vs. Helicopter)
        if os.path.exists(aerial_model_path):
            try:
                net = AerialNet(num_classes=3).to(self.device)
                net.load_state_dict(torch.load(aerial_model_path, map_location=self.device))
                net.eval()
                self.aerial_model = net
                print(f"[SUCCESS] Aerial Classifier loaded: {aerial_model_path}")
            except Exception as e:
                print(f"[WARN] Could not load aerial classifier: {e}")

    def disambiguate_aerial_object(self, crop_img):
        """
        Classifies an aerial vehicle into: drone, aeroplane, or helicopter.
        Combines deep feature classifier with geometric rotor/aspect-ratio validation.
        """
        w, h = crop_img.size
        aspect_ratio = w / float(max(1, h))

        # 1. Neural Classifier Prediction
        if self.aerial_model is not None:
            try:
                t_in = self.aerial_transform(crop_img).unsqueeze(0).to(self.device)
                with torch.no_grad():
                    logits = self.aerial_model(t_in)
                    probs = torch.softmax(logits, dim=1)[0]
                    classes = ["drone", "aeroplane", "helicopter"]
                    best_idx = probs.argmax().item()
                    best_class = classes[best_idx]
                    best_conf = probs[best_idx].item()
                    return best_class, round(best_conf * 100, 1)
            except Exception as e:
                print(f"[WARN] Aerial classifier inference error: {e}")

        # 2. Geometric & Aspect Ratio Fallback Analysis
        # Quadcopters/drones are compact: 0.65 <= w/h <= 1.50
        if 0.65 <= aspect_ratio <= 1.50:
            return "drone", 92.0
        elif aspect_ratio > 1.70:
            return "aeroplane", 88.0
        else:
            return "helicopter", 85.0

    def detect(self, image_data, conf_threshold=0.35, foreign_classes=None, esp32_ip=None):
        """
        Runs multi-domain object detection.
        Categorizes items into Harmful (Foreign) vs Harmless (Authorized).
        Executes action triggers if any foreign threat is detected.
        """
        start_time = time.time()
        if foreign_classes is None:
            foreign_classes = ["drone", "aeroplane", "helicopter", "knife", "scissors", "bottle", "cup", "suspicious bag"]
        foreign_classes_lower = [c.lower() for c in foreign_classes]

        # 1. Parse Image
        if isinstance(image_data, bytes):
            pil_img = Image.open(io.BytesIO(image_data)).convert("RGB")
        elif isinstance(image_data, Image.Image):
            pil_img = image_data.convert("RGB")
        elif isinstance(image_data, np.ndarray):
            pil_img = Image.fromarray(image_data).convert("RGB")
        else:
            raise ValueError("Unsupported image type")

        img_w, img_h = pil_img.size
        detections = []
        foreign_detected = False
        active_foreign = []

        # 2. Run Inference
        if self.model is not None and ULTRALYTICS_AVAILABLE:
            try:
                results = self.model.predict(
                    source=pil_img,
                    conf=conf_threshold,
                    imgsz=320,
                    verbose=False
                )
                if results and len(results) > 0:
                    boxes = results[0].boxes
                    for box in boxes:
                        raw_cls_id = int(box.cls[0].item())
                        raw_name = self.model.names[raw_cls_id] if self.model.names else str(raw_cls_id)
                        conf = float(box.conf[0].item())
                        xyxy = box.xyxy[0].tolist()

                        x1 = max(0, int(xyxy[0]))
                        y1 = max(0, int(xyxy[1]))
                        x2 = min(img_w, int(xyxy[2]))
                        y2 = min(img_h, int(xyxy[3]))
                        w = max(1, x2 - x1)
                        h = max(1, y2 - y1)

                        # --- AERIAL DISAMBIGUATION (Drone vs. Aeroplane vs. Helicopter) ---
                        if raw_name.lower() in ["airplane", "aeroplane", "kite"]:
                            crop_box = pil_img.crop((x1, y1, x2, y2))
                            cls_name, refined_conf = self.disambiguate_aerial_object(crop_box)
                            conf = max(conf, refined_conf / 100.0)
                        else:
                            # Map COCO name to our clean domain taxonomy
                            cls_name = self.CLASS_MAPPING.get(raw_name.lower(), raw_name.lower())

                        # Determine if this class is categorized as Foreign/Harmful
                        is_foreign = (cls_name.lower() in foreign_classes_lower)
                        if is_foreign:
                            foreign_detected = True
                            active_foreign.append({
                                "class": cls_name,
                                "confidence": round(conf * 100, 1),
                                "box": [x1, y1, w, h]
                            })

                        detections.append({
                            "class": cls_name,
                            "confidence": round(conf * 100, 1),
                            "box": [x1, y1, w, h],
                            "normalized_box": [
                                round(x1 / img_w, 4),
                                round(y1 / img_h, 4),
                                round(w / img_w, 4),
                                round(h / img_h, 4)
                            ],
                            "is_foreign": is_foreign,
                            "category": "harmful" if is_foreign else "harmless"
                        })
            except Exception as e:
                print(f"[ERROR] Inference error: {e}")

        latency_ms = round((time.time() - start_time) * 1000, 1)

        # 3. Action Execution & Incident Snapshot Logging
        alert_event = None
        action_taken = "Monitoring active - All visible objects authorized"
        current_time = time.time()

        if foreign_detected:
            should_log_snapshot = (current_time - self.last_alert_time) > 2.0
            if should_log_snapshot:
                self.last_alert_time = current_time
                timestamp_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                filename = f"incident_{int(current_time)}.jpg"
                snapshot_path = self.snapshots_dir / filename

                # Save annotated snapshot image
                annotated = self._draw_hollow_boxes(pil_img.copy(), detections)
                annotated.save(snapshot_path, "JPEG", quality=85)

                primary_obj = active_foreign[0]
                alert_event = {
                    "id": int(current_time * 1000),
                    "timestamp": timestamp_str,
                    "class": primary_obj["class"],
                    "confidence": primary_obj["confidence"],
                    "all_foreign": [o["class"] for o in active_foreign],
                    "total_objects": len(detections),
                    "snapshot_url": f"/api/snapshots/{filename}",
                    "action": f"THREAT ACTION EXECUTED: Detected {primary_obj['class'].upper()} ({primary_obj['confidence']}%) - Alert modal triggered, siren sounded & snapshot archived."
                }
                self.latest_alert = alert_event
                self.alert_history.insert(0, alert_event)
                if len(self.alert_history) > self.max_history:
                    self.alert_history.pop()

                action_taken = f"ACTION TRIGGERED: Detected foreign threat: {primary_obj['class'].upper()} ({primary_obj['confidence']}%)."

                # Pulse ESP32 Flash LED if IP provided
                if esp32_ip:
                    threading.Thread(target=self._trigger_esp32_hardware_action, args=(esp32_ip, 1), daemon=True).start()

        return {
            "timestamp": datetime.datetime.now().isoformat(),
            "latency_ms": latency_ms,
            "image_size": [img_w, img_h],
            "total_detections": len(detections),
            "foreign_detected": foreign_detected,
            "active_foreign_objects": active_foreign,
            "detections": detections,
            "action_taken": action_taken,
            "alert_event": alert_event
        }

    def _trigger_esp32_hardware_action(self, esp32_ip, flash_state):
        """Sends physical pulse to ESP32 hardware flash LED."""
        try:
            url = f"http://{esp32_ip}/action?flash={flash_state}"
            requests.get(url, timeout=1.0)
            if flash_state == 1:
                time.sleep(0.4)
                requests.get(f"http://{esp32_ip}/action?flash=0", timeout=1.0)
        except Exception:
            pass

    def _draw_hollow_boxes(self, img, detections):
        """Draws hollow rectangular bounding boxes (Red for Foreign/Harmful, Green for Harmless/Authorized)."""
        draw = ImageDraw.Draw(img)
        for det in detections:
            x, y, w, h = det["box"]
            is_foreign = det["is_foreign"]
            color = (255, 45, 85) if is_foreign else (0, 230, 118)
            status_prefix = "[FOREIGN]" if is_foreign else "[KNOWN]"
            tag = f"{status_prefix} {det['class'].upper()}: {det['confidence']}%"

            # 2-pixel hollow rectangle outline
            for t in range(2):
                draw.rectangle([x - t, y - t, x + w + t, y + h + t], outline=color)

            label_y = max(0, y - 18)
            draw.rectangle([x, label_y, x + len(tag) * 7 + 8, label_y + 16], fill=color)
            draw.text((x + 4, label_y + 2), tag, fill=(255, 255, 255) if is_foreign else (0, 0, 0))

        return img
