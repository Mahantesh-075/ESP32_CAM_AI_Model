"""
Flask Web Application for Multi-Domain Foreign Object Detection & Threat Response.
Supports Airspace/Perimeter, Warehouse & Medical Platform deployments.
Integrates with ESP32 Autonomous/Manual Vehicle & Scanning Radar Node.
"""

import os
import io
import time
import base64
import threading
import requests
from pathlib import Path
from flask import Flask, render_template, request, jsonify, send_from_directory
from flask_cors import CORS

from .config import (
    SNAPSHOT_DIR, DEFAULT_MODEL_PATH, FALLBACK_MODEL_PATH, AERIAL_CLASSIFIER_PATH,
    DEFAULT_CONFIDENCE_THRESHOLD, ALL_CLASSES, HARMLESS_CLASSES, HARMFUL_CLASSES,
    DOMAIN_PRESETS, DEFAULT_DOMAIN, DEFAULT_FOREIGN_OBJECTS,
    DEFAULT_ESP32_IP, DEFAULT_ESP32_CAPTURE_URL, DEFAULT_ESP32_ACTION_URL,
    DEFAULT_VEHICLE_IP, DEFAULT_VEHICLE_DATA_URL, DEFAULT_VEHICLE_AI_URL,
    DEFAULT_VEHICLE_CTRL_URL, VEHICLE_POLL_INTERVAL, HOST, PORT
)
from .detector import ForeignObjectDetector

app = Flask(
    __name__,
    template_folder=str(Path(__file__).resolve().parent / "templates"),
    static_folder=str(Path(__file__).resolve().parent / "static")
)
CORS(app)

# Initialize AI Inference Engine with Aerial Disambiguation Network
detector = ForeignObjectDetector(
    model_path=DEFAULT_MODEL_PATH,
    fallback_model=FALLBACK_MODEL_PATH,
    aerial_model_path=AERIAL_CLASSIFIER_PATH
)

# Runtime Configuration State
system_config = {
    "esp32_ip": DEFAULT_ESP32_IP,
    "esp32_capture_url": DEFAULT_ESP32_CAPTURE_URL,
    "vehicle_ip": DEFAULT_VEHICLE_IP,
    "vehicle_data_url": DEFAULT_VEHICLE_DATA_URL,
    "vehicle_ai_url": DEFAULT_VEHICLE_AI_URL,
    "vehicle_ctrl_url": DEFAULT_VEHICLE_CTRL_URL,
    "vehicle_sync_active": True,
    "vehicle_telemetry": {
        "connected": False,
        "situation": "Searching for vehicle...",
        "radar": -1.0,
        "path": -1.0,
        "radarBlocked": False,
        "pathBlocked": False,
        "motion": "STOP",
        "ai": "INACTIVE",
        "laser": "OFF",
        "camTrigger": "INACTIVE",
        "stepper": 0.0,
        "servo": 90,
        "pathServo": 90
    },
    "confidence_threshold": DEFAULT_CONFIDENCE_THRESHOLD,
    "current_domain": DEFAULT_DOMAIN,
    "domain_presets": DOMAIN_PRESETS,
    "foreign_objects": list(DEFAULT_FOREIGN_OBJECTS),
    "all_available_classes": list(ALL_CLASSES),
    "harmless_classes": list(HARMLESS_CLASSES),
    "harmful_classes": list(HARMFUL_CLASSES),
    "source_mode": "esp32",   # 'esp32', 'webcam', 'simulation'
    "sound_enabled": True,
    "auto_capture_active": False,
    "last_action": "System Ready - Multi-domain monitoring & vehicle integration active"
}

