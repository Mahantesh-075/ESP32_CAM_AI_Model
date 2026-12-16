/**
 * ESP32-CAM AI Vision & Multi-Domain Threat Action Controller
 * Features:
 * - Domain Presets: Airspace/Perimeter, Warehouse & Medical Platforms
 * - Accurate Drone vs. Aeroplane vs. Helicopter identification
 * - Real-time hollow bounding boxes: Red for Harmful/Foreign, Green for Known/Harmless
 * - Instant "Foreign Object Detected!" modal popup, audio siren, and ESP32 hardware flash triggers
 */

// Global State
let isStreaming = true;
let currentSource = "esp32";
let esp32Ip = "192.168.4.1";
let confThreshold = 0.35;
let soundEnabled = true;
let currentDomain = "perimeter";

let foreignClasses = ["drone", "aeroplane", "helicopter", "knife", "scissors", "suspicious bag", "bottle", "cup"];
let harmlessClasses = ["own people", "own vehicle", "laptop", "mobile phone", "chair", "wheelchair / bed", "storage box"];
let domainPresets = {};

let webcamStream = null;
let captureInterval = null;
let isProcessingFrame = false;
let lastAlertTimestamp = 0;
let snoozeUntil = 0;
let frameCount = 0;
let lastFpsTime = performance.now();
let audioCtx = null;

// DOM Elements
const streamImage = document.getElementById("streamImage");
const webcamVideo = document.getElementById("webcamVideo");
const detectionCanvas = document.getElementById("detectionCanvas");
const ctx = detectionCanvas.getContext("2d");
const feedOverlay = document.getElementById("feedOverlay");
const overlayMessage = document.getElementById("overlayMessage");
const alertBorder = document.getElementById("alertBorder");
const actionBar = document.getElementById("actionBar");
const actionStatusText = document.getElementById("actionStatusText");

const sourceSelect = document.getElementById("sourceSelect");
const esp32IpInput = document.getElementById("esp32IpInput");
const connectIpBtn = document.getElementById("connectIpBtn");
const toggleStreamBtn = document.getElementById("toggleStreamBtn");
const flashActionBtn = document.getElementById("flashActionBtn");
const confSlider = document.getElementById("confSlider");
const confValDisplay = document.getElementById("confValDisplay");
const audioToggle = document.getElementById("audioToggle");
const harmfulTagsContainer = document.getElementById("harmfulTagsContainer");
const harmlessTagsContainer = document.getElementById("harmlessTagsContainer");
const domainBadge = document.getElementById("domainBadge");

const fpsCount = document.getElementById("fpsCount");
const latencyCount = document.getElementById("latencyCount");
const foreignCount = document.getElementById("foreignCount");
const safeCount = document.getElementById("safeCount");
const incidentCount = document.getElementById("incidentCount");
const modelStatusText = document.getElementById("modelStatusText");
const esp32Pill = document.getElementById("esp32Pill");
const esp32StatusText = document.getElementById("esp32StatusText");
const historyList = document.getElementById("historyList");

// Modal Elements
const alertModal = document.getElementById("alertModal");
const modalObjectClass = document.getElementById("modalObjectClass");
const modalConfidenceBar = document.getElementById("modalConfidenceBar");
const modalConfidenceText = document.getElementById("modalConfidenceText");
const modalTimestamp = document.getElementById("modalTimestamp");
const modalActionText = document.getElementById("modalActionText");
const modalSnapshotImg = document.getElementById("modalSnapshotImg");
const dismissAlertBtn = document.getElementById("dismissAlertBtn");
const snoozeAlertBtn = document.getElementById("snoozeAlertBtn");
const testAlertBtn = document.getElementById("testAlertBtn");

// ----------------------------------------------------------------------------
// Audio Alarm Synthesizer (Web Audio API)
// ----------------------------------------------------------------------------
function initAudio() {
  if (!audioCtx) {
    audioCtx = new (window.AudioContext || window.webkitAudioContext)();
  }
}

