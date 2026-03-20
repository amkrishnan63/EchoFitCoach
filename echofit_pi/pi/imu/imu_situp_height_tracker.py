# pi/imu/imu_situp_height_tracker.py
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Optional

from pi.imu.pitch_source import (
    read_pitch_deg_raw,
    init_pitch_source,
    stop_pitch_source,
)


@dataclass
class _State:
    peak_pitch_rel: float = 0.0


class IMUSitupHeightTracker:
    """
    Sit-up IMU height checker.

    Requirement:
      - Calibrate baseline pitch when user is laying flat at START_SET
      - During the rep, track peak pitch relative to baseline
      - On rep completion (finalize_rep), decide rise_ok if peak exceeds threshold

    Notes:
      - We keep pitch sign consistent with IMUDangerTracker: internally we flip raw once.
        That means pitch_rel is computed on the flipped pitch signal:
          pitch = -raw
          pitch_rel = pitch - baseline_pitch
      - If your sensor orientation makes "rising" negative, you can flip rise_thresh sign
        or invert peak tracking (but we default to peak positive).
    """

    def __init__(
        self,
        rise_thresh_deg: float = 110.0,
        baseline_samples: int = 25,
        baseline_sample_delay_s: float = 0.01,
        min_update_dt: float = 0.0,
    ):
        self.rise_thresh_deg = float(rise_thresh_deg)
        self.baseline_samples = int(baseline_samples)
        self.baseline_sample_delay_s = float(baseline_sample_delay_s)
        self._min_update_dt = float(min_update_dt)

        self._active = False
        self._baseline_pitch: Optional[float] = None
        self._state = _State()
        self._last_update = 0.0

        # latest for debugging/telemetry
        self._latest_pitch_rel = 0.0
        self._latest_t = 0.0

    def start_set(self) -> None:
        init_pitch_source()
        self._active = True
        self._baseline_pitch = None
        self._state = _State()
        self._last_update = 0.0
        self._latest_pitch_rel = 0.0
        self._latest_t = 0.0

    def stop_set(self) -> None:
        self._active = False
        self._baseline_pitch = None
        self._state = _State()
        stop_pitch_source()

    def calibrate_baseline_flat(self) -> None:
        if not self._active:
            return

        samples = []
        for _ in range(self.baseline_samples):
            raw = float(read_pitch_deg_raw())
            pitch = -raw  # flip once (same convention as IMUDangerTracker)
            samples.append(pitch)
            if self.baseline_sample_delay_s > 0:
                time.sleep(self.baseline_sample_delay_s)
        self._baseline_pitch = sum(samples) / len(samples)

    def update(self) -> None:
        if not self._active:
            return
        if self._baseline_pitch is None:
            return

        now = time.time()
        if self._min_update_dt > 0 and (now - self._last_update) < self._min_update_dt:
            return
        self._last_update = now

        raw = float(read_pitch_deg_raw())
        pitch = -raw
        pitch_rel = pitch - float(self._baseline_pitch)

        # track peak positive pitch_rel
        if pitch_rel > self._state.peak_pitch_rel:
            self._state.peak_pitch_rel = float(pitch_rel)

        self._latest_pitch_rel = float(pitch_rel)
        self._latest_t = float(now)

    def get_latest(self) -> dict:
        return {
            "pitch_rel": float(self._latest_pitch_rel),
            "peak_pitch_rel": float(self._state.peak_pitch_rel),
            "t": float(self._latest_t),
        }

    def finalize_rep(self) -> dict:
        """
        Called when CV reports a rep completed.
        Returns per-rep rise_ok and peak value, then resets peak for next rep.
        """
        peak = float(self._state.peak_pitch_rel)
        rise_ok = peak >= float(self.rise_thresh_deg)

        out = {
            "rise_ok": bool(rise_ok),
            "peak_pitch_rel": float(peak),
        }

        # reset for next rep
        self._state.peak_pitch_rel = 0.0
        return out

