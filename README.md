# BENAX AI-Powered Single-Speaker Camera Control System

**Organization:** BENAX Technologies Ltd  
**Assessment:** Integrated AI + Embedded Systems (Team 213)

An AI-powered camera control system for live presentations, lectures, and video-conferencing. The system locks onto one pre-enrolled speaker and tracks that individual even when other faces appear in the frame.

## System Overview

| Component | Role |
|-----------|------|
| **PC (Vision Node)** | Camera input, face detection, single-identity recognition, tracking, MQTT command generation |
| **MQTT Broker** | Wi-Fi message bus between PC, ESP8266, and dashboard |
| **ESP8266** | MQTT subscriber, servo PWM control (GPIO14 / D5) |
| **Servo Motor** | Horizontal camera rotation to keep speaker centered |
| **Web Dashboard** | Real-time tracking status, confidence, and event log |

## Features

- **Speaker Enrollment** — Capture 10–30 face samples, generate one embedding template
- **Single-Identity Recognition** — Lock onto enrolled speaker, ignore all other faces
- **Tracking & Motion Control** — `MOVED_LEFT`, `MOVED_RIGHT`, `CENTERED`, `STOPPED`, `OUT_OF_FRAME`, `SCAN`
- **Re-acquisition** — Controlled search when speaker is temporarily occluded
- **Evidence Logging** — CSV + JSON logs with speaker ID, confidence, timestamps, motor commands

## Recognize → Track → Command Pipeline

```mermaid
flowchart TD
    A[USB Camera Frame] --> B[Haar Face Detection]
    B --> C[MediaPipe 5-Point Landmarks]
    C --> D[ArcFace Embedding per Face]
    D --> E{Match Enrolled Speaker?}
    E -->|No| F[Label IGNORED / UNKNOWN]
    E -->|Yes| G[Speaker Lock Acquired]
    G --> H[Compute Face Center X]
    H --> I[Exponential Smoothing]
    I --> J{Horizontal Error vs Deadband}
    J -->|Left of band| K[MOVED_LEFT]
    J -->|Right of band| L[MOVED_RIGHT]
    J -->|In band, small error| M[STOPPED]
    J -->|In band| N[CENTERED]
    E -->|Speaker lost briefly| O[OUT_OF_FRAME]
    E -->|Speaker not found| P[SCAN]
    K --> Q[Publish MQTT JSON]
    L --> Q
    M --> Q
    N --> Q
    O --> Q
    P --> Q
    Q --> R[ESP8266 Servo Control]
    Q --> S[Web Dashboard + Evidence Log]
```

## Project Structure

```
FaceLockingServo/
├── src/
│   ├── config.py          # Shared configuration
│   ├── enroll.py          # Speaker enrollment (10-30 samples)
│   ├── face_locking.py    # Single-identity speaker lock
│   ├── tracking.py        # Recognize → track → command logic
│   ├── vision_node.py     # Main PC vision + MQTT publisher
│   ├── evidence_log.py    # CSV/JSON evidence logging
│   ├── haar_5pt.py        # Face detection + landmarks
│   └── recognize.py       # ArcFace recognition
├── backend/
│   └── server.js          # MQTT → WebSocket relay + dashboard host
├── dashboard/
│   └── index.html         # Real-time monitoring UI
├── esp8266/
│   └── vision_servo/
│       └── vision_servo.ino
├── data/
│   ├── db/                # Speaker embedding database
│   └── enroll/            # Enrollment face crops
├── logs/                  # Evidence logs (CSV + JSON)
└── models/
    └── embedder_arcface.onnx
```

## Hardware Wiring (ESP8266 + Servo)

```
ESP8266 NodeMCU          SG90 Servo
─────────────           ──────────
D5 (GPIO14) ────────── Signal (orange/yellow)
5V (VIN)*   ────────── VIN (red)    *use external 5V for servo if needed
GND         ────────── GND (brown)
```

**Power architecture:**
- ESP8266 powered via Micro-USB (5V regulated onboard)
- Servo VIN powered from 5V supply (USB hub or external adapter)
- Common GND between ESP8266, servo supply, and camera mount

**Safety notes:**
- Use common ground between ESP8266 and servo supply
- Limit servo sweep to 15°–165° (configured in firmware)
- Do not power servo from ESP8266 3.3V pin — use VIN/5V with adequate current
- Secure servo in dedicated mount slot to prevent movement during operation

## Assessment Compliance

