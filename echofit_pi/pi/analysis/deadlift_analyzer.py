# desktop_deadlift_analyzer.py
# Deadlift rep logic for DESKTOP (CV analyzer)
#
# Rep definition:
#   - Wait until we see SETUP once (bottom) before tracking reps
#   - Rep starts when leaving SETUP (bottom)
#   - Must reach TOP (lockout) for a "correct" rep
#   - Rep counts when you return back to SETUP
#   - If you go ASCENDING -> SETUP without ever reaching lockout, count an incorrect rep
#
# Key fix for "after one lockout, every rep reaches lockout":
#   - Clear smoothing buffers when entering SETUP / finishing a rep
#   - Reset per-rep lockout flags when leaving SETUP (new rep starts)
#   - Never allow lockout detection while in SETUP

import math
import numpy as np
from typing import Optional

from dataclasses import dataclass, field
from enum import Enum, auto


class DeadliftPhase(Enum):
    WAIT_SETUP = auto()   # waiting to see setup position first
    SETUP = auto()        # bottom/setup position
    ASCENDING = auto()
    TOP = auto()          # lockout
    DESCENDING = auto()


@dataclass
class RepFeedback:
    lockout_ok: bool


@dataclass
class DeadliftConfig:
    # Setup detection (bottom)
    setup_knee_max: float = 90.0      # knee angle <= this => in setup
    setup_exit_knee: float = 105.0     # must rise above this to leave setup (hysteresis)

    # Optional extra robustness: require setup for N consecutive frames
    setup_hold_frames: int = 2      # set to 2–4 if noisy

    # Lockout detection (top)
    knee_lockout_min: float = 155.0   # knee angle >= this => lockout-ish
    hip_lockout_min: float = 150.0    # hip angle >= this => lockout-ish
    lockout_hold_frames: int = 2      # require lockout for N frames

    # Smoothing
    smoothing_window: int = 5


@dataclass
class DeadliftState:
    phase: DeadliftPhase = DeadliftPhase.WAIT_SETUP

    total_rep_count: int = 0
    correct_rep_count: int = 0

    # Per-rep flags
    saw_lockout: bool = False
    lockout_hold: int = 0

    # Setup hold (debounce)
    setup_hold: int = 0

    rep_history: list = field(default_factory=list)


def _angle_deg(a, b) -> float:
    na = np.linalg.norm(a)
    nb = np.linalg.norm(b)
    if na < 1e-6 or nb < 1e-6:
        return math.nan
    dot = np.clip(np.dot(a, b) / (na * nb), -1.0, 1.0)
    return float(np.degrees(np.arccos(dot)))


