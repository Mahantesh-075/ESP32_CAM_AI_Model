/**
 * ============================================================================
 * ESP32 Integrated Intelligent Vehicle & Scanning Radar Node
 * ============================================================================
 * Hardware Architecture:
 * - Vehicle Motors: 2-Channel Relay Module (Active LOW) on GPIO23 (Left) & GPIO19 (Right)
 * - Main Radar Stepper: TB6600 Driver on GPIO25 (PUL) & GPIO26 (DIR)
 * - Main Radar Tilt/Sweep: Servo on GPIO13
 * - Main Radar Sonar: HC-SR04 on GPIO5 (TRIG) & GPIO18 (ECHO) [Detection Limit: 120cm]
 * - Path Sonar: HC-SR04 on GPIO32 (TRIG) & GPIO33 (ECHO) [Clearance Limit: 35cm]
 * - Path Servo: Scanning Servo on GPIO14
 * - Camera Trigger Output: GPIO16 -> Connected to ESP32-CAM GPIO13 (Active HIGH)
 * - Laser Threat Indicator: GPIO27 -> NPN / Relay driving Red Laser Pointer (Active HIGH)
 * 
 * FINAL INTEGRATED SYSTEM LOGIC MATRIX:
 * --------------------------------------------------------------------------------------
 * Situation                | Vehicle            | Main Stepper/Servo | Camera / AI | Laser
 * --------------------------------------------------------------------------------------
 * 1. No obstacles          | Webpage-controlled | Normal scanning    | Inactive    | OFF
 * 2. Path obstacle only    | STOP; LEFT/RIGHT OK| Continue scanning  | Inactive    | OFF
 * 3. Main radar detects obj| STOP (All motors)  | Pause scanning     | Trigger AI  | OFF initially
 * 4. AI identifies known   | Remains stopped    | Remains paused     | KNOWN disp  | OFF
 * 5. AI identifies foreign | Remains stopped    | Remains paused     | FOREIGN disp| ON
 * 6. Main radar obj removed| Return normal ctrl | Resume scanning    | Stop trigger| OFF
 * ============================================================================
 */

#include <WiFi.h>
#include <WebServer.h>
#include <ESP32Servo.h>

// ----------------------------------------------------------------------------
// PIN DEFINITIONS
// ----------------------------------------------------------------------------
// Main Radar Stepper (TB6600)
#define PUL_PIN 25
#define DIR_PIN 26
#define STEPS_PER_REV 400
#define STEPS_PER_ROTATION 6
#define STEP_DELAY_US 1000

// Main Radar Servo & Ultrasonic Sensor
#define RADAR_SERVO_PIN 13
#define RADAR_TRIG 5
#define RADAR_ECHO 18
#define SERVO_MIN 50
#define SERVO_MAX 170
#define SERVO_MOVE_MS 500
#define PAUSE_MS 50
#define RADAR_LIMIT_CM 120.0f

// Vehicle Motor Relays (Active LOW)
#define RELAY_LEFT 23
#define RELAY_RIGHT 19
#define RELAY_ON LOW
#define RELAY_OFF HIGH

// Path Servo & Forward Path Ultrasonic Sensor
#define PATH_SERVO_PIN 14
#define PATH_TRIG 32
#define PATH_ECHO 33
#define PATH_LIMIT_CM 35.0f
#define PATH_SERVO_SETTLE_MS 500

// Interconnect & Laser Output
#define CAM_TRIGGER_PIN 21  // Labeled "D21" on ESP32 (Optional wire to ESP32-CAM IO13, or works wirelessly via Wi-Fi)
#define INDICATOR_PIN 27    // Laser Pointer (Active HIGH)

// ----------------------------------------------------------------------------
// WI-FI & SAFETY TIMINGS
// ----------------------------------------------------------------------------
const char* AP_SSID = "ESP32_ROBOT";
const char* AP_PASSWORD = "12345678";