| Requirement | Implementation | Status |
|-------------|----------------|--------|
| Speaker enrollment (10–30 samples) | `src/enroll.py` — min 10, max 30, ArcFace template | OK |
| Single-identity recognition | `load_speaker_db()` — only enrolled speaker template loaded | OK |
| Ignore other faces | Non-matching faces labeled UNKNOWN, not tracked | OK |
| Tracking + motor commands | `src/tracking.py` — smoothing + deadband | OK |
| MQTT publish/subscribe | `vision_node.py` + `esp8266/vision_servo.ino` | OK |
| ESP8266 servo on D5/GPIO14 | Firmware uses `servoPin = D5` | OK |
| Re-acquisition on occlusion | `OUT_OF_FRAME` → `RECOVERING` → `SCAN` | OK |
| Evidence logging | `logs/evidence_*.csv` + `.json` | OK |
| Flowchart / block diagram | Mermaid diagram below | OK |
| Power & safety | External 5V servo supply, sweep limits 15°–165° | OK |

**Validate everything (no camera/hardware needed):**
```bash
python -m src.validate_system
```

## Quick Start

### 1. Install Dependencies

```bash
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
cd backend && npm install && cd ..
```

### 1b. Configure secrets (required before first run)

**Never commit Wi-Fi passwords, broker IPs, face DBs, or session logs.**

| Component | Template | Copy to (gitignored) |
|-----------|----------|----------------------|
| Python vision node | `src/local_config.example.py` | `src/local_config.py` |
| ESP8266 firmware | `esp8266/vision_servo/secrets.example.h` | `esp8266/vision_servo/secrets.h` |
| Backend (optional) | `.env.example` | `.env` |

Set your MQTT broker IP in `src/local_config.py` and `secrets.h` so they match.

Also gitignored: `data/` (face enrollments), `logs/` (session evidence).

### 2. Enroll the Main Speaker

```bash
python -m src.enroll --name Gloria --camera 0
```

Controls: **SPACE** capture | **a** auto-capture | **s** save | **q** quit

### 3. Start the System (3 terminals)

**Terminal 1 — MQTT Broker:**
```bash
mosquitto -c mosquitto.conf
```

**Terminal 2 — Backend + Dashboard:**
```bash
cd backend
npm start
```
Open: http://localhost:8080

**Terminal 3 — Vision Node:**
```bash
python -m src.vision_node --broker localhost --name Gloria --camera 0
```

### 4. Flash ESP8266

1. Copy `esp8266/vision_servo/secrets.example.h` → `secrets.h` and fill in Wi-Fi + MQTT broker
2. Open `esp8266/vision_servo/vision_servo.ino` in Arduino IDE
3. Upload to ESP8266

## MQTT Topics

| Topic | Payload |
|-------|---------|
| `vision/team213/movement` | `{status, confidence, target, locked, lock_state, error_x, timestamp}` |
| `vision/team213/heartbeat` | `{node, status, timestamp}` |

### Motor Commands

| Command | Meaning |
|---------|---------|
| `SCAN` | Searching for enrolled speaker |
| `MOVED_LEFT` | Speaker left of center — rotate camera left |
| `MOVED_RIGHT` | Speaker right of center — rotate camera right |
| `CENTERED` | Speaker within deadband |
| `STOPPED` | Speaker centered, minimal error — hold position |
| `OUT_OF_FRAME` | Speaker temporarily occluded, re-acquiring |

## Evidence Logging

Session logs are written to `logs/`:
- `evidence_<speaker>_<timestamp>.csv` — row-per-command log
- `evidence_<speaker>_<timestamp>.json` — full session export
- `<speaker>_history_<timestamp>.txt` — lock events (blinks, movements)

## Standalone Tests (No ESP8266)

```bash
# Offline recognition evaluation (no camera)
python -m src.evaluate

# Speaker lock UI only (no MQTT)
python -m src.face_locking --name Gloria --camera 0
```

## Validation Scenarios

| Scenario | Expected Behavior |
|----------|-------------------|
| Other faces in frame | Labeled IGNORED, tracking stays on enrolled speaker |
| Speaker moves left/right | `MOVED_LEFT` / `MOVED_RIGHT` published |
| Speaker centered | `CENTERED` or `STOPPED` |
| Speaker occluded briefly | `OUT_OF_FRAME`, then re-acquire same speaker |
| Speaker leaves frame | `SCAN`, servo sweeps until re-found |
