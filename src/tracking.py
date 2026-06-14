"""
Recognize -> Track -> Command pipeline for single-speaker camera control.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .config import MAX_LOST_FRAMES, SMOOTH_ALPHA, STOP_THRESHOLD
from .face_locking import LockState


class MotorStatus(str, Enum):
    SCAN = "SCAN"
    MOVED_LEFT = "MOVED_LEFT"
    MOVED_RIGHT = "MOVED_RIGHT"
    CENTERED = "CENTERED"
    STOPPED = "STOPPED"
    OUT_OF_FRAME = "OUT_OF_FRAME"


@dataclass
class TrackingResult:
    status: MotorStatus
    confidence: float
    error_x: float
    smoothed_cx: float
    locked: bool
    lock_state: LockState
    lost_frames: int


class TrackingCommandGenerator:
    """Converts speaker lock state + face position into motor commands."""

    def __init__(
        self,
        smooth_alpha: float = SMOOTH_ALPHA,
        stop_threshold: float = STOP_THRESHOLD,
        max_lost_frames: int = MAX_LOST_FRAMES,
    ):
        self.smooth_alpha = smooth_alpha
        self.stop_threshold = stop_threshold
        self.max_lost_frames = max_lost_frames
        self._smoothed_cx: Optional[float] = None

    def reset(self) -> None:
        self._smoothed_cx = None

    def _status_from_error(self, error_x: float) -> MotorStatus:
        if error_x < -self.stop_threshold:
            return MotorStatus.MOVED_LEFT
        if error_x > self.stop_threshold:
            return MotorStatus.MOVED_RIGHT
        return MotorStatus.CENTERED

    def compute(
        self,
        lock_state: LockState,
        target_face,
        frame_width: int,
        confidence: float,
        lost_frames: int,
    ) -> TrackingResult:
        locked = lock_state == LockState.LOCKED

        if target_face is None:
            # LOCKED but face briefly lost: hold last angle for a short grace period
            # (avoids jitter on a flicker). smoothed_cx is kept so the servo holds.
            if locked and lost_frames <= self.max_lost_frames:
                return TrackingResult(
                    status=MotorStatus.OUT_OF_FRAME,
                    confidence=confidence,
                    error_x=0.0,
                    smoothed_cx=self._smoothed_cx if self._smoothed_cx is not None else 0.5,
                    locked=True,
                    lock_state=lock_state,
                    lost_frames=lost_frames,
                )

            # Searching, or recovering after the grace period: actively SCAN sweep
            self._smoothed_cx = None
            return TrackingResult(
                status=MotorStatus.SCAN,
                confidence=confidence,
                error_x=0.0,
                smoothed_cx=0.5,
                locked=False,
                lock_state=lock_state,
                lost_frames=lost_frames,
            )

        cx = (target_face.x1 + target_face.x2) / 2.0
        cx_norm = cx / max(frame_width, 1)

        if self._smoothed_cx is None:
            self._smoothed_cx = cx_norm
        else:
            self._smoothed_cx = (
                self.smooth_alpha * cx_norm + (1.0 - self.smooth_alpha) * self._smoothed_cx
            )

        error_x = self._smoothed_cx - 0.5
        status = self._status_from_error(error_x)

        return TrackingResult(
            status=status,
            confidence=confidence,
            error_x=error_x,
            smoothed_cx=self._smoothed_cx,
            locked=lock_state == LockState.LOCKED,
            lock_state=lock_state,
            lost_frames=0,
        )