function playSecurityAlarm() {
  if (!soundEnabled) return;
  try {
    initAudio();
    if (audioCtx.state === "suspended") {
      audioCtx.resume();
    }
    const now = audioCtx.currentTime;

    // Dual-tone urgent alert siren
    const osc1 = audioCtx.createOscillator();
    const gain1 = audioCtx.createGain();
    osc1.type = "sawtooth";
    osc1.frequency.setValueAtTime(880, now);
    osc1.frequency.exponentialRampToValueAtTime(1200, now + 0.15);
    gain1.gain.setValueAtTime(0.25, now);
    gain1.gain.exponentialRampToValueAtTime(0.01, now + 0.15);
    osc1.connect(gain1);
    gain1.connect(audioCtx.destination);
    osc1.start(now);
    osc1.stop(now + 0.15);

    const osc2 = audioCtx.createOscillator();
    const gain2 = audioCtx.createGain();
    osc2.type = "sine";
    osc2.frequency.setValueAtTime(1350, now + 0.18);
    osc2.frequency.exponentialRampToValueAtTime(950, now + 0.35);
    gain2.gain.setValueAtTime(0.25, now + 0.18);
    gain2.gain.exponentialRampToValueAtTime(0.01, now + 0.35);
    osc2.connect(gain2);
    gain2.connect(audioCtx.destination);
    osc2.start(now + 0.18);
    osc2.stop(now + 0.35);
  } catch (e) {
    console.warn("Audio alarm error:", e);
  }
}

// ----------------------------------------------------------------------------
// Domain Presets & Threat Matrix Setup
// ----------------------------------------------------------------------------
function setupDomainButtons() {
  document.querySelectorAll(".domain-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".domain-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      const dom = btn.dataset.domain;
      switchDomain(dom);
    });
  });
}

function switchDomain(domainKey) {
  currentDomain = domainKey;
  if (domainPresets[domainKey]) {
    foreignClasses = [...domainPresets[domainKey].harmful];
    domainBadge.textContent = domainPresets[domainKey].name;
  }
  renderClassificationMatrix();
  syncConfigToServer();
}

function renderClassificationMatrix() {
  // Harmful / Threat Tags
  harmfulTagsContainer.innerHTML = "";
  foreignClasses.forEach(cls => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tag-btn is-foreign";
    btn.textContent = `🚨 ${cls}`;
    btn.title = "Click to mark as harmless";
    btn.onclick = () => toggleClassCategory(cls);
    harmfulTagsContainer.appendChild(btn);
  });

  // Harmless / Authorized Tags
  harmlessTagsContainer.innerHTML = "";
  harmlessClasses.filter(c => !foreignClasses.includes(c)).forEach(cls => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "tag-btn is-harmless";
    btn.textContent = `🛡️ ${cls}`;
    btn.title = "Click to mark as harmful threat";
    btn.onclick = () => toggleClassCategory(cls);
    harmlessTagsContainer.appendChild(btn);
  });
}

function toggleClassCategory(cls) {
  if (foreignClasses.includes(cls)) {
    foreignClasses = foreignClasses.filter(c => c !== cls);
  } else {
    foreignClasses.push(cls);
  }
  renderClassificationMatrix();
  syncConfigToServer();
}

function syncConfigToServer() {
  fetch("/api/config", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      esp32_ip: esp32Ip,
      domain: currentDomain,
      confidence_threshold: confThreshold,
      foreign_objects: foreignClasses,
      source_mode: currentSource,
      sound_enabled: soundEnabled
    })
  }).catch(e => console.warn("Config sync error:", e));
}

