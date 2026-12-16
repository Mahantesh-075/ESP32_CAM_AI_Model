"""
Configuration Settings for ESP32-CAM Foreign Object Detection System
Supports Multi-Domain Deployments: Airspace/Perimeter, Warehouse, Medical Platforms
Integrates with ESP32 Autonomous/Manual Vehicle & Scanning Radar Node
"""

import os
from pathlib import Path

# Base Paths
BASE_DIR = Path(__file__).resolve().parent
ROOT_DIR = BASE_DIR.parent
SNAPSHOT_DIR = BASE_DIR / "snapshots"
MODELS_DIR = ROOT_DIR / "models"

# Ensure directories exist
os.makedirs(SNAPSHOT_DIR, exist_ok=True)
os.makedirs(MODELS_DIR, exist_ok=True)

# ESP32-CAM Settings matching firmware SoftAP ("ESP32CAM_TEST")
DEFAULT_ESP32_IP = "192.168.4.1"
DEFAULT_ESP32_CAPTURE_URL = f"http://{DEFAULT_ESP32_IP}/capture"
DEFAULT_ESP32_ACTION_URL = f"http://{DEFAULT_ESP32_IP}/action"

# ESP32 Robot Vehicle Settings matching firmware SoftAP ("ESP32_ROBOT")
DEFAULT_VEHICLE_IP = "192.168.4.1"
DEFAULT_VEHICLE_DATA_URL = f"http://{DEFAULT_VEHICLE_IP}/data"
DEFAULT_VEHICLE_AI_URL = f"http://{DEFAULT_VEHICLE_IP}/ai"
DEFAULT_VEHICLE_CTRL_URL = f"http://{DEFAULT_VEHICLE_IP}/control"
VEHICLE_POLL_INTERVAL = 0.4

# Model Paths
DEFAULT_MODEL_PATH = str(MODELS_DIR / "best.pt")
FALLBACK_MODEL_PATH = "yolov8n.pt"
AERIAL_CLASSIFIER_PATH = str(MODELS_DIR / "aerial_classifier.pt")

# Detection & Alert Parameters
DEFAULT_CONFIDENCE_THRESHOLD = 0.35
DEFAULT_IOU_THRESHOLD = 0.45

# Comprehensive Object Taxonomy (Harmless vs. Harmful)
HARMLESS_CLASSES = [
    "own people",        # Authorized workers, staff, patients, team members
    "own vehicle",       # Authorized company cars, logistics trucks, carts, bikes
    "laptop",            # Workstation laptops, computers, medical monitors
    "mobile phone",      # Smartphones, barcode scanners, handheld terminals
    "chair",             # Office/waiting furniture
    "wheelchair / bed",  # Medical transit beds, wheelchairs, stretchers
    "storage box"        # Warehouse crates, pallets, safe packages
]

HARMFUL_CLASSES = [
    "drone",             # Quadcopters, hexacopters, FPV drones, UAVs
    "aeroplane",         # Low-flying or unauthorized aircraft
    "helicopter",        # Unauthorized rotorcraft
    "knife",             # Blades, box cutters, scalpel, sharp cutting hazard
    "scissors",          # Medical sharps / industrial cutting tools
    "bottle",            # Suspicious liquids, chemical bottles, spill hazards
    "cup",               # Liquid containers, chemical spill hazards
    "suspicious bag",    # Unattended backpacks, luggage, abandoned packages
    "hazard obstacle"    # Fallen obstacles in transit lanes
]

ALL_CLASSES = HARMLESS_CLASSES + HARMFUL_CLASSES

# Domain / Field Presets
DOMAIN_PRESETS = {
    "perimeter": {
        "name": "Airspace & Perimeter Security",
        "description": "Monitors airspace for drones/aircraft and perimeter for weapons & suspicious packages.",
        "harmful": ["drone", "aeroplane", "helicopter", "knife", "scissors", "suspicious bag", "bottle", "cup"],
        "harmless": ["own people", "own vehicle", "laptop", "mobile phone", "chair"]
    },
    "warehouse": {
        "name": "Warehouse & Logistics Platform",
        "description": "Protects logistics floors: flags box cutters, liquid spills, falling debris, and unknown drones.",
        "harmful": ["knife", "scissors", "bottle", "cup", "suspicious bag", "drone", "hazard obstacle"],
        "harmless": ["own people", "own vehicle", "storage box", "laptop", "mobile phone", "chair"]
    },
    "medical": {
        "name": "Medical & Healthcare Platform",
        "description": "Hospital safety: detects sharp hazards (scalpels/scissors), chemical spills, and unattended bags.",
        "harmful": ["knife", "scissors", "bottle", "cup", "suspicious bag", "drone"],
        "harmless": ["own people", "wheelchair / bed", "laptop", "mobile phone", "chair"]
    },
    "custom": {
        "name": "Custom Threat Matrix",
        "description": "Fully user-configured harmless vs harmful matrix.",
        "harmful": ["drone", "aeroplane", "helicopter", "knife", "scissors", "bottle", "cup", "suspicious bag"],
        "harmless": ["own people", "own vehicle", "laptop", "mobile phone", "chair", "storage box", "wheelchair / bed"]
    }
}

DEFAULT_DOMAIN = "perimeter"
DEFAULT_FOREIGN_OBJECTS = list(DOMAIN_PRESETS[DEFAULT_DOMAIN]["harmful"])

# Action & Alert Cooldown
ALERT_COOLDOWN = 2.5

# Server Settings
HOST = "0.0.0.0"
PORT = 5000
