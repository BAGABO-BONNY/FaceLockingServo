"""
Shared configuration for the BENAX Single-Speaker Face Tracking System.
"""

import os
from pathlib import Path

# --- Project identity ---
PROJECT_NAME = "BENAX AI-Powered Camera Control System"
TEAM_ID = "Bonny"
ORGANIZATION = "BENAX Technologies Ltd"

# --- Paths ---
ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / "data"
DB_PATH = DATA_DIR / "db" / "face_db.npz"
DB_JSON_PATH = DATA_DIR / "db" / "face_db.json"
ENROLL_DIR = DATA_DIR / "enroll"
MODEL_PATH = ROOT_DIR / "models" / "embedder_arcface.onnx"
LOGS_DIR = ROOT_DIR / "logs"

# --- Enrollment ---
SAMPLES_MIN = 10
SAMPLES_MAX = 30
SAMPLES_DEFAULT = 15

# --- Recognition ---
DIST_THRESH = 0.60

# --- MQTT (override via env, src/local_config.py, or ESP8266 secrets.h) ---
MQTT_BROKER = os.environ.get("MQTT_BROKER", "localhost")
DEFAULT_BROKER = MQTT_BROKER
MQTT_PORT = 1883
MQTT_TOPIC = "vision/Bonny/ne/movement"
TOPIC_MOVEMENT = MQTT_TOPIC
TOPIC_SERVO_CMD = "vision/Bonny/ne/servo"  # plain text for ESP8266
TOPIC_HEARTBEAT = "vision/Bonny/ne/heartbeat"
MQTT_CLIENT_ID_VISION = "teamalpha-face-vision"
MQTT_CLIENT_ID_SERVO = "teamalpha-face-servo"

# --- Tracking / motor command generation ---
DEADBAND_LEFT = 0.44   # legacy / docs
DEADBAND_RIGHT = 0.56
STOP_THRESHOLD = 0.06  # only move when face is meaningfully off-center
RESUME_THRESHOLD = 0.12  # hysteresis: once holding, only move again past this error
# Evidence logs showed error_x growing in the commanded direction (face pushed
# off-frame), i.e. the net loop sign (mirror flip + REVERSE_SERVO + mounting)
# was positive feedback. This flips the LEFT/RIGHT commands so the servo drives
# the face toward center. Set to False if the servo mounting changes.
REVERSE_PAN = True
SMOOTH_ALPHA = 0.55
MAX_LOST_FRAMES = 40   # ~2s grace at 20Hz before lock is dropped
SPEAKER_LATCH_SEC = 2.0   # treat speaker as present through brief recognition gaps
SCAN_GRACE_FRAMES = 20    # ~1s more of HOLD before SCAN is allowed
PUBLISH_HZ = 20.0

# --- Camera ---
DEFAULT_CAMERA_INDEX = 1

# Local overrides — copy src/local_config.example.py -> src/local_config.py
try:
    from .local_config import *  # noqa: F401,F403
except ImportError:
    pass
