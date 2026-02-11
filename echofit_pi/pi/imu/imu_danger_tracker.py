# pi/imu/imu_danger_tracker.py
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from pi.imu.pitch_source import (
    read_pitch_deg_raw,
    read_roll_deg_raw,
    init_pitch_source,
    stop_pitch_source,
)



@dataclass
class _Flags:
    danger_forward: bool = False
    danger_backward: bool = False
    danger_roll_pos: bool = False
    danger_roll_neg: bool = False


class IMUDangerTracker:
    """
    Tracks dangerous forward/backward lean using pitch relative to baseline.

    Baseline:
      - calibrated once at set start (upright)

    Your verified sign:
      - RAW pitch becomes more negative when leaning forward.
    We flip once so internal convention becomes:
      - forward lean => positive pitch_rel
      - backward lean => negative pitch_rel
    """

    def __init__(
        self,
        forward_thresh_deg: float = 65.0,
        backward_thresh_deg: float = 10.0,
        roll_thresh_deg: float = 20.0,
        baseline_samples: int = 25,
        baseline_sample_delay_s: float = 0.01,
    ):
        self.forward_thresh_deg = float(forward_thresh_deg)
        self.backward_thresh_deg = float(backward_thresh_deg)
        self.baseline_samples = int(max(1, baseline_samples))
        self.baseline_sample_delay_s = float(max(0.0, baseline_sample_delay_s))
        self.roll_thresh_deg = float(roll_thresh_deg)
        self._baseline_roll: Optional[float] = None
        
        self._latest_pitch_rel: float = 0.0
        self._latest_roll_rel: float = 0.0
        self._latest_danger_now: bool = False
        self._latest_t: float = 0.0


        self._active = False
        self._baseline_pitch: Optional[float] = None
        self._flags = _Flags()

        self._last_update = 0.0
        self._min_update_dt = 0.0  # set e.g. 0.01 to throttle if you want

    def start_set(self) -> None:
        init_pitch_source()
        self._active = True
        self._baseline_pitch = None
        self._flags = _Flags()
        self._last_update = 0.0
        self._baseline_roll = None
        self._latest_pitch_rel = 0.0
        self._latest_roll_rel = 0.0
        self._latest_danger_now = False
        self._latest_t = 0.0


    def stop_set(self) -> None:
        self._active = False
        self._baseline_pitch = None
        self._flags = _Flags()
        self._baseline_roll = None
        self._latest_danger_now = False

        stop_pitch_source()
        
    def get_latest(self) -> dict:
        """
        Latest instantaneous IMU state (used for LED logic).
        """
        return {
            "pitch_rel": float(self._latest_pitch_rel),
            "roll_rel": float(self._latest_roll_rel),
            "danger_now": bool(self._latest_danger_now),
            "t": float(self._latest_t),
        }


    def calibrate_baseline(self) -> None:
        """
        Capture baseline pitch when user is upright.
        We average samples for stability.
        """
        if not self._active:
            return

        pitch_samples = []
        roll_samples = []
        for _ in range(self.baseline_samples):
            raw = float(read_pitch_deg_raw())
            pitch = -raw
            pitch_samples.append(pitch)

            roll_raw = float(read_roll_deg_raw())
            roll_samples.append(roll_raw)

            if self.baseline_sample_delay_s > 0:
                time.sleep(self.baseline_sample_delay_s)

        self._baseline_pitch = sum(pitch_samples) / len(pitch_samples)
        self._baseline_roll = sum(roll_samples) / len(roll_samples)

    def update(self) -> None:
        """
        Call repeatedly during SET_ACTIVE to latch per-rep danger flags.
        """
        if not self._active:
            return
        if self._baseline_pitch is None or self._baseline_roll is None:
            return




        now = time.time()
        if self._min_update_dt > 0 and (now - self._last_update) < self._min_update_dt:
            return
        self._last_update = now

        raw = float(read_pitch_deg_raw())
        pitch = -raw  # FLIP ONCE: forward becomes positive
        pitch_rel = pitch - self._baseline_pitch


        # latch
        if pitch_rel > self.forward_thresh_deg:
            self._flags.danger_forward = True
        if pitch_rel < -self.backward_thresh_deg:
            self._flags.danger_backward = True
            
        roll_raw = float(read_roll_deg_raw())
        roll_rel = roll_raw - self._baseline_roll

        if roll_rel > self.roll_thresh_deg:
            self._flags.danger_roll_pos = True
        if roll_rel < -self.roll_thresh_deg:
            self._flags.danger_roll_neg = True
        
        danger_now = (
            (pitch_rel > self.forward_thresh_deg)
            or (pitch_rel < -self.backward_thresh_deg)
            or (roll_rel > self.roll_thresh_deg)
            or (roll_rel < -self.roll_thresh_deg)
        )

        self._latest_pitch_rel = pitch_rel
        self._latest_roll_rel = roll_rel
        self._latest_danger_now = danger_now
        self._latest_t = now


    def finalize_rep(self) -> dict:
        """
        Called when CV reports a rep completed.
        Returns flags for that rep then resets.
        """
        out = {
            "danger_forward": bool(self._flags.danger_forward),
            "danger_backward": bool(self._flags.danger_backward),
            "danger_roll_pos": bool(self._flags.danger_roll_pos),
            "danger_roll_neg": bool(self._flags.danger_roll_neg),
        }

        self._flags = _Flags()
        return out