const uint32_t COMMAND_TTL_MS = 1000;      // Failsafe motor timeout if signal lost
const uint32_t SENSOR_PERIOD_MS = 60;      // Sonar polling cycle interval
const uint32_t ECHO_TIMEOUT_US = 9000;     // ~150cm max detection window

WebServer server(80);
Servo radarServo, pathServo;

// ----------------------------------------------------------------------------
// SYSTEM STATE & ENUMS
// ----------------------------------------------------------------------------
enum AIState {
  AI_INACTIVE,  // Radar clear, camera trigger inactive
  AI_PENDING,   // Radar obstacle detected, waiting for AI inference classification
  AI_KNOWN,     // AI identified authorized / known harmless object
  AI_FOREIGN    // AI identified foreign threat / unauthorized object
};

enum RadarStage {
  INITIAL_SERVO,
  STEPPER_MOVE,
  PAUSE_BEFORE_SERVO,
  SERVO_MOVE,
  PAUSE_AFTER_SERVO
};

void startRadarStage(RadarStage s);

AIState aiState = AI_INACTIVE;
bool radarBlocked = false;
bool pathBlocked = false;
uint8_t radarClearStreak = 0;
uint8_t pathClearStreak = 0;

String requestedMotion = "stop";
String actualMotion = "STOP";
uint32_t lastCommandMs = 0;

// ----------------------------------------------------------------------------
// NON-BLOCKING DUAL ULTRASONIC SENSOR SUBSYSTEM
// ----------------------------------------------------------------------------
struct Sonar {
  uint8_t trig, echo;
  float cm = -1.0f;
  uint32_t lastReadMs = 0;
};

Sonar sonar[2] = {
  {RADAR_TRIG, RADAR_ECHO},  // sonar[0]: Main Radar (120cm threshold)
  {PATH_TRIG, PATH_ECHO}     // sonar[1]: Forward Path (35cm threshold)
};

uint8_t activeSonar = 0;
uint8_t pingPhase = 0; // 0=trigger pulse, 1=wait echo HIGH, 2=wait echo LOW
uint32_t pingStartUs = 0, echoRiseUs = 0, nextPingMs = 0;

void pollSonars() {
  uint32_t nowUs = micros();
  if (pingPhase == 0) {
    if ((int32_t)(millis() - nextPingMs) < 0) return;
    digitalWrite(sonar[activeSonar].trig, LOW);
    delayMicroseconds(2);
    digitalWrite(sonar[activeSonar].trig, HIGH);
    delayMicroseconds(10);
    digitalWrite(sonar[activeSonar].trig, LOW);
    pingStartUs = micros();
    pingPhase = 1;
    return;
  }
  Sonar &s = sonar[activeSonar];
  if (pingPhase == 1 && digitalRead(s.echo)) {
    echoRiseUs = nowUs;
    pingPhase = 2;
  }
  if (pingPhase == 2 && !digitalRead(s.echo)) {
    uint32_t duration = (uint32_t)(nowUs - echoRiseUs);
    s.cm = (duration > 100 && duration < ECHO_TIMEOUT_US) ? (duration / 58.0f) : -1.0f;
    s.lastReadMs = millis();
    pingPhase = 0;
  } else if ((uint32_t)(nowUs - pingStartUs) > ECHO_TIMEOUT_US) {
    s.cm = -1.0f; // No echo within range = clear space
    s.lastReadMs = millis();
    pingPhase = 0;
  }
  if (pingPhase == 0) {
    activeSonar ^= 1; // Alternate between main radar (0) and path sonar (1)
    nextPingMs = millis() + SENSOR_PERIOD_MS;
  }
}

// ----------------------------------------------------------------------------
// MAIN RADAR STEPPER & SERVO SCANNING SUBSYSTEM
// ----------------------------------------------------------------------------
int radarAngle = SERVO_MIN;
int stepIndex = 0, stepDirection = 1, pulsePosition = 0, targetPulse = 0;
bool pulseHigh = false;
uint32_t pulseLastUs = 0, stageStartMs = 0, pausedAtMs = 0;

RadarStage radarStage = INITIAL_SERVO;
bool radarStageStarted = false;