// ----------------------------------------------------------------------------
// Image Capture & Feed Processing
// ----------------------------------------------------------------------------
function startFeed() {
  if (captureInterval) clearInterval(captureInterval);

  if (currentSource === "esp32") {
    stopWebcam();
    webcamVideo.style.display = "none";
    streamImage.style.display = "block";
    feedOverlay.classList.remove("hidden");
    overlayMessage.textContent = `Connecting to ESP32-CAM (${esp32Ip})...`;
    captureInterval = setInterval(pollEsp32Frame, 350);
  } else if (currentSource === "webcam") {
    streamImage.style.display = "none";
    webcamVideo.style.display = "block";
    startWebcam();
  } else if (currentSource === "simulation") {
    stopWebcam();
    webcamVideo.style.display = "none";
    streamImage.style.display = "none";
    feedOverlay.classList.add("hidden");
    captureInterval = setInterval(runSimulationLoop, 200);
  }
}

// 1. ESP32 Polling Mode
async function pollEsp32Frame() {
  if (!isStreaming || isProcessingFrame) return;
  isProcessingFrame = true;

  try {
    const res = await fetch("/api/fetch_esp32_frame");
    const data = await res.json();
    if (data.status === "success") {
      feedOverlay.classList.add("hidden");
      esp32Pill.className = "status-pill status-online";
      esp32StatusText.textContent = `ESP32CAM_TEST (Online)`;

      streamImage.src = data.image_b64;
      streamImage.onload = () => {
        handleDetections(data, streamImage.naturalWidth, streamImage.naturalHeight);
      };
    } else {
      esp32Pill.className = "status-pill status-alert";
      esp32StatusText.textContent = `Node: Offline`;
      overlayMessage.textContent = `Could not reach ${esp32Ip}. Connect to Wi-Fi "ESP32CAM_TEST".`;
      feedOverlay.classList.remove("hidden");
    }
  } catch (err) {
    esp32Pill.className = "status-pill status-alert";
    esp32StatusText.textContent = `Node: Error`;
  } finally {
    isProcessingFrame = false;
    updateFps();
  }
}

// 2. Local Webcam Mode
async function startWebcam() {
  try {
    feedOverlay.classList.remove("hidden");
    overlayMessage.textContent = "Accessing Laptop Webcam...";
    webcamStream = await navigator.mediaDevices.getUserMedia({
      video: { width: { ideal: 320 }, height: { ideal: 240 } }
    });
    webcamVideo.srcObject = webcamStream;
    webcamVideo.onloadedmetadata = () => {
      feedOverlay.classList.add("hidden");
      captureInterval = setInterval(captureWebcamFrame, 250);
    };
  } catch (err) {
    feedOverlay.classList.remove("hidden");
    overlayMessage.textContent = "Webcam unavailable.";
  }
}

function stopWebcam() {
  if (webcamStream) {
    webcamStream.getTracks().forEach(t => t.stop());
    webcamStream = null;
  }
}

async function captureWebcamFrame() {
  if (!isStreaming || isProcessingFrame || webcamVideo.readyState !== 4) return;
  isProcessingFrame = true;

  try {
    const tempCanvas = document.createElement("canvas");
    tempCanvas.width = 320;
    tempCanvas.height = 240;
    const tempCtx = tempCanvas.getContext("2d");
    tempCtx.drawImage(webcamVideo, 0, 0, 320, 240);

    const b64 = tempCanvas.toDataURL("image/jpeg", 0.85);
    const res = await fetch("/api/detect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image: b64 })
    });
    const data = await res.json();
    if (data.status === "success") {
      handleDetections(data, 320, 240);
    }
  } catch (e) {
    console.warn("Webcam inference error:", e);
  } finally {
    isProcessingFrame = false;
    updateFps();
  }
}

