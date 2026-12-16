"""
CLI Training Script for ESP32-CAM OV3660 Object Detection.
Trains a lightweight YOLO model tuned for 320x240 QVGA image input.
"""

import os
import sys
import argparse
from pathlib import Path


def train(
    data_yaml="ai_training/data.yaml",
    model_name="yolov8n.pt",
    epochs=50,
    imgsz=320,
    batch=16,
    patience=10,
    export_onnx=True,
    output_dir="runs/train"
):
    print("=" * 60)
    print("ESP32-CAM OV3660 YOLO Training Pipeline")
    print("=" * 60)
    print(f"Data config:    {data_yaml}")
    print(f"Base model:     {model_name}")
    print(f"Epochs:         {epochs}")
    print(f"Image Size:     {imgsz}x{imgsz} (Optimized for QVGA)")
    print(f"Batch Size:     {batch}")
    print(f"Export ONNX:    {export_onnx}")
    print("=" * 60)

    try:
        from ultralytics import YOLO
    except ImportError:
        print("[ERROR] ultralytics package is not installed.")
        print("Run: pip install ultralytics")
        sys.exit(1)

    # 1. Load Pretrained Backbone
    print(f"[1/4] Loading YOLO backbone: {model_name} ...")
    model = YOLO(model_name)

    # 2. Train Model
    print("[2/4] Commencing model training...")
    results = model.train(
        data=data_yaml,
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        patience=patience,
        project=output_dir,
        name="ov3660_detector",
        exist_ok=True,
        verbose=True
    )

    # 3. Validation & Evaluation Metrics
    print("[3/4] Running validation metrics...")
    metrics = model.val()
    print(f"  mAP50:     {metrics.box.map50:.4f}")
    print(f"  mAP50-95:  {metrics.box.map:.4f}")

    # Copy best weights to models/ folder
    os.makedirs("models", exist_ok=True)
    best_weights_src = Path(output_dir) / "ov3660_detector" / "weights" / "best.pt"
    if best_weights_src.exists():
        import shutil
        target_path = Path("models") / "best.pt"
        shutil.copy(best_weights_src, target_path)
        print(f"[SUCCESS] Best weights saved to: {target_path}")

    # 4. Optional ONNX Export
    if export_onnx:
        print("[4/4] Exporting model to ONNX format...")
        onnx_file = model.export(
            format="onnx",
            imgsz=imgsz,
            simplify=True
        )
        print(f"[SUCCESS] Exported ONNX model: {onnx_file}")
        if os.path.exists(str(onnx_file)):
            import shutil
            shutil.copy(str(onnx_file), Path("models") / "best.onnx")

    print("\n[COMPLETE] Training and export complete!")
    return model


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Train YOLO model for ESP32-CAM")
    parser.add_argument("--data", type=str, default="ai_training/data.yaml", help="Path to data.yaml")
    parser.add_argument("--model", type=str, default="yolov8n.pt", help="Pretrained model (e.g. yolov8n.pt, yolov11n.pt)")
    parser.add_argument("--epochs", type=int, default=50, help="Number of training epochs")
    parser.add_argument("--imgsz", type=int, default=320, help="Image size (320 for QVGA)")
    parser.add_argument("--batch", type=int, default=16, help="Batch size")
    parser.add_argument("--export-onnx", action="store_true", default=True, help="Export to ONNX after training")
    args = parser.parse_args()

    train(
        data_yaml=args.data,
        model_name=args.model,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        export_onnx=args.export_onnx
    )