# -----------------------------------------------------------------------------
# Background Vehicle & Camera Autonomous Synchronization Worker
# -----------------------------------------------------------------------------
def vehicle_sync_worker():
    """
    Monitors ESP32 vehicle telemetry in real-time.
    When Main Radar detects an obstacle (ai=PENDING), triggers camera snapshot,
    runs the AI detector, and automatically sends KNOWN or FOREIGN state back to vehicle.
    """
    last_processed_blocked = False

    while True:
        if system_config["vehicle_sync_active"]:
            v_ip = system_config["vehicle_ip"]
            try:
                # 1. Fetch live vehicle telemetry
                r = requests.get(f"http://{v_ip}/data", timeout=1.2)
                if r.status_code == 200:
                    v_data = r.json()
                    system_config["vehicle_telemetry"] = {
                        "connected": True,
                        **v_data
                    }

                    radar_blocked = v_data.get("radarBlocked", False)
                    ai_current = v_data.get("ai", "INACTIVE")

                    # 2. Main Radar detects object -> Trigger Camera & Classify!
                    if radar_blocked and ai_current == "PENDING":
                        cam_url = system_config["esp32_capture_url"]
                        try:
                            cam_resp = requests.get(cam_url, timeout=2.0)
                            if cam_resp.status_code == 200:
                                result = detector.detect(
                                    cam_resp.content,
                                    conf_threshold=system_config["confidence_threshold"],
                                    foreign_classes=system_config["foreign_objects"],
                                    esp32_ip=system_config["esp32_ip"]
                                )

                                if result["foreign_detected"]:
                                    # Foreign object threat -> Laser ON!
                                    primary_threat = result["active_foreign_objects"][0]
                                    requests.get(f"http://{v_ip}/ai?state=foreign", timeout=1.5)
                                    system_config["last_action"] = (
                                        f"FOREIGN THREAT IDENTIFIED: {primary_threat['class'].upper()} "
                                        f"({primary_threat['confidence']}%) -> Laser pointer ACTIVATED ON VEHICLE"
                                    )
                                elif result["total_detections"] > 0:
                                    # All detected objects are harmless/authorized -> Laser OFF
                                    requests.get(f"http://{v_ip}/ai?state=known", timeout=1.5)
                                    system_config["last_action"] = (
                                        "KNOWN OBJECT IDENTIFIED -> Vehicle remains stopped until radar clears, Laser OFF"
                                    )
                        except Exception as cam_err:
                            system_config["last_action"] = f"Triggered camera fetch error: {str(cam_err)}"

                    elif not radar_blocked and last_processed_blocked:
                        system_config["last_action"] = "Radar obstacle cleared -> Vehicle manual control restored, scanning resumed"

                    last_processed_blocked = radar_blocked

                else:
                    system_config["vehicle_telemetry"]["connected"] = False
            except Exception:
                system_config["vehicle_telemetry"]["connected"] = False

        time.sleep(VEHICLE_POLL_INTERVAL)

threading.Thread(target=vehicle_sync_worker, daemon=True).start()


# -----------------------------------------------------------------------------
# Background Autonomous Auto-Capture Worker
# -----------------------------------------------------------------------------
def auto_capture_worker():
    """Continuously takes photos from ESP32-CAM when auto-capture is toggled."""
    while True:
        if system_config["auto_capture_active"]:
            try:
                url = system_config["esp32_capture_url"]
                resp = requests.get(url, timeout=2.0)
                if resp.status_code == 200:
                    result = detector.detect(
                        resp.content,
                        conf_threshold=system_config["confidence_threshold"],
                        foreign_classes=system_config["foreign_objects"],
                        esp32_ip=system_config["esp32_ip"]
                    )
                    system_config["last_action"] = result["action_taken"]
            except Exception as e:
                system_config["last_action"] = f"Auto-capture polling error: {str(e)}"
        time.sleep(0.5)

threading.Thread(target=auto_capture_worker, daemon=True).start()