// 3. Multi-Domain Simulation Mode
let simTick = 0;
function runSimulationLoop() {
  simTick++;
  const w = 320;
  const h = 240;
  detectionCanvas.width = w;
  detectionCanvas.height = h;

  ctx.fillStyle = "#0c1017";
  ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = "#161e2e";
  ctx.lineWidth = 1;
  for (let x = 0; x < w; x += 32) {
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h); ctx.stroke();
  }
  for (let y = 0; y < h; y += 32) {
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
  }

  let simDetections = [];
  if (currentDomain === "warehouse") {
    // Warehouse simulation: worker (harmless) + box cutter / knife (harmful)
    const workerBox = [40, 50, 60, 140];
    const knifeBox = [160, 120, 45, 30];
    ctx.fillStyle = "#2d3748"; ctx.fillRect(...workerBox);
    ctx.fillStyle = "#ff2d55"; ctx.fillRect(...knifeBox);
    simDetections = [
      { class: "own people", confidence: 91.2, box: workerBox, is_foreign: foreignClasses.includes("own people") },
      { class: "knife", confidence: 89.5, box: knifeBox, is_foreign: foreignClasses.includes("knife") }
    ];
  } else if (currentDomain === "medical") {
    // Medical simulation: doctor/nurse + sharp scissors
    const staffBox = [40, 50, 60, 140];
    const scissorsBox = [170, 110, 40, 40];
    ctx.fillStyle = "#2d3748"; ctx.fillRect(...staffBox);
    ctx.fillStyle = "#ff2d55"; ctx.fillRect(...scissorsBox);
    simDetections = [
      { class: "own people", confidence: 93.0, box: staffBox, is_foreign: foreignClasses.includes("own people") },
      { class: "scissors", confidence: 88.4, box: scissorsBox, is_foreign: foreignClasses.includes("scissors") }
    ];
  } else {
    // Airspace/Perimeter simulation: Quadcopter Drone + Authorized Laptop
    const droneX = 65 + Math.sin(simTick * 0.1) * 45;
    const droneY = 45 + Math.cos(simTick * 0.08) * 20;
    const droneBox = [Math.round(droneX), Math.round(droneY), 55, 45];
    const laptopBox = [180, 130, 60, 45];
    ctx.fillStyle = "#ff2d55"; ctx.fillRect(...droneBox);
    ctx.fillStyle = "#2d3748"; ctx.fillRect(...laptopBox);
    simDetections = [
      { class: "drone", confidence: 98.4, box: droneBox, is_foreign: foreignClasses.includes("drone") },
      { class: "laptop", confidence: 94.1, box: laptopBox, is_foreign: foreignClasses.includes("laptop") }
    ];
  }

  const hasForeign = simDetections.some(d => d.is_foreign);
  const foreignItems = simDetections.filter(d => d.is_foreign);
  const data = {
    total_detections: simDetections.length,
    foreign_detected: hasForeign,
    active_foreign_objects: foreignItems,
    detections: simDetections,
    latency_ms: 18.2,
    action_taken: hasForeign ? `ACTION TRIGGERED: Detected ${foreignItems[0].class.toUpperCase()} threat!` : "Monitoring active - Objects authorized",
    alert_event: hasForeign ? {
      id: Date.now(),
      timestamp: new Date().toLocaleTimeString(),
      class: foreignItems[0].class,
      confidence: foreignItems[0].confidence,
      action: "ACTION: Alert modal active & alarm siren sounded"
    } : null
  };

  handleDetections(data, w, h, true);
  updateFps();
}

