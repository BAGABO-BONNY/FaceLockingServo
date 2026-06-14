"""
System validation script for BENAX integrated assessment.
Checks dependencies, files, pipeline logic, and MQTT payload format.
Run: python -m src.validate_system
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def check(name: str, ok: bool, detail: str = "") -> bool:
    status = "PASS" if ok else "FAIL"
    msg = f"  [{status}] {name}"
    if detail:
        msg += f" — {detail}"
    print(msg)
    return ok


def main() -> int:
    print("=" * 60)
    print("BENAX System Validation")
    print("=" * 60)
    passed = 0
    total = 0

    def run(name: str, ok: bool, detail: str = "") -> None:
        nonlocal passed, total
        total += 1
        if check(name, ok, detail):
            passed += 1

    # 1. Python version
    run("Python 3.10+", sys.version_info >= (3, 10), sys.version.split()[0])

    # 2. Dependencies
    deps = ["cv2", "numpy", "mediapipe", "onnxruntime", "paho.mqtt.client"]
    for dep in deps:
        try:
            __import__(dep.split(".")[0] if dep != "paho.mqtt.client" else "paho")
            run(f"Import {dep}", True)
        except ImportError as e:
            run(f"Import {dep}", False, str(e))

    # 3. Required files
    run("ONNX model", (ROOT / "models/embedder_arcface.onnx").exists())
    run("Face database", (ROOT / "data/db/face_db.npz").exists())
    run("Mosquitto config", (ROOT / "mosquitto.conf").exists())
    run("ESP8266 firmware", (ROOT / "esp8266/vision_servo/vision_servo.ino").exists())
    run("Dashboard", (ROOT / "dashboard/index.html").exists())
    run("Backend server", (ROOT / "backend/server.js").exists())

    # 4. Pipeline modules
    try:
        from src.config import SAMPLES_MIN, SAMPLES_MAX, TOPIC_MOVEMENT
        from src.tracking import TrackingCommandGenerator, MotorStatus
        from src.face_locking import LockState, FaceLockSystem
        from src.evidence_log import EvidenceLogger
        from src.recognize import load_speaker_db
        run("Pipeline modules", True)
        run("Enrollment range 10-30", SAMPLES_MIN == 10 and SAMPLES_MAX == 30)
        run("MQTT topic", TOPIC_MOVEMENT == "vision/Bonny/ne/movement")
    except Exception as e:
        run("Pipeline modules", False, str(e))

    # 5. Tracking logic
    try:
        from src.tracking import TrackingCommandGenerator, MotorStatus
        from src.face_locking import LockState

        class FakeFace:
            def __init__(self, cx):
                self.x1, self.x2 = cx - 50, cx + 50

        gen = TrackingCommandGenerator()
        W = 640

        r = gen.compute(LockState.SEARCHING, None, W, 0.0, 0)
        run("SCAN when searching", r.status == MotorStatus.SCAN)

        r = gen.compute(LockState.RECOVERING, None, W, 0.0, 20)
        run("SCAN when re-acquiring", r.status == MotorStatus.SCAN)

        gen_mem = TrackingCommandGenerator()
        gen_mem._smoothed_cx = 0.72
        r = gen_mem.compute(LockState.RECOVERING, None, W, 0.52, 99)
        run("Auto-SCAN after grace period", r.status == MotorStatus.SCAN)

        gen_r = TrackingCommandGenerator()
        r = gen_r.compute(LockState.LOCKED, FakeFace(500), W, 0.85, 0)
        run("MOVED_RIGHT tracking", r.status == MotorStatus.MOVED_RIGHT)

        gen_l = TrackingCommandGenerator()
        r = gen_l.compute(LockState.LOCKED, FakeFace(160), W, 0.85, 0)
        run("MOVED_LEFT tracking", r.status == MotorStatus.MOVED_LEFT)

        gen_c = TrackingCommandGenerator()
        r = gen_c.compute(LockState.LOCKED, FakeFace(320), W, 0.90, 0)
        run("CENTERED/STOPPED tracking", r.status in (MotorStatus.CENTERED, MotorStatus.STOPPED))

        gen_occ = TrackingCommandGenerator()
        gen_occ._smoothed_cx = 0.72
        r = gen_occ.compute(LockState.LOCKED, None, W, 0.70, 5)
        run("Hold last position on brief loss", r.status == MotorStatus.OUT_OF_FRAME)
    except Exception as e:
        run("Tracking logic", False, str(e))

    # 6. Single-speaker DB
    try:
        from src.config import DB_PATH
        from src.recognize import load_db_npz, load_speaker_db
        db = load_db_npz(DB_PATH)
        if db:
            name = next(iter(db))
            single = load_speaker_db(DB_PATH, name)
            run("Single-speaker DB load", len(single) == 1 and name in single)
        else:
            run("Single-speaker DB load", False, "no enrolled speakers")
    except Exception as e:
        run("Single-speaker DB load", False, str(e))

    # 7. MQTT payload format
    try:
        from src.tracking import TrackingCommandGenerator, MotorStatus
        from src.face_locking import LockState

        class FF:
            def __init__(self):
                self.x1, self.x2 = 280, 360

        gen = TrackingCommandGenerator()
        tr = gen.compute(LockState.LOCKED, FF(), 640, 0.82, 0)
        payload = {
            "status": tr.status.value,
            "confidence": round(tr.confidence, 4),
            "target": "Gloria",
            "locked": tr.locked,
            "lock_state": tr.lock_state.value,
            "error_x": round(tr.error_x, 4),
            "timestamp": 0.0,
        }
        required = {"status", "confidence", "target", "locked", "timestamp"}
        run("MQTT payload fields", required.issubset(payload.keys()))
        run("Motor commands defined", all(
            hasattr(MotorStatus, c) for c in
            ["SCAN", "MOVED_LEFT", "MOVED_RIGHT", "CENTERED", "STOPPED", "OUT_OF_FRAME"]
        ))
        json.dumps(payload)
        run("MQTT JSON serializable", True)
    except Exception as e:
        run("MQTT payload format", False, str(e))

    # 8. Evidence logging
    try:
        from src.evidence_log import EvidenceLogger
        import tempfile, shutil
        test_dir = ROOT / "logs" / "_validate_test"
        test_dir.mkdir(parents=True, exist_ok=True)
        logger = EvidenceLogger("test_speaker", session_name="validate")
        logger.log("CENTERED", 0.85, "LOCKED", 0.01)
        logger.finalize()
        run("Evidence CSV created", logger.csv_path.exists())
        run("Evidence JSON created", logger.json_path.exists())
        logger.csv_path.unlink(missing_ok=True)
        logger.json_path.unlink(missing_ok=True)
    except Exception as e:
        run("Evidence logging", False, str(e))

    # 9. ESP8266 firmware (LEFT/RIGHT/CENTER/SEARCH protocol)
    try:
        ino = (ROOT / "esp8266/vision_servo/vision_servo.ino").read_text(encoding="utf-8")
        run("ESP8266 handles SEARCH/SCAN", "CMD_SEARCH" in ino and "SCAN" in ino)
        run("ESP8266 stops on CENTER/LOCK", "CMD_CENTER" in ino and "LOCK" in ino)
        run("ESP8266 parses commands", "parseCommand" in ino)
        run("ESP8266 smooth tracking step", "TRACK_STEP" in ino)
        run("ESP8266 LEFT/RIGHT tracking", "CMD_LEFT" in ino and "CMD_RIGHT" in ino)
        run("ESP8266 servo pin GPIO14", "SERVO_PIN = 14" in ino)
        run("ESP8266 servo topic", "vision/Bonny/ne/servo" in ino)
    except Exception as e:
        run("ESP8266 firmware check", False, str(e))

    print("=" * 60)
    print(f"Result: {passed}/{total} checks passed")
    print("=" * 60)
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
