 #include <WiFi.h>
#include <WebServer.h>
#include "esp_camera.h"
#include "camera_pins.h"

// Hardware Trigger from Main ESP32 (GPIO16 -> ESP32-CAM GPIO13)
#define TRIGGER_INPUT_PIN 13

// Access Point Settings (Connect laptop to this Wi-Fi network)
const char* AP_SSID = "ESP32CAM_TEST";
const char* AP_PASSWORD = "12345678";

WebServer server(80);

// Hardware Action: Flash Alarm LED
bool flashActive = false;

const char INDEX_HTML[] PROGMEM = R"rawliteral(
<!doctype html><html><head>
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ESP32-CAM OV3660 AI Node</title>
<style>
body{margin:0;padding:18px;background:#0d1117;color:#f0f6fc;font-family:-apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;text-align:center}
.card{max-width:640px;margin:auto;padding:20px;background:#161b22;border:1px solid #30363d;border-radius:12px;box-shadow:0 8px 24px rgba(0,0,0,0.5)}
h2{color:#58a6ff;margin-top:0}
img{width:100%;max-width:480px;height:auto;background:#000;border-radius:8px;border:1px solid #30363d}
p{color:#8b949e;font-size:0.9rem}
.badge{display:inline-block;padding:4px 10px;border-radius:12px;background:#238636;color:#fff;font-weight:bold;font-size:0.75rem;margin-bottom:12px}
.badge-trig{background:#e11d48}
.btn{display:inline-block;margin:6px;padding:8px 16px;background:#1f6feb;color:#fff;text-decoration:none;border-radius:6px;font-size:0.85rem;font-weight:600}
</style></head><body>
<div class="card">
<span id="badge" class="badge">AI VISION NODE ACTIVE</span>
<h2>ESP32-CAM OV3660 Camera</h2>
<img id="camera" src="/capture" alt="Capturing from OV3660...">
<p id="status">Connecting to camera sensor...</p>
<p>Feed ready for Python AI Detection Server at <b>http://192.168.4.1/capture</b></p>
<p>Hardware Trigger Input (GPIO13): <b id="trigStatus">LOW</b></p>
<a href="/action?flash=1" target="_blank" class="btn">Test Flash Action</a>
</div>
<script>
const img = document.getElementById('camera');
const statusText = document.getElementById('status');
const trigStatus = document.getElementById('trigStatus');
const badge = document.getElementById('badge');

img.onload = () => statusText.textContent = 'Camera active: frames refreshing automatically.';
img.onerror = () => statusText.textContent = 'Capture failed. Check 5V power supply.';
setInterval(() => { img.src = '/capture?t=' + Date.now(); }, 500);

async function checkStatus() {
  try {
    let res = await fetch('/status');
    let data = await res.json();
    trigStatus.textContent = data.triggered ? 'HIGH (TRIGGERED BY RADAR)' : 'LOW (IDLE)';
    if (data.triggered) {
      badge.textContent = 'RADAR DETECTED OBJECT - INFERENCE TRIGGERED';
      badge.className = 'badge badge-trig';
    } else {
      badge.textContent = 'AI VISION NODE ACTIVE';
      badge.className = 'badge';
    }
  } catch (e) {}
}
setInterval(checkStatus, 300);
</script></body></html>
)rawliteral";

void handleRoot() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.send_P(200, "text/html", INDEX_HTML);
}

void handleCapture() {
  camera_fb_t* fb = esp_camera_fb_get();
  if (!fb) {
    server.send(500, "text/plain", "Camera capture failed");
    return;
  }

  if (fb->format != PIXFORMAT_JPEG) {
    esp_camera_fb_return(fb);
    server.send(500, "text/plain", "Camera did not return JPEG");
    return;
  }

  // Set CORS headers so the Python AI server & browser can fetch directly
  server.sendHeader("Access-Control-Allow-Origin", "*");
  server.sendHeader("Access-Control-Allow-Methods", "GET, OPTIONS");
  server.setContentLength(fb->len);
  server.send(200, "image/jpeg", "");

  WiFiClient client = server.client();
  client.write(fb->buf, fb->len);
  esp_camera_fb_return(fb);
}

// Physical Action Endpoint: Triggered by AI model when foreign object is detected
void handleAction() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  if (server.hasArg("flash")) {
    int val = server.arg("flash").toInt();
    flashActive = (val == 1);
    digitalWrite(FLASH_LED_PIN, flashActive ? HIGH : LOW);
  }
  char resp[80];
  snprintf(resp, sizeof(resp), "{\"status\":\"success\",\"flash_action\":%s}", flashActive ? "true" : "false");
  server.send(200, "application/json", resp);
}

// Diagnostics & Trigger Status Endpoint
void handleStatus() {
  server.sendHeader("Access-Control-Allow-Origin", "*");
  bool triggered = (digitalRead(TRIGGER_INPUT_PIN) == HIGH);
  char resp[120];
  snprintf(resp, sizeof(resp), "{\"status\":\"online\",\"triggered\":%s,\"flash\":%s}",
           triggered ? "true" : "false", flashActive ? "true" : "false");
  server.send(200, "application/json", resp);
}

void startCamera() {
  camera_config_t config = {};
  config.ledc_channel = LEDC_CHANNEL_0;
  config.ledc_timer = LEDC_TIMER_0;
  config.pin_d0 = Y2_GPIO_NUM;
  config.pin_d1 = Y3_GPIO_NUM;
  config.pin_d2 = Y4_GPIO_NUM;
  config.pin_d3 = Y5_GPIO_NUM;
  config.pin_d4 = Y6_GPIO_NUM;
  config.pin_d5 = Y7_GPIO_NUM;
  config.pin_d6 = Y8_GPIO_NUM;
  config.pin_d7 = Y9_GPIO_NUM;
  config.pin_xclk = XCLK_GPIO_NUM;
  config.pin_pclk = PCLK_GPIO_NUM;
  config.pin_vsync = VSYNC_GPIO_NUM;
  config.pin_href = HREF_GPIO_NUM;
  config.pin_sccb_sda = SIOD_GPIO_NUM;
  config.pin_sccb_scl = SIOC_GPIO_NUM;
  config.pin_pwdn = PWDN_GPIO_NUM;
  config.pin_reset = RESET_GPIO_NUM;
  config.xclk_freq_hz = 20000000;
  config.pixel_format = PIXFORMAT_JPEG;
  config.frame_size = FRAMESIZE_QVGA;     // 320x240 (Matches AI model input)
  config.jpeg_quality = 12;
  config.fb_count = 1;

  if (psramFound()) {
    config.fb_location = CAMERA_FB_IN_PSRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    Serial.println("[INFO] PSRAM detected");
  } else {
    config.fb_location = CAMERA_FB_IN_DRAM;
    config.grab_mode = CAMERA_GRAB_WHEN_EMPTY;
    config.frame_size = FRAMESIZE_QQVGA;
    Serial.println("[WARN] PSRAM not detected - using QQVGA resolution");
  }

  esp_err_t err = esp_camera_init(&config);
  if (err != ESP_OK) {
    Serial.printf("[ERROR] Camera init failed: 0x%x\n", err);
    while (true) delay(1000);
  }

  sensor_t* sensor = esp_camera_sensor_get();
  if (sensor) {
    Serial.printf("[INFO] Camera sensor PID: 0x%04X\n", sensor->id.PID);
    if (sensor->id.PID == OV3660_PID) {
      Serial.println("[SUCCESS] OV3660 sensor detected");
      sensor->set_vflip(sensor, 1);
      sensor->set_brightness(sensor, 1);
      sensor->set_saturation(sensor, -2);
    } else {
      Serial.println("[INFO] Camera initialized (OV2640 compatible)");
    }
  }
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  Serial.println("\n========================================");
  Serial.println("Starting AI-Thinker ESP32-CAM Vision Node");
  Serial.println("========================================");

  // Setup Flash LED for hardware action triggers
  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);

  // Setup Hardware Trigger Input from Main ESP32
  pinMode(TRIGGER_INPUT_PIN, INPUT_PULLDOWN);

  startCamera();

  WiFi.mode(WIFI_AP);
  WiFi.setSleep(false);
  if (!WiFi.softAP(AP_SSID, AP_PASSWORD)) {
    Serial.println("[ERROR] Wi-Fi AP start failed");
    while (true) delay(1000);
  }

  server.on("/", HTTP_GET, handleRoot);
  server.on("/capture", HTTP_GET, handleCapture);
  server.on("/action", HTTP_GET, handleAction);
  server.on("/status", HTTP_GET, handleStatus);
  server.begin();

  Serial.println("[SUCCESS] Camera Node ready!");
  Serial.print("Wi-Fi SSID: "); Serial.println(AP_SSID);
  Serial.print("Password:   "); Serial.println(AP_PASSWORD);
  Serial.print("Camera URL: http://"); Serial.println(WiFi.softAPIP());
  Serial.println("Endpoint:   http://192.168.4.1/capture");
  Serial.println("========================================\n");
}

void loop() {
  server.handleClient();
  delay(2);
}