class DeadliftAnalyzer:
    """
    Desktop CV deadlift analyzer:
      WAIT_SETUP -> SETUP -> ASCENDING -> TOP -> DESCENDING -> SETUP
    """

    def __init__(self, config: Optional[DeadliftConfig] = None):
        self.config = config or DeadliftConfig()
        self.state = DeadliftState()

        self._knee_buf: list[float] = []
        self._hip_buf: list[float] = []

    # -------- filter management --------
    def _reset_filters(self):
        self._knee_buf.clear()
        self._hip_buf.clear()

    # -------- core update --------
    def update_custom(self, kp: dict, image_width=None, image_height=None, timestamp_s=None):
        """
        Expects kp dict keys:
          shoulder, hip, knee, ankle  (each (x,y))
        """
        shoulder = np.array(kp["shoulder"], dtype=float)
        hip = np.array(kp["hip"], dtype=float)
        knee = np.array(kp["knee"], dtype=float)
        ankle = np.array(kp["ankle"], dtype=float)

        knee_angle = _angle_deg(hip - knee, ankle - knee)
        hip_angle = _angle_deg(shoulder - hip, knee - hip)

        self._knee_buf.append(knee_angle)
        self._hip_buf.append(hip_angle)

        w = self.config.smoothing_window
        knee_s = float(np.mean(self._knee_buf[-w:]))
        hip_s = float(np.mean(self._hip_buf[-w:]))

        if math.isnan(knee_s) or math.isnan(hip_s):
            return

        self._update_phase(knee_s, hip_s)

    # -------- helpers --------
    def _is_setup_raw(self, knee: float) -> bool:
        return knee <= self.config.setup_knee_max

    def _setup_now(self, knee: float) -> bool:
        """Debounced setup detection."""
        s = self.state
        c = self.config
        if self._is_setup_raw(knee):
            s.setup_hold = min(s.setup_hold + 1, 1000)
        else:
            s.setup_hold = 0
        return s.setup_hold >= c.setup_hold_frames

    def _is_lockout(self, knee: float, hip: float) -> bool:
        c = self.config
        return (knee >= c.knee_lockout_min) and (hip >= c.hip_lockout_min)

    # -------- state machine --------
    def _update_phase(self, knee: float, hip: float):
        s = self.state
        c = self.config

        setup_now = self._setup_now(knee)

        # CRITICAL: do not allow lockout detection while in setup (or you'll get false lockout carryover)
        lockout_now = (not setup_now) and self._is_lockout(knee, hip)

        # ---------------- WAIT_SETUP ----------------
        if s.phase == DeadliftPhase.WAIT_SETUP:
            # Don’t track a rep until we see setup at least once.
            s.saw_lockout = False
            s.lockout_hold = 0
            if setup_now:
                self._reset_filters()
                s.phase = DeadliftPhase.SETUP
            return

        # ---------------- SETUP ----------------
        if s.phase == DeadliftPhase.SETUP:
            # New rep starts clean once we LEAVE setup.
            s.lockout_hold = 0

            if setup_now:
                # While sitting in setup, keep filters clean so we don't "remember" a prior lockout.
                self._reset_filters()

            # Leave setup -> start ASCENDING
            if knee > c.setup_exit_knee:
                s.saw_lockout = False     # IMPORTANT: reset per-rep lockout flag at rep start
                s.lockout_hold = 0
                s.phase = DeadliftPhase.ASCENDING
            return

        # ---------------- ASCENDING ----------------
        if s.phase == DeadliftPhase.ASCENDING:
            if lockout_now:
                s.lockout_hold += 1
                if s.lockout_hold >= c.lockout_hold_frames:
                    s.saw_lockout = True
                    s.lockout_hold = 0
                    s.phase = DeadliftPhase.TOP
            else:
                s.lockout_hold = 0

            # Aborted rep: returned to setup before reaching lockout -> incorrect rep
            if setup_now and not s.saw_lockout:
                self._finish_rep(lockout_ok=False)
                s.total_rep_count += 1
                s.saw_lockout = False
                s.lockout_hold = 0
                self._reset_filters()
                s.phase = DeadliftPhase.SETUP
            return

        # ---------------- TOP ----------------
        if s.phase == DeadliftPhase.TOP:
            # When lockout ends, we go descending.
            if not lockout_now:
                s.phase = DeadliftPhase.DESCENDING
            return

        # ---------------- DESCENDING ----------------
        if s.phase == DeadliftPhase.DESCENDING:
            # Rep completes when we return to setup.
            if setup_now:
                lockout_ok = bool(s.saw_lockout)
                self._finish_rep(lockout_ok=lockout_ok)

                s.total_rep_count += 1
                if lockout_ok:
                    s.correct_rep_count += 1

                # reset for next rep
                s.saw_lockout = False
                s.lockout_hold = 0
                self._reset_filters()
                s.phase = DeadliftPhase.SETUP
            return

    # -------- reporting --------
    def _finish_rep(self, lockout_ok: bool):
        self.state.rep_history.append(RepFeedback(lockout_ok=lockout_ok))

    def get_status(self):
        latest = self.state.rep_history[-1] if self.state.rep_history else None
        return {
            "phase": self.state.phase.name,
            "correct_rep_count": self.state.correct_rep_count,
            "total_rep_count": self.state.total_rep_count,
            "last_rep_feedback": vars(latest) if latest else None,
        }