void nextStepperSegment() {
  int targetIndex = stepIndex + stepDirection;
  targetPulse = targetIndex * STEPS_PER_REV / STEPS_PER_ROTATION;
  digitalWrite(DIR_PIN, stepDirection == 1 ? HIGH : LOW);
  pulseLastUs = micros();
  pulseHigh = false;
}

void startRadarStage(RadarStage s) {
  radarStage = s;
  stageStartMs = millis();
  radarStageStarted = true;
}

void updateRadarMotion() {
  // PAUSE scanning if Main Radar detects an object!
  if (radarBlocked) return;

  uint32_t ms = millis();
  if (radarStage == INITIAL_SERVO) {
    if (!radarStageStarted) {
      radarServo.write(SERVO_MAX);
      radarAngle = SERVO_MAX;
      startRadarStage(INITIAL_SERVO);
    }
    if (ms - stageStartMs >= SERVO_MOVE_MS) {
      nextStepperSegment();
      radarStage = STEPPER_MOVE;
    }
    return;
  }

  if (radarStage == STEPPER_MOVE) {
    uint32_t us = micros();
    if ((uint32_t)(us - pulseLastUs) < STEP_DELAY_US) return;
    pulseLastUs = us;
    if (!pulseHigh) {
      digitalWrite(PUL_PIN, HIGH);
      pulseHigh = true;
    } else {
      digitalWrite(PUL_PIN, LOW);
      pulseHigh = false;
      pulsePosition += stepDirection;
      if (pulsePosition == targetPulse) {
        stepIndex += stepDirection;
        if (stepIndex == 6) stepDirection = -1;
        else if (stepIndex == 0) stepDirection = 1;
        startRadarStage(PAUSE_BEFORE_SERVO);
      }
    }
    return;
  }

  if (radarStage == PAUSE_BEFORE_SERVO && ms - stageStartMs >= PAUSE_MS) {
    radarAngle = (radarAngle == SERVO_MIN) ? SERVO_MAX : SERVO_MIN;
    radarServo.write(radarAngle);
    startRadarStage(SERVO_MOVE);
  } else if (radarStage == SERVO_MOVE && ms - stageStartMs >= SERVO_MOVE_MS) {
    startRadarStage(PAUSE_AFTER_SERVO);
  } else if (radarStage == PAUSE_AFTER_SERVO && ms - stageStartMs >= PAUSE_MS) {
    nextStepperSegment();
    radarStage = STEPPER_MOVE;
  }
}

// ----------------------------------------------------------------------------
// PATH SERVO & OBSTACLE SUBSYSTEM
// (Continuously turns irrespective of anything; turns off ONLY when obstacle detected;
// returns to original center position when obstacle is removed)
// ----------------------------------------------------------------------------
#define PATH_SERVO_MIN 30
#define PATH_SERVO_MAX 150
#define PATH_SERVO_CENTER 90
#define PATH_SWEEP_STEP_MS 15  // Continuous sweep speed

int pathAngle = PATH_SERVO_CENTER;
int pathSweepDir = 1;          // +1 = sweeping right, -1 = sweeping left
uint32_t lastPathSweepMs = 0;
uint32_t lastPathSampleMs = 0;
bool pathReturningToCenter = false;
uint32_t pathReturnStartMs = 0;