// ----------------------------------------------------------------------------
// AI Detection Overlay & Action Trigger Execution
// ----------------------------------------------------------------------------
function handleDetections(data, naturalWidth, naturalHeight, skipClear = false) {
  if (detectionCanvas.width !== naturalWidth || detectionCanvas.height !== naturalHeight) {
    detectionCanvas.width = naturalWidth;
    detectionCanvas.height = naturalHeight;
  }

  if (!skipClear) {
    ctx.clearRect(0, 0, detectionCanvas.width, detectionCanvas.height);
  }

  // Update Telemetry
  latencyCount.textContent = `${data.latency_ms || 0} ms`;
  resCount.textContent = `${naturalWidth}x${naturalHeight}`;
  const totalDets = data.detections || [];
  const foreignDets = totalDets.filter(d => d.is_foreign);
  const harmlessDets = totalDets.filter(d => !d.is_foreign);

  foreignCount.textContent = foreignDets.length;
  safeCount.textContent = harmlessDets.length;

  if (data.action_taken) {
    actionStatusText.textContent = data.action_taken;
    if (data.foreign_detected) {
      actionBar.classList.add("threat-active");
    } else {
      actionBar.classList.remove("threat-active");
    }
  }

  // Draw Hollow Bounding Boxes
  totalDets.forEach(det => {
    const [x, y, w, h] = det.box;
    const isForeign = det.is_foreign;

    const strokeColor = isForeign ? "#ff2d55" : "#00e676";
    const labelBg = isForeign ? "rgba(255, 45, 85, 0.95)" : "rgba(0, 230, 118, 0.95)";
    const tagPrefix = isForeign ? "🚨 [FOREIGN]" : "🛡️ [KNOWN]";
    const tagText = `${tagPrefix} ${det.class.toUpperCase()} ${det.confidence}%`;

    // 1. Hollow rectangle outline (report section 8)
    ctx.strokeStyle = strokeColor;
    ctx.lineWidth = 2;
    ctx.strokeRect(x, y, w, h);

    // 2. Corner indicators
    const corner = 6;
    ctx.lineWidth = 3;
    ctx.beginPath(); ctx.moveTo(x, y + corner); ctx.lineTo(x, y); ctx.lineTo(x + corner, y); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x + w - corner, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + corner); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x, y + h - corner); ctx.lineTo(x, y + h); ctx.lineTo(x + corner, y + h); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x + w - corner, y + h); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w, y + h - corner); ctx.stroke();

    // 3. Label tag banner
    ctx.font = "bold 11px monospace";
    const tagW = ctx.measureText(tagText).width + 12;
    const tagY = Math.max(0, y - 18);
    ctx.fillStyle = labelBg;
    ctx.fillRect(x, tagY, tagW, 18);
    ctx.fillStyle = isForeign ? "#ffffff" : "#05150d";
    ctx.fillText(tagText, x + 6, tagY + 13);
  });

  // Perimeter strobe
  if (data.foreign_detected) {
    alertBorder.classList.add("active");
  } else {
    alertBorder.classList.remove("active");
  }

  // Trigger Action Popup Modal
  const now = Date.now();
  if (data.foreign_detected && now > snoozeUntil) {
    if (now - lastAlertTimestamp > 3500) {
      lastAlertTimestamp = now;
      const primaryAlert = foreignDets[0] || { class: "Foreign Object", confidence: 90 };
      triggerAlertAction(primaryAlert, data.alert_event);
    }
  }

  if (data.alert_event) {
    refreshHistory();
  }
}

// ----------------------------------------------------------------------------
// Action Popup Modal Trigger
// ----------------------------------------------------------------------------
function triggerAlertAction(objData, alertEvent) {
  playSecurityAlarm();

  modalObjectClass.textContent = (objData.class || "FOREIGN THREAT").toUpperCase();
  const conf = Math.round(objData.confidence || 85);
  modalConfidenceText.textContent = `${conf}%`;
  modalConfidenceBar.style.width = `${conf}%`;
  modalTimestamp.textContent = alertEvent?.timestamp || new Date().toLocaleString();
  if (alertEvent?.action) {
    modalActionText.textContent = alertEvent.action;
  }

  if (alertEvent && alertEvent.snapshot_url) {
    modalSnapshotImg.src = alertEvent.snapshot_url;
  } else {
    modalSnapshotImg.src = detectionCanvas.toDataURL("image/jpeg");
  }

  alertModal.classList.add("show");
  alertModal.setAttribute("aria-hidden", "false");
}

function dismissAlert() {
  alertModal.classList.remove("show");
  alertModal.setAttribute("aria-hidden", "true");
}

