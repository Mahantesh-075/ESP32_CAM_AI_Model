"""
Entry point to launch the ESP32-CAM AI Foreign Object Detection Web Application.
Usage:
    python run_server.py [--port 5000] [--host 0.0.0.0]
"""

import sys
import argparse
from web_app.app import app
from web_app.config import HOST, PORT

def main():
    parser = argparse.ArgumentParser(description="Run ESP32-CAM AI Detection Server")
    parser.add_argument("--host", type=str, default=HOST, help="Host address")
    parser.add_argument("--port", type=int, default=PORT, help="Port number")
    parser.add_argument("--debug", action="store_true", help="Run with Flask debug mode")
    args = parser.parse_args()

    print("=" * 65)
    print("ESP32-CAM OV3660 FOREIGN OBJECT DETECTION SYSTEM")
    print("=" * 65)
    print(f"Server URL:     http://localhost:{args.port}")
    print(f"Network Access: http://127.0.0.1:{args.port}")
    print("Camera Sources: ESP32-CAM (Wi-Fi), Local Webcam, Simulation")
    print("To quit:        Press CTRL+C")
    print("=" * 65)

    app.run(host=args.host, port=args.port, debug=args.debug)

if __name__ == "__main__":
    main()