void updatePath() {
  uint32_t ms = millis();

  // 1. Process Ultrasonic Sensor Readings for Path Obstacle Detection
  if (sonar[1].lastReadMs != lastPathSampleMs) {
    lastPathSampleMs = sonar[1].lastReadMs;
    float d = sonar[1].cm;

    if (d >= 2.0f && d <= PATH_LIMIT_CM) {
      // Object detected by path ultrasonic sensor: turn OFF servo (halt turning)
      pathClearStreak = 0;
      if (!pathBlocked) {
        pathBlocked = true;
        pathReturningToCenter = false;
      }
    } else {
      // Clear space or beyond limit
      pathClearStreak++;
      if (pathBlocked && pathClearStreak >= 2) {
        // Object removed: return to original position (CENTER: 90 deg)
        pathBlocked = false;
        pathReturningToCenter = true;
        pathAngle = PATH_SERVO_CENTER;
        pathServo.write(pathAngle);
        pathReturnStartMs = ms;
      }
    }
  }

  // 2. If object is detected, servo turns off (stops turning / holds position)
  if (pathBlocked) {
    return;
  }

  // 3. Object was removed: brief pause to settle at original position before continuous turning resumes
  if (pathReturningToCenter) {
    if (ms - pathReturnStartMs < 300) {
      return;
    }
    pathReturningToCenter = false;
    lastPathSweepMs = ms;
  }

  // 4. Continuously turn irrespective of anything (smooth sweeping 30 <-> 150 deg)
  if (ms - lastPathSweepMs >= PATH_SWEEP_STEP_MS) {
    lastPathSweepMs = ms;
    pathAngle += pathSweepDir;
    if (pathAngle >= PATH_SERVO_MAX) {
      pathAngle = PATH_SERVO_MAX;
      pathSweepDir = -1;
    } else if (pathAngle <= PATH_SERVO_MIN) {
      pathAngle = PATH_SERVO_MIN;
      pathSweepDir = 1;
    }
    pathServo.write(pathAngle);
  }
}

// ----------------------------------------------------------------------------
// INTEGRATED SAFETY, LASER & CAMERA TRIGGER CONTROLLER
// ----------------------------------------------------------------------------
uint32_t lastRadarSampleMs = 0;

void updateSafety() {
  if (sonar[0].lastReadMs != lastRadarSampleMs) {
    lastRadarSampleMs = sonar[0].lastReadMs;
    float d = sonar[0].cm;

    if (d >= 2.0f && d <= RADAR_LIMIT_CM) {
      // Detected object within 120 cm
      radarClearStreak = 0;
      if (!radarBlocked) {
        // --- TRANSITION: MAIN RADAR DETECTS OBJECT ---
        radarBlocked = true;
        pausedAtMs = millis();
        if (pulseHigh) { digitalWrite(PUL_PIN, LOW); pulseHigh = false; }
        aiState = AI_PENDING; // Trigger camera and classify
        requestedMotion = "stop";
      }
    } else {
      // Echo is beyond limit or no echo (clear distance)
      radarClearStreak++;
      if (radarBlocked && radarClearStreak >= 2) {
        // --- TRANSITION: MAIN RADAR OBJECT REMOVED ---
        radarBlocked = false;
        stageStartMs += (millis() - pausedAtMs); // Preserve stage timing smoothly
        pulseLastUs = micros();
        aiState = AI_INACTIVE; // Stop triggered inference
      }
    }
  }

  // Camera Trigger Pin (Active HIGH while main radar detects object)
  digitalWrite(CAM_TRIGGER_PIN, radarBlocked ? HIGH : LOW);

  // Laser Pointer: ON ONLY when Main Radar detects object AND AI identifies it as FOREIGN
  bool laserOn = (radarBlocked && aiState == AI_FOREIGN);
  digitalWrite(INDICATOR_PIN, laserOn ? HIGH : LOW);
}

// ----------------------------------------------------------------------------
// VEHICLE MOTOR CONTROLLER (ENFORCING TRUTH TABLE)
// ----------------------------------------------------------------------------
void motors(bool left, bool right) {
  digitalWrite(RELAY_LEFT, left ? RELAY_ON : RELAY_OFF);
  digitalWrite(RELAY_RIGHT, right ? RELAY_ON : RELAY_OFF);
}