# -----------------------------------------------------------------------------
# Web Routes & API Endpoints
# -----------------------------------------------------------------------------
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/config", methods=["GET", "POST"])
def manage_config():
    global system_config
    if request.method == "POST":
        data = request.json or {}
        if "esp32_ip" in data:
            ip = data["esp32_ip"].strip()
            system_config["esp32_ip"] = ip
            system_config["esp32_capture_url"] = f"http://{ip}/capture"
        if "vehicle_ip" in data:
            vip = data["vehicle_ip"].strip()
            system_config["vehicle_ip"] = vip
            system_config["vehicle_data_url"] = f"http://{vip}/data"
            system_config["vehicle_ai_url"] = f"http://{vip}/ai"
            system_config["vehicle_ctrl_url"] = f"http://{vip}/control"
        if "vehicle_sync_active" in data:
            system_config["vehicle_sync_active"] = bool(data["vehicle_sync_active"])
        if "domain" in data:
            dom = data["domain"]
            if dom in DOMAIN_PRESETS:
                system_config["current_domain"] = dom
                system_config["foreign_objects"] = list(DOMAIN_PRESETS[dom]["harmful"])
        if "confidence_threshold" in data:
            system_config["confidence_threshold"] = float(data["confidence_threshold"])
        if "foreign_objects" in data and isinstance(data["foreign_objects"], list):
            system_config["foreign_objects"] = [x.lower() for x in data["foreign_objects"]]
        if "source_mode" in data:
            system_config["source_mode"] = data["source_mode"]
        if "sound_enabled" in data:
            system_config["sound_enabled"] = bool(data["sound_enabled"])
        if "auto_capture_active" in data:
            system_config["auto_capture_active"] = bool(data["auto_capture_active"])

        return jsonify({"status": "success", "config": system_config})

    return jsonify({"status": "success", "config": system_config})


@app.route("/api/detect", methods=["POST"])
def detect_frame():
    """Accepts an image frame, runs AI model, and executes action if foreign object detected."""
    try:
        image_bytes = None
        if "file" in request.files:
            image_bytes = request.files["file"].read()
        elif request.json and "image" in request.json:
            img_b64 = request.json["image"]
            if "," in img_b64:
                img_b64 = img_b64.split(",")[1]
            image_bytes = base64.b64decode(img_b64)

        if not image_bytes:
            return jsonify({"status": "error", "message": "No image payload received"}), 400

        result = detector.detect(
            image_bytes,
            conf_threshold=system_config["confidence_threshold"],
            foreign_classes=system_config["foreign_objects"],
            esp32_ip=system_config["esp32_ip"]
        )
        system_config["last_action"] = result["action_taken"]

        # Forward classification to vehicle if connected and in trigger state
        v_ip = system_config["vehicle_ip"]
        if system_config["vehicle_sync_active"] and system_config["vehicle_telemetry"].get("connected"):
            if result["foreign_detected"]:
                try:
                    requests.get(f"http://{v_ip}/ai?state=foreign", timeout=1.0)
                except Exception:
                    pass
            elif result["total_detections"] > 0:
                try:
                    requests.get(f"http://{v_ip}/ai?state=known", timeout=1.0)
                except Exception:
                    pass

        return jsonify({
            "status": "success",
            "model": detector.model_name,
            **result
        })

    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500


@app.route("/api/fetch_esp32_frame", methods=["GET"])
def fetch_esp32_frame():
    """Takes picture from ESP32-CAM, passes to AI model, executes actions."""
    url = system_config["esp32_capture_url"]
    try:
        resp = requests.get(url, timeout=3.0)
        if resp.status_code == 200:
            result = detector.detect(
                resp.content,
                conf_threshold=system_config["confidence_threshold"],
                foreign_classes=system_config["foreign_objects"],
                esp32_ip=system_config["esp32_ip"]
            )
            system_config["last_action"] = result["action_taken"]
            img_b64 = base64.b64encode(resp.content).decode("utf-8")

            # Forward classification to vehicle if connected
            v_ip = system_config["vehicle_ip"]
            if system_config["vehicle_sync_active"]:
                if result["foreign_detected"]:
                    try:
                        requests.get(f"http://{v_ip}/ai?state=foreign", timeout=1.0)
                    except Exception:
                        pass
                elif result["total_detections"] > 0:
                    try:
                        requests.get(f"http://{v_ip}/ai?state=known", timeout=1.0)
                    except Exception:
                        pass

            return jsonify({
                "status": "success",
                "image_b64": f"data:image/jpeg;base64,{img_b64}",
                "model": detector.model_name,
                **result
            })
        else:
            return jsonify({
                "status": "error",
                "message": f"ESP32-CAM returned HTTP {resp.status_code}"
            }), 502
    except requests.exceptions.RequestException as e:
        return jsonify({
            "status": "error",
            "message": f"Could not reach ESP32-CAM at {url}: {str(e)}"
        }), 504


@app.route("/api/vehicle/telemetry", methods=["GET"])
def get_vehicle_telemetry():
    """Returns the latest synchronized vehicle status."""
    return jsonify({
        "status": "success",
        "telemetry": system_config["vehicle_telemetry"],
        "vehicle_ip": system_config["vehicle_ip"],
        "sync_active": system_config["vehicle_sync_active"]
    })


