"""
vision_node.py
BENAX AI-Powered Single-Speaker Camera Control — PC Vision Node.

Pipeline: Camera -> Detect -> Recognize (speaker lock) -> Track -> MQTT commands
"""

import time
import argparse
import cv2
import json
import paho.mqtt.client as mqtt
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).parent.parent))

from src.config import (
    DB_PATH, DEFAULT_BROKER, DEFAULT_CAMERA_INDEX, DIST_THRESH,
    MQTT_CLIENT_ID_VISION, MQTT_PORT, PUBLISH_HZ,
    RESUME_THRESHOLD, REVERSE_PAN,
    SCAN_GRACE_FRAMES, SPEAKER_LATCH_SEC, STOP_THRESHOLD,
    TOPIC_HEARTBEAT, TOPIC_MOVEMENT, TOPIC_SERVO_CMD,
)
from src.haar_5pt import Haar5ptDetector
from src.recognize import ArcFaceEmbedderONNX, FaceDBMatcher, load_speaker_db
from src.face_locking import FaceLockSystem
from src.tracking import TrackingCommandGenerator, MotorStatus
from src.evidence_log import EvidenceLogger


class VisionNode:
    def __init__(self, broker: str, port: int, target_name: str, camera_index: int):
        self.client = mqtt.Client(client_id=MQTT_CLIENT_ID_VISION)
        self.client.on_connect = self.on_connect
        self.client.connect(broker, port, 60)
        self.client.loop_start()

        print("Initializing speaker recognition pipeline...")
        self.det = Haar5ptDetector(min_size=(50, 50))  # smaller = detect farther away
        self.embedder = ArcFaceEmbedderONNX(input_size=(112, 112))

        if not DB_PATH.exists():
            print(f"ERROR: Face DB not found at {DB_PATH}. Run: python -m src.enroll --name {target_name}")
            sys.exit(1)

        db = load_speaker_db(DB_PATH, target_name)
        if not db:
            from src.recognize import load_db_npz
            all_names = list(load_db_npz(DB_PATH).keys())
            print(f"ERROR: '{target_name}' not enrolled. Available: {all_names}")
            sys.exit(1)

        self.matcher = FaceDBMatcher(db, dist_thresh=DIST_THRESH)
        self.system = FaceLockSystem(target_name, self.matcher, self.det)
        self.tracker = TrackingCommandGenerator()
        self.evidence = EvidenceLogger(target_name)
        self.camera_index = camera_index

        self.running = True
        self.last_heartbeat = 0.0
        self.last_publish_time = 0.0
        self.publish_interval = 1.0 / PUBLISH_HZ

        # Servo command state (stop-when-centered + search-when-lost)
        self._last_locked_cx = 0.5
        self._scan_active = False
        self._last_seen_time = 0.0
        self._frames_without_speaker = SCAN_GRACE_FRAMES
        self._holding = False        # centered-hold hysteresis state
        self._last_had_face = False  # to force-publish on found/lost transitions

    def on_connect(self, client, userdata, flags, rc):
        print(f"MQTT connected (rc={rc})")
        self.publish_heartbeat()

    def publish_movement(self, tracking, target_face=None, face_center_x=None, frame_center_x=None):
        status = tracking.status.value
        esp_status = status.replace("MOVED_", "MOVE_") if status.startswith("MOVED_") else status

        target_angle = int(round(tracking.smoothed_cx * 180))
        target_angle = max(0, min(180, target_angle))
        now = time.time()

        # Commands match the ESP8266 firmware: LEFT / RIGHT / CENTER / SEARCH / IDLE
        if target_face is not None:
            # ── SPEAKER VISIBLE: searching is forbidden. Track or stop only. ──
            self._last_seen_time = now
            self._frames_without_speaker = 0
            self._last_locked_cx = tracking.smoothed_cx
            self._scan_active = False

            # Hysteresis: stop once within STOP_THRESHOLD, and stay stopped
            # until the face drifts past RESUME_THRESHOLD. Prevents the servo
            # from twitching/hunting around center after the lock.
            err = abs(tracking.error_x)
            if self._holding:
                if err > RESUME_THRESHOLD:
                    self._holding = False
            elif err <= STOP_THRESHOLD:
                self._holding = True

            if self._holding:
                servo_cmd = "CENTER"   # locked on center -> hold position
            else:
                move_left = tracking.error_x < 0
                if REVERSE_PAN:
                    move_left = not move_left
                servo_cmd = "LEFT" if move_left else "RIGHT"
        else:
            self._holding = False
            self._frames_without_speaker += 1
            recently_seen = (now - self._last_seen_time) < SPEAKER_LATCH_SEC

            if recently_seen or self._frames_without_speaker < SCAN_GRACE_FRAMES:
                # Recognition flicker or brief look-away: hold still, do NOT search
                servo_cmd = "IDLE"
                self._scan_active = False
            else:
                # Speaker is truly gone -> sweep until found again
                servo_cmd = "SEARCH"
                self._scan_active = True

        payload = {
            "status": esp_status,
            "confidence": round(tracking.confidence, 4),
            "target": self.system.target_name,
            "locked": tracking.locked,
            "lock_state": tracking.lock_state.value,
            "error_x": round(tracking.error_x, 4),
            "angle": target_angle,
            "servo_cmd": servo_cmd,
            "timestamp": time.time(),
        }
        if face_center_x is not None:
            payload["face_center_x"] = round(face_center_x, 1)
            payload["frame_center_x"] = round(frame_center_x, 1)

        self.client.publish(TOPIC_MOVEMENT, json.dumps(payload))
        self.client.publish(TOPIC_SERVO_CMD, servo_cmd)
        print(
            f"MQTT >> {servo_cmd:>7} | {esp_status:<12} "
            f"| conf={tracking.confidence:.2f} | lock={tracking.lock_state.value}"
        )

        self.evidence.log(
            motor_command=tracking.status.value,
            confidence=tracking.confidence,
            lock_state=tracking.lock_state.value,
            error_x=tracking.error_x,
        )

    def publish_heartbeat(self):
        payload = {
            "node": "pc_vision",
            "status": "ONLINE",
            "speaker": self.system.target_name,
            "timestamp": time.time(),
        }
        self.client.publish(TOPIC_HEARTBEAT, json.dumps(payload))

    def run(self):
        cap = cv2.VideoCapture(self.camera_index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self.camera_index)
        if not cap.isOpened():
            print(f"ERROR: External webcam (index {self.camera_index}) not available.")
            print("  Try: --camera 1  or  --camera 2  (unplug built-in if needed)")
            sys.exit(1)

        # Keep frames fresh: a deep driver buffer makes the node act on frames
        # that are ~0.5s old, so the servo sweeps past the face before the
        # stop command is computed.
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        print(f"Vision Node running | Speaker: {self.system.target_name} | Camera: {self.camera_index}")
        print(f"Publishing to {TOPIC_MOVEMENT} via {DEFAULT_BROKER}")

        try:
            while self.running:
                ret, frame = cap.read()
                if not ret:
                    break

                frame = cv2.flip(frame, 1)
                H, W = frame.shape[:2]

                result = self.system.process_frame(frame, self.embedder)
                tracking = self.tracker.compute(
                    lock_state=result.lock_state,
                    target_face=result.target_face,
                    frame_width=W,
                    confidence=result.confidence,
                    lost_frames=result.lost_frames,
                )

                face_cx = frame_cx = None
                if result.target_face:
                    f = result.target_face
                    face_cx = (f.x1 + f.x2) / 2.0
                    frame_cx = W / 2.0

                current_time = time.time()
                has_face = result.target_face is not None
                # Publish instantly when the speaker is found or lost so the
                # ESP8266 stops sweeping the moment the lock is acquired,
                # instead of waiting out the publish interval mid-sweep.
                state_changed = has_face != self._last_had_face
                if state_changed or current_time - self.last_publish_time >= self.publish_interval:
                    self.publish_movement(
                        tracking,
                        target_face=result.target_face,
                        face_center_x=face_cx,
                        frame_center_x=frame_cx,
                    )
                    self.last_publish_time = current_time
                    self._last_had_face = has_face

                if current_time - self.last_heartbeat > 5:
                    self.publish_heartbeat()
                    self.last_heartbeat = current_time

                overlay = result.vis_frame.copy()
                cv2.putText(
                    overlay,
                    f"CMD: {tracking.status.value}",
                    (10, H - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2
                )
                cv2.imshow("BENAX Vision Node", overlay)
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
        finally:
            cap.release()
            cv2.destroyAllWindows()
            self.evidence.finalize()
            self.client.loop_stop()
            print("Vision Node stopped.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="BENAX single-speaker vision + MQTT control node")
    parser.add_argument("--broker", type=str, default=DEFAULT_BROKER, help="MQTT broker address")
    parser.add_argument("--name", type=str, required=True, help="Enrolled speaker name to track")
    parser.add_argument("--camera", type=int, default=DEFAULT_CAMERA_INDEX, help="Camera index")
    args = parser.parse_args()

    node = VisionNode(args.broker, MQTT_PORT, args.name, args.camera)
    node.run()
