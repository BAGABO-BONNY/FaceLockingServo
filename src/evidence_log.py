"""
Evidence logging for system validation (speaker ID, confidence, motor commands).
Writes CSV + JSON session logs under logs/.
"""

from __future__ import annotations

import csv
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from .config import LOGS_DIR


@dataclass
class EvidenceEntry:
    timestamp: str
    speaker_id: str
    confidence: float
    motor_command: str
    lock_state: str
    error_x: float
    notes: str = ""


class EvidenceLogger:
    def __init__(self, speaker_id: str, session_name: Optional[str] = None):
        LOGS_DIR.mkdir(parents=True, exist_ok=True)
        ts = session_name or time.strftime("%Y%m%d_%H%M%S")
        safe = "".join(c for c in speaker_id if c.isalnum() or c in ("_", "-"))
        self.speaker_id = speaker_id
        self.csv_path = LOGS_DIR / f"evidence_{safe}_{ts}.csv"
        self.json_path = LOGS_DIR / f"evidence_{safe}_{ts}.json"
        self._entries: list[EvidenceEntry] = []
        self._last_command: Optional[str] = None
        self._last_log_time = 0.0

        with open(self.csv_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                "timestamp", "speaker_id", "confidence", "motor_command",
                "lock_state", "error_x", "notes",
            ])
        print(f"[Evidence] Logging to {self.csv_path}")

    def log(
        self,
        motor_command: str,
        confidence: float,
        lock_state: str,
        error_x: float = 0.0,
        notes: str = "",
        min_interval_s: float = 0.1,
        dedupe_commands: bool = True,
    ) -> None:
        now = time.time()
        if dedupe_commands and motor_command == self._last_command:
            if (now - self._last_log_time) < min_interval_s:
                return

        entry = EvidenceEntry(
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
            speaker_id=self.speaker_id,
            confidence=round(confidence, 4),
            motor_command=motor_command,
            lock_state=lock_state,
            error_x=round(error_x, 4),
            notes=notes,
        )
        self._entries.append(entry)
        self._last_command = motor_command
        self._last_log_time = now

        with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow([
                entry.timestamp, entry.speaker_id, entry.confidence,
                entry.motor_command, entry.lock_state, entry.error_x, entry.notes,
            ])

    def log_event(self, event: str, details: str = "") -> None:
        self.log(
            motor_command=event,
            confidence=0.0,
            lock_state="EVENT",
            notes=details,
            dedupe_commands=False,
        )

    def finalize(self) -> None:
        payload = {
            "speaker_id": self.speaker_id,
            "session_end": time.strftime("%Y-%m-%d %H:%M:%S"),
            "total_entries": len(self._entries),
            "entries": [asdict(e) for e in self._entries],
        }
        self.json_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"[Evidence] Session saved to {self.json_path}")