@app.route("/api/vehicle/ai", methods=["POST"])
def send_vehicle_ai():
    """Manually sends an AI classification (known, foreign, reset) to the vehicle."""
    v_ip = system_config["vehicle_ip"]
    state = request.json.get("state", "known") if request.json else "known"
    try:
        resp = requests.get(f"http://{v_ip}/ai?state={state}", timeout=2.0)
        return jsonify({
            "status": "success",
            "vehicle_response": resp.json() if resp.headers.get("content-type") == "application/json" else resp.text
        })
    except Exception as e:
        return jsonify({"status": "error", "message": f"Could not reach vehicle at {v_ip}: {str(e)}"}), 502


@app.route("/api/vehicle/control", methods=["POST"])
def send_vehicle_control():
    """Manually drives the vehicle (forward, left, right, stop)."""
    v_ip = system_config["vehicle_ip"]
    cmd = request.json.get("cmd", "stop") if request.json else "stop"
    try:
        resp = requests.get(f"http://{v_ip}/control?cmd={cmd}", timeout=1.5)
        return jsonify({
            "status": "success",
            "motion": resp.text
        })
    except Exception as e:
        return jsonify({"status": "error", "message": f"Could not reach vehicle at {v_ip}: {str(e)}"}), 502


@app.route("/api/trigger_hardware_action", methods=["POST"])
def trigger_hardware_action():
    """Triggers the ESP32 hardware flash LED action pulse."""
    ip = system_config["esp32_ip"]
    state = request.json.get("flash", 1) if request.json else 1
    try:
        r = requests.get(f"http://{ip}/action?flash={state}", timeout=2.0)
        return jsonify({"status": "success", "response": r.json()})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 502


@app.route("/api/history", methods=["GET"])
def get_history():
    """Returns recorded incident actions and snapshots."""
    return jsonify({
        "status": "success",
        "count": len(detector.alert_history),
        "history": detector.alert_history,
        "last_action": system_config["last_action"]
    })


@app.route("/api/clear_history", methods=["POST"])
def clear_history():
    detector.alert_history.clear()
    return jsonify({"status": "success", "message": "History cleared"})


@app.route("/api/snapshots/<path:filename>")
def serve_snapshot(filename):
    """Serves recorded incident capture frames."""
    return send_from_directory(str(SNAPSHOT_DIR), filename)


@app.route("/api/status", methods=["GET"])
def get_system_status():
    return jsonify({
        "status": "online",
        "model_loaded": detector.model is not None,
        "model_name": detector.model_name,
        "aerial_classifier_active": detector.aerial_model is not None,
        "esp32_target": system_config["esp32_ip"],
        "vehicle_target": system_config["vehicle_ip"],
        "vehicle_connected": system_config["vehicle_telemetry"].get("connected", False),
        "vehicle_situation": system_config["vehicle_telemetry"].get("situation", "Unknown"),
        "vehicle_laser": system_config["vehicle_telemetry"].get("laser", "OFF"),
        "current_domain": system_config["current_domain"],
        "total_alerts_logged": len(detector.alert_history),
        "foreign_classes": system_config["foreign_objects"],
        "last_action": system_config["last_action"]
    })


@app.route("/api/trigger_test_alert", methods=["POST"])
def trigger_test_alert():
    """Simulates an AI detection action with a DRONE."""
    current_time = time.time()
    import datetime
    timestamp_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    test_event = {
        "id": int(current_time * 1000),
        "timestamp": timestamp_str,
        "class": "drone",
        "confidence": 98.6,
        "all_foreign": ["drone"],
        "total_objects": 1,
        "snapshot_url": None,
        "action": "ACTION EXECUTED: DRONE threat identified. Popup modal active & alarm siren sounded."
    }
    detector.alert_history.insert(0, test_event)
    system_config["last_action"] = "ACTION EXECUTED: DRONE threat detected by AI model"
    return jsonify({
        "status": "success",
        "alert_event": test_event
    })


def create_app():
    return app


if __name__ == "__main__":
    app.run(host=HOST, port=PORT, debug=False)