void updateVehicle() {
  bool timedOut = (millis() - lastCommandMs > COMMAND_TTL_MS);
  String cmd = timedOut ? "stop" : requestedMotion;

  // RULE 1: Main Radar detects object -> ALL MOTORS STOP IMMEDIATELY
  if (radarBlocked) {
    motors(false, false);
    if (aiState == AI_FOREIGN) actualMotion = "STOP (FOREIGN OBJECT DETECTED)";
    else if (aiState == AI_KNOWN) actualMotion = "STOP (KNOWN OBJECT - SAFE)";
    else actualMotion = "STOP (MAIN RADAR BLOCKED)";
    return;
  }

  // RULE 2: Path obstacle only -> STOP forward; manual LEFT / RIGHT are AVAILABLE
  if (pathBlocked) {
    if (cmd == "left") {
      motors(false, true);
      actualMotion = "LEFT";
    } else if (cmd == "right") {
      motors(true, false);
      actualMotion = "RIGHT";
    } else {
      motors(false, false);
      actualMotion = "STOP (PATH OBSTACLE - LEFT/RIGHT AVAILABLE)";
    }
    return;
  }

  // RULE 3: No obstacles -> Normal manual webpage control
  if (cmd == "forward") {
    motors(true, true);
    actualMotion = "FORWARD";
  } else if (cmd == "left") {
    motors(false, true);
    actualMotion = "LEFT";
  } else if (cmd == "right") {
    motors(true, false);
    actualMotion = "RIGHT";
  } else {
    motors(false, false);
    actualMotion = "STOP";
  }
}

// ----------------------------------------------------------------------------
// HELPER FUNCTIONS FOR STATUS & STRINGS
// ----------------------------------------------------------------------------
const char* getSituationString() {
  if (radarBlocked) {
    if (aiState == AI_FOREIGN) return "AI identifies foreign object";
    if (aiState == AI_KNOWN) return "AI identifies known object";
    return "Main radar detects object";
  }
  if (pathBlocked) return "Path obstacle only";
  return "No obstacles";
}

const char* getAIString() {
  switch (aiState) {
    case AI_KNOWN: return "KNOWN";
    case AI_FOREIGN: return "FOREIGN";
    case AI_PENDING: return "PENDING";
    default: return "INACTIVE";
  }
}

const char* getLaserString() {
  return (radarBlocked && aiState == AI_FOREIGN) ? "ON" : "OFF";
}

const char* getCamTriggerString() {
  return radarBlocked ? "ACTIVE (TRIGGERED)" : "INACTIVE";
}