function snoozeAlert() {
  snoozeUntil = Date.now() + 10000;
  dismissAlert();
}

// ----------------------------------------------------------------------------
// History & Telemetry Helpers
// ----------------------------------------------------------------------------
async function refreshHistory() {
  try {
    const res = await fetch("/api/history");
    const data = await res.json();
    if (data.status === "success" && data.history) {
      incidentCount.textContent = data.count || data.history.length;
      if (data.history.length === 0) {
        historyList.innerHTML = `<div class="history-empty">No incidents recorded yet.</div>`;
        return;
      }
      historyList.innerHTML = data.history.slice(0, 15).map(item => `
        <div class="history-item">
          ${item.snapshot_url ? `<img src="${item.snapshot_url}" class="history-thumb" alt="incident" />` : ''}
          <div class="history-info">
            <div class="history-class">${item.class} (${item.confidence}%)</div>
            <div class="history-time">${item.timestamp}</div>
          </div>
          <span class="badge badge-accent">Threat</span>
        </div>
      `).join("");
    }
  } catch (e) {
    console.warn("History fetch error:", e);
  }
}

function updateFps() {
  frameCount++;
  const now = performance.now();
  if (now - lastFpsTime >= 1000) {
    fpsCount.textContent = frameCount;
    frameCount = 0;
    lastFpsTime = now;
  }
}

// ----------------------------------------------------------------------------
// Event Listeners
// ----------------------------------------------------------------------------
sourceSelect.addEventListener("change", (e) => {
  currentSource = e.target.value;
  startFeed();
});

connectIpBtn.addEventListener("click", () => {
  esp32Ip = esp32IpInput.value.trim();
  syncConfigToServer();
  if (currentSource === "esp32") startFeed();
});

toggleStreamBtn.addEventListener("click", () => {
  isStreaming = !isStreaming;
  toggleStreamBtn.textContent = isStreaming ? "Pause Feed" : "Resume Feed";
});

flashActionBtn.addEventListener("click", () => {
  fetch("/api/trigger_hardware_action", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ flash: 1 })
  }).then(r => r.json()).then(d => {
    actionStatusText.textContent = "ACTION EXECUTED: Hardware Flash LED pulsed on ESP32-CAM";
    setTimeout(() => {
      fetch("/api/trigger_hardware_action", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flash: 0 })
      });
    }, 500);
  });
});

confSlider.addEventListener("input", (e) => {
  confThreshold = parseInt(e.target.value) / 100;
  confValDisplay.textContent = `${e.target.value}%`;
  syncConfigToServer();
});

audioToggle.addEventListener("change", (e) => {
  soundEnabled = e.target.checked;
  if (soundEnabled) initAudio();
  syncConfigToServer();
});

dismissAlertBtn.addEventListener("click", dismissAlert);
snoozeAlertBtn.addEventListener("click", snoozeAlert);

testAlertBtn.addEventListener("click", () => {
  fetch("/api/trigger_test_alert", { method: "POST" })
    .then(r => r.json())
    .then(d => {
      triggerAlertAction({ class: "drone", confidence: 98.6 }, d.alert_event);
      refreshHistory();
    });
});

document.getElementById("clearLogBtn").addEventListener("click", () => {
  fetch("/api/clear_history", { method: "POST" }).then(() => refreshHistory());
});

// ----------------------------------------------------------------------------
// ESP32 Vehicle & Radar Telemetry Bridge
// ----------------------------------------------------------------------------
const vehicleConnBadge = document.getElementById("vehicleConnBadge");
const vehicleSituationBanner = document.getElementById("vehicleSituationBanner");
const vRadarVal = document.getElementById("vRadarVal");
const vPathVal = document.getElementById("vPathVal");
const vMotionVal = document.getElementById("vMotionVal");
const vLaserVal = document.getElementById("vLaserVal");
const vehicleIpInput = document.getElementById("vehicleIpInput");
const setVehicleIpBtn = document.getElementById("setVehicleIpBtn");
const vSendKnownBtn = document.getElementById("vSendKnownBtn");
const vSendForeignBtn = document.getElementById("vSendForeignBtn");

