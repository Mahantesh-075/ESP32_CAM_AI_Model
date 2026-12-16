"""
Export Utility: Convert trained YOLO weights (.pt) to ONNX, TFLite, and OpenVINO formats.
"""

import os
import sys
import argparse
from pathlib import Path


def export_models(weights_path="models/best.pt", imgsz=320):
    if not os.path.exists(weights_path):
        print(f"[ERROR] Weights file not found: {weights_path}")
        print("Provide a valid weights path or train the model first.")
        return

    from ultralytics import YOLO

    print(f"[INFO] Loading weights: {weights_path}")
    model = YOLO(weights_path)

    # 1. Export to ONNX (High speed CPU/GPU computer inference)
    print(f"\n--- [1/2] Exporting to ONNX (imgsz={imgsz}) ---")
    try:
        onnx_path = model.export(format="onnx", imgsz=imgsz, simplify=True)
        print(f"[SUCCESS] ONNX export: {onnx_path}")
    except Exception as e:
        print(f"[WARN] ONNX export failed: {e}")

    # 2. Export to TFLite (Edge / Mobile / S3 microcontrollers)
    print(f"\n--- [2/2] Exporting to TFLite (imgsz={imgsz}) ---")
    try:
        tflite_path = model.export(format="tflite", imgsz=imgsz, int8=False)
        print(f"[SUCCESS] TFLite export: {tflite_path}")
    except Exception as e:
        print(f"[INFO] TFLite export notice (requires tensorflow): {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Export YOLO model")
    parser.add_argument("--weights", type=str, default="models/best.pt", help="Path to .pt weights")
    parser.add_argument("--imgsz", type=int, default=320, help="Image resolution")
    args = parser.parse_args()

    export_models(args.weights, args.imgsz)