// ----------------------------------------------------------------------------
// BUILT-IN WEB DASHBOARD (HTML / JS / CSS)
// ----------------------------------------------------------------------------
const char PAGE_HTML[] PROGMEM = R"HTML(
<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32 Integrated Vehicle & Radar System</title>
<style>
body{font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;background:#0b0f19;color:#e2e8f0;text-align:center;margin:0;padding:12px;user-select:none}
.container{max-width:540px;margin:auto}
h2{margin:6px 0;color:#60a5fa;font-size:22px}
.banner{padding:14px;border-radius:12px;margin:10px 0;font-weight:bold;font-size:17px;letter-spacing:0.5px;transition:all .3s}
.sit-clear{background:#065f46;color:#a7f3d0;border:1px solid #059669}
.sit-path{background:#854d0e;color:#fef08a;border:1px solid #ca8a04}
.sit-radar{background:#7c2d12;color:#fecaca;border:1px solid #dc2626}
.sit-known{background:#1e3a8a;color:#bfdbfe;border:1px solid #3b82f6}
.sit-foreign{background:#881337;color:#fecdd3;border:2px solid #e11d48;animation:pulse 1s infinite alternate}
@keyframes pulse{from{box-shadow:0 0 10px #e11d48}to{box-shadow:0 0 24px #f43f5e}}
.card{background:#161f30;border:1px solid #233148;border-radius:12px;padding:14px;margin:10px 0;box-shadow:0 4px 14px rgba(0,0,0,0.4)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.metric{background:#0f172a;border-radius:8px;padding:10px;border:1px solid #1e293b}
.metric span{font-size:12px;color:#94a3b8;display:block}
.metric b{font-size:18px;color:#f8fafc}
.ctrl-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:8px;max-width:320px;margin:12px auto}
button.pad{border:0;border-radius:10px;padding:18px 0;font-size:18px;font-weight:bold;color:#fff;background:#2563eb;touch-action:none;cursor:pointer}
button.pad:active{background:#1d4ed8}
button.stop{background:#dc2626}
button:disabled{background:#334155!important;color:#64748b!important;cursor:not-allowed}
.ai-actions{display:flex;gap:8px;justify-content:center;margin-top:8px}
.btn-sm{border:0;border-radius:6px;padding:8px 14px;font-weight:600;font-size:13px;cursor:pointer}
.btn-known{background:#0284c7;color:#fff}
.btn-foreign{background:#e11d48;color:#fff}
.btn-reset{background:#475569;color:#fff}
.laser-badge{display:inline-block;padding:4px 10px;border-radius:8px;font-size:14px;font-weight:bold}
.laser-off{background:#334155;color:#94a3b8}
.laser-on{background:#e11d48;color:#fff;box-shadow:0 0 12px #f43f5e}
</style></head><body><div class="container">
<h2>ESP32 AI Vehicle System</h2>
<div id="banner" class="banner sit-clear">System Initializing...</div>

<div class="card grid">
  <div class="metric"><span>Main Radar (Obstacle: &le;120cm)</span><b id="mRadar">--</b></div>
  <div class="metric"><span>Forward Path (Obstacle: &le;35cm)</span><b id="mPath">--</b></div>
  <div class="metric"><span>Radar Stepper / Servo</span><b id="mScan">--</b></div>
  <div class="metric"><span>Path Servo Angle</span><b id="mPathServo">--</b></div>
  <div class="metric"><span>AI Classification</span><b id="mAi">INACTIVE</b></div>
  <div class="metric"><span>Laser Pointer</span><b id="mLaser" class="laser-badge laser-off">OFF</b></div>
</div>

<div class="card">
  <div style="font-size:14px;color:#94a3b8;margin-bottom:6px">Vehicle Motion: <b id="mMotion" style="color:#38bdf8;font-size:16px">STOP</b></div>
  <div class="ctrl-grid">
    <div></div><button class="pad" id="btnFwd" data-c="forward">&uarr;</button><div></div>
    <button class="pad" id="btnLeft" data-c="left">&larr;</button>
    <button class="pad stop" onclick="halt()">STOP</button>
    <button class="pad" id="btnRight" data-c="right">&rarr;</button>
  </div>
  <small style="color:#64748b">Hold buttons or use Arrow keys / WASD to drive</small>
</div>

<div class="card">
  <div style="font-size:13px;color:#94a3b8;margin-bottom:6px">AI Model Bridge & Simulation Controls</div>
  <div class="ai-actions">
    <button class="btn-sm btn-known" onclick="sendAi('known')">Mark KNOWN (Safe)</button>
    <button class="btn-sm btn-foreign" onclick="sendAi('foreign')">Mark FOREIGN (Threat)</button>
    <button class="btn-sm btn-reset" onclick="sendAi('reset')">Clear AI</button>
  </div>
</div>
</div>

<script>
let held='stop',timer=null;
function sendCmd(cmd){fetch('/control?cmd='+cmd,{cache:'no-store'}).catch(()=>{});}
function halt(){clearInterval(timer);timer=null;held='stop';sendCmd('stop');}
function startCmd(cmd){
  clearInterval(timer);held=cmd;sendCmd(cmd);
  timer=setInterval(()=>{if(held===cmd)sendCmd(cmd)},200);
}
document.querySelectorAll('[data-c]').forEach(b=>{
  b.addEventListener('pointerdown',e=>{e.preventDefault();b.setPointerCapture(e.pointerId);startCmd(b.dataset.c)});
  ['pointerup','pointercancel','lostpointercapture'].forEach(ev=>b.addEventListener(ev,halt));
});
window.addEventListener('keydown',e=>{
  if(e.repeat)return;
  if(e.key==='ArrowUp'||e.key==='w')startCmd('forward');
  if(e.key==='ArrowLeft'||e.key==='a')startCmd('left');
  if(e.key==='ArrowRight'||e.key==='d')startCmd('right');
  if(e.key===' '||e.key==='s')halt();
});
window.addEventListener('keyup',e=>{if(['ArrowUp','ArrowLeft','ArrowRight','w','a','d'].includes(e.key))halt();});
window.addEventListener('blur',halt);

function sendAi(state){fetch('/ai?state='+state,{cache:'no-store'}).then(r=>r.json()).then(refresh).catch(()=>{});}

function fmt(n){return n<0?'No echo (Clear)':n.toFixed(1)+' cm'}

async function refresh(){
  try{
    let r=await fetch('/data',{cache:'no-store'});
    let d=await r.json();
    document.getElementById('mRadar').textContent=fmt(d.radar);
    document.getElementById('mPath').textContent=fmt(d.path);
    document.getElementById('mScan').textContent=d.stepper.toFixed(0)+'° / '+d.servo+'°';
    document.getElementById('mPathServo').textContent=d.pathServo+'°';
    document.getElementById('mMotion').textContent=d.motion;
    document.getElementById('mAi').textContent=d.ai;

    let lEl=document.getElementById('mLaser');
    lEl.textContent=d.laser;
    lEl.className='laser-badge '+(d.laser==='ON'?'laser-on':'laser-off');

    let b=document.getElementById('banner');
    b.textContent=d.situation.toUpperCase();
    if(d.situation.includes('foreign')) b.className='banner sit-foreign';
    else if(d.situation.includes('known')) b.className='banner sit-known';
    else if(d.situation.includes('radar')) b.className='banner sit-radar';
    else if(d.situation.includes('Path obstacle')) b.className='banner sit-path';
    else b.className='banner sit-clear';

    // Disable Forward if Path blocked or Radar blocked
    document.getElementById('btnFwd').disabled=(d.radarBlocked || d.pathBlocked);
  }catch(e){
    document.getElementById('banner').textContent='CONNECTION LOST';
  }
}
setInterval(refresh,180);refresh();
</script></body></html>
)HTML";

// ----------------------------------------------------------------------------
// ARDUINO SETUP & LOOP
// ----------------------------------------------------------------------------
void setup() {
  Serial.begin(115200);
  delay(500);
  Serial.println("\n==================================================");
  Serial.println("Starting ESP32 Intelligent Vehicle & Radar System");
  Serial.println("==================================================");

  // Vehicle Motor Relays
  digitalWrite(RELAY_LEFT, RELAY_OFF);
  digitalWrite(RELAY_RIGHT, RELAY_OFF);
  pinMode(RELAY_LEFT, OUTPUT);
  pinMode(RELAY_RIGHT, OUTPUT);
  motors(false, false);

  // Stepper Pins
  pinMode(PUL_PIN, OUTPUT);
  pinMode(DIR_PIN, OUTPUT);
  digitalWrite(PUL_PIN, LOW);
  digitalWrite(DIR_PIN, LOW);

  // Laser Pointer & Camera Trigger Output
  pinMode(INDICATOR_PIN, OUTPUT);
  digitalWrite(INDICATOR_PIN, LOW);
  pinMode(CAM_TRIGGER_PIN, OUTPUT);
  digitalWrite(CAM_TRIGGER_PIN, LOW);

  // Dual Sonar Pins
  for (int i = 0; i < 2; i++) {
    pinMode(sonar[i].trig, OUTPUT);
    digitalWrite(sonar[i].trig, LOW);
    pinMode(sonar[i].echo, INPUT);
  }

  // Radar Servo Setup (50 to 170 degrees)
  radarServo.setPeriodHertz(50);
  radarServo.attach(RADAR_SERVO_PIN, 500, 2400);
  radarServo.write(SERVO_MIN);

  // Path Servo Setup (Centered at 90 degrees)
  pathServo.setPeriodHertz(50);
  pathServo.attach(PATH_SERVO_PIN, 500, 2400);
  pathServo.write(PATH_SERVO_CENTER);

  // Start Wi-Fi SoftAP
  WiFi.mode(WIFI_AP);
  WiFi.softAP(AP_SSID, AP_PASSWORD);

  // Web Server Endpoints
  server.on("/", HTTP_GET, []() {
    server.sendHeader("Access-Control-Allow-Origin", "*");
    server.send_P(200, "text/html", PAGE_HTML);
  });

  server.on("/control", HTTP_GET, []() {
    server.sendHeader("Access-Control-Allow-Origin", "*");
    String cmd = server.arg("cmd");
    if (cmd != "forward" && cmd != "left" && cmd != "right") cmd = "stop";
    requestedMotion = cmd;
    lastCommandMs = millis();
    updateVehicle();
    server.send(200, "text/plain", actualMotion);
  });

  // AI Classification Endpoint (Accepts both GET and POST)
  auto handleAI = []() {
    server.sendHeader("Access-Control-Allow-Origin", "*");
    String state = "";
    if (server.hasArg("state")) {
      state = server.arg("state");
    } else if (server.hasArg("plain")) {
      String body = server.arg("plain");
      if (body.indexOf("foreign") >= 0) state = "foreign";
      else if (body.indexOf("known") >= 0) state = "known";
      else if (body.indexOf("pending") >= 0) state = "pending";
      else if (body.indexOf("reset") >= 0) state = "reset";
    }

    state.toLowerCase();
    if (!radarBlocked && state != "reset") {
      server.send(200, "application/json", "{\"status\":\"warning\",\"message\":\"Main radar not blocked - trigger inactive\"}");
      return;
    }

    if (state == "known") {
      aiState = AI_KNOWN;
    } else if (state == "foreign") {
      aiState = AI_FOREIGN;
    } else if (state == "pending") {
      aiState = AI_PENDING;
    } else if (state == "reset") {
      aiState = AI_INACTIVE;
    } else {
      server.send(400, "application/json", "{\"status\":\"error\",\"message\":\"Invalid state. Use known, foreign, or reset\"}");
      return;
    }

    // Immediately apply laser & motor actions
    bool laserOn = (radarBlocked && aiState == AI_FOREIGN);
    digitalWrite(INDICATOR_PIN, laserOn ? HIGH : LOW);
    updateVehicle();

    String resp = "{\"status\":\"success\",\"situation\":\"" + String(getSituationString()) + "\",\"ai\":\"" + String(getAIString()) + "\",\"laser\":\"" + String(getLaserString()) + "\"}";
    server.send(200, "application/json", resp);
  };

  server.on("/ai", HTTP_GET, handleAI);
  server.on("/ai", HTTP_POST, handleAI);

  server.on("/data", HTTP_GET, []() {
    server.sendHeader("Access-Control-Allow-Origin", "*");
    String j = "{";
    j += "\"situation\":\"" + String(getSituationString()) + "\"";
    j += ",\"radar\":" + String(sonar[0].cm, 1);
    j += ",\"path\":" + String(sonar[1].cm, 1);
    j += ",\"radarBlocked\":" + String(radarBlocked ? "true" : "false");
    j += ",\"pathBlocked\":" + String(pathBlocked ? "true" : "false");
    j += ",\"stepper\":" + String(pulsePosition * 360.0f / STEPS_PER_REV, 1);
    j += ",\"servo\":" + String(radarAngle);
    j += ",\"pathServo\":" + String(pathAngle);
    j += ",\"motion\":\"" + actualMotion + "\"";
    j += ",\"ai\":\"" + String(getAIString()) + "\"";
    j += ",\"laser\":\"" + String(getLaserString()) + "\"";
    j += ",\"camTrigger\":\"" + String(getCamTriggerString()) + "\"";
    j += "}";
    server.send(200, "application/json", j);
  });

  server.begin();
  Serial.println("[SUCCESS] Web server started.");
  Serial.print("Vehicle AP IP: ");
  Serial.println(WiFi.softAPIP());
  Serial.println("==================================================\n");
}

void loop() {
  pollSonars();
  updateSafety();
  updatePath();
  updateVehicle();
  updateRadarMotion();
  server.handleClient();
}