async function pollVehicleTelemetry() {
  try {
    const res = await fetch("/api/vehicle/telemetry", { cache: "no-store" });
    const data = await res.json();
    if (data.status === "success" && data.telemetry) {
      const t = data.telemetry;
      if (t.connected) {
        vehicleConnBadge.textContent = "Vehicle Online";
        vehicleConnBadge.className = "badge badge-success";
      } else {
        vehicleConnBadge.textContent = "Offline / Searching";
        vehicleConnBadge.className = "badge";
      }

      const sit = t.situation || "No obstacles";
      vehicleSituationBanner.textContent = "Situation: " + sit;
      vehicleSituationBanner.className = "vehicle-banner";
      if (sit.toLowerCase().includes("foreign")) vehicleSituationBanner.classList.add("sit-foreign");
      else if (sit.toLowerCase().includes("known")) vehicleSituationBanner.classList.add("sit-known");
      else if (sit.toLowerCase().includes("radar")) vehicleSituationBanner.classList.add("sit-radar");
      else if (sit.toLowerCase().includes("path")) vehicleSituationBanner.classList.add("sit-path");

      vRadarVal.textContent = t.radar < 0 ? "No echo (Clear)" : t.radar.toFixed(1) + " cm";
      vPathVal.textContent = t.path < 0 ? "No echo (Clear)" : t.path.toFixed(1) + " cm";
      vMotionVal.textContent = t.motion || "STOP";
      vLaserVal.textContent = t.laser || "OFF";
      vLaserVal.style.color = (t.laser === "ON") ? "#ff2d55" : "inherit";
    }
  } catch (e) {
    vehicleConnBadge.textContent = "Server Error";
  }
}
setInterval(pollVehicleTelemetry, 500);

if (setVehicleIpBtn) {
  setVehicleIpBtn.addEventListener("click", () => {
    const vip = vehicleIpInput.value.trim();
    fetch("/api/config", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ vehicle_ip: vip })
    }).then(r => r.json()).then(d => {
      actionStatusText.textContent = `Vehicle target IP updated: ${vip}`;
    });
  });
}

if (vSendKnownBtn) {
  vSendKnownBtn.addEventListener("click", () => {
    fetch("/api/vehicle/ai", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state: "known" })
    }).then(r => r.json()).then(d => {
      actionStatusText.textContent = "Manually sent: KNOWN object state to vehicle";
    });
  });
}

if (vSendForeignBtn) {
  vSendForeignBtn.addEventListener("click", () => {
    fetch("/api/vehicle/ai", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ state: "foreign" })
    }).then(r => r.json()).then(d => {
      actionStatusText.textContent = "Manually sent: FOREIGN threat state to vehicle (Laser ON)";
    });
  });
}

window.addEventListener("DOMContentLoaded", () => {
  setupDomainButtons();
  startFeed();
  refreshHistory();
  pollVehicleTelemetry();
  fetch("/api/config")
    .then(r => r.json())
    .then(d => {
      if (d.status === "success" && d.config) {
        esp32Ip = d.config.esp32_ip || "192.168.4.1";
        esp32IpInput.value = esp32Ip;
        if (vehicleIpInput && d.config.vehicle_ip) {
          vehicleIpInput.value = d.config.vehicle_ip;
        }
        domainPresets = d.config.domain_presets || {};
        currentDomain = d.config.current_domain || "perimeter";
        foreignClasses = d.config.foreign_objects || foreignClasses;
        harmlessClasses = d.config.harmless_classes || harmlessClasses;
        domainBadge.textContent = domainPresets[currentDomain]?.name || "Perimeter Mode";
        renderClassificationMatrix();
      }
    });
});
