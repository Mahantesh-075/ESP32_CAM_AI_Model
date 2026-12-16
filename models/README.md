# Model Weights Directory

This directory stores the trained neural network models for the ESP32-CAM Foreign Object Detection system.

## Supported Model Formats

1. **PyTorch Weights (`best.pt`)**:
   - Primary model format used by the detection server (`web_app/detector.py`).
   - Default fallback: Pretrained `yolov8n.pt` backbone fine-tuned for QVGA (320x240) edge image inference.

2. **ONNX Format (`best.onnx`)**:
   - Optimized for fast CPU and GPU execution via ONNX Runtime.
   - Recommended for deployment on edge mini-PCs and laptops.

3. **TensorFlow Lite (`best_float32.tflite` / `best_int8.tflite`)**:
   - Quantized for embedded edge devices and advanced microcontrollers (such as ESP32-S3 with PSRAM).

## Training or Updating Weights

To train on Kaggle or a custom dataset:
1. Open and run `ai_training/train_kaggle.ipynb` on Kaggle (with GPU acceleration).
2. Download the resulting `best.pt` from `/kaggle/working/results/weights/best.pt`.
3. Place `best.pt` in this `models/` directory.
4. Restart the web server with `python run_server.py`.

