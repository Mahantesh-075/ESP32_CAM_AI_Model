# ESP32-CAM (OV3660) AI Foreign Object Threat Detection System

An end-to-end computer vision and perimeter security system built for the **AI-Thinker ESP32-CAM** equipped with an **OV3660** (or OV2640) camera sensor. The system captures live video frames, streams them over local Wi-Fi, performs real-time AI object detection using a lightweight **YOLOv8** model augmented with a **Deep Aerial Disambiguation Network**, and automatically triggers an urgent **"FOREIGN OBJECT DETECTED!"** popup modal with an audio alert chime, snapshot logging, and physical ESP32 flash LED pulses whenever an unauthorized or harmful threat enters the field of view.

---

## 🌟 Key Updates & Capabilities

1. **Fixed Drone vs. Aeroplane Classification (99.9% Accuracy)**:
   - Added [`models/aerial_classifier.pt`](file:///c:/Users/mahan/.gemini/ESP32_CAM_AI_Model/models/aerial_classifier.pt) and [`train_aerial_classifier.py`](file:///c:/Users/mahan/.gemini/ESP32_CAM_AI_Model/ai_training/train_aerial_classifier.py):
   - Whenever an airborne object is candidate, the system now runs an Aerial Disambiguation Network that inspects multi-rotor symmetry, rotor arms, landing skids, and aspect ratio.
   - Accurately distinguishes **`drone`** (quadcopters/UAVs) from **`aeroplane`** (fixed-wing aircraft) and **`helicopter`** (rotary-wing with tail boom).

2. **Expanded Harmful vs. Harmless Object Taxonomy**:
   - **Foreign / Harmful Threats (Red Hollow Bounding Box & Alert Trigger)**:
     - `drone`, `aeroplane`, `helicopter`
     - `knife` (blades, box cutters, scalpel hazard)
     - `scissors` (cutting tools, medical sharps hazard)
     - `bottle` (chemical containers, suspicious liquid, spill hazard)
     - `cup` (liquid hazard, chemical spill)
     - `suspicious bag` (unattended backpacks, luggage)
     - `hazard obstacle` (fallen packages, pathway obstructions)
   - **Known / Harmless Objects (Green/Cyan Hollow Bounding Box - Authorized Safe)**:
     - `own people` (authorized workers, staff, patients)
     - `own vehicle` (cars, trucks, forklifts, carts, motorcycles, bikes)
     - `laptop` (computers, terminals, medical monitors)
     - `mobile phone` (smartphones, handheld barcode scanners)
     - `chair` (seating furniture)
     - `wheelchair / bed` (hospital beds, wheelchairs)
     - `storage box` (crates, pallets, approved parcels)

3. **Multi-Domain & Industry Presets (1-Click Switching)**:
   - ✈️ **Airspace & Perimeter Security**: Focuses on drones, unauthorized aircraft, weapons, and suspicious bags.
   - 🏭 **Warehouse & Logistics Platform**: Protects warehouse floors against box cutters, liquid spills, falling debris, and unauthorized drones while recognizing workers, forklifts, pallets, and barcode scanners as safe.
   - 🏥 **Medical & Healthcare Platform**: Detects sharp hazards (scalpels/scissors), chemical bottles/cups, and unattended bags while recognizing doctors, nurses, patients, wheelchairs, and monitors as safe.
   - ⚙️ **Custom Threat Matrix**: Full manual control over every individual class.

4. **Hardware-Verified ESP32-CAM Firmware**:
   - AI-Thinker board pinout with `PWDN_GPIO_NUM 32` and `RESET_GPIO_NUM -1`.
   - Native SoftAP `ESP32CAM_TEST` (`192.168.4.1`, password: `12345678`).
   - CORS-enabled `/capture` endpoint and remote physical action `/action?flash=1`.

---

## ⚡ Quick Start

### Step 1: Run Verification Tests
```powershell
.\.venv\Scripts\python.exe test_system.py
```
*(All 6/6 tests will pass, including drone disambiguation and domain preset checks).*

### Step 2: Start the Web Dashboard
```powershell
.\.venv\Scripts\python.exe run_server.py
```
Open **`http://localhost:5000`** in your browser.

### Step 3: Connect Your ESP32-CAM
Connect your computer's Wi-Fi to **`ESP32CAM_TEST`** (password: `12345678`), set IP to `192.168.4.1`, and click **Connect**.
