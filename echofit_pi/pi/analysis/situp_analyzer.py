# pi/analysis/situp_analyzer.py
import math
import numpy as np
from dataclasses import dataclass, field
from enum import Enum, auto


class SitupPhase(Enum):
    CALIBRATING = auto()
    DOWN = auto()
    RISING = auto()
    UP = auto()
    DESCENDING = auto()


@dataclass
class RepFeedback:
    legs_still: bool


@dataclass
class SitupConfig:
    # Calibration
    calib_frames: int = 20  # frames used to average baseline knee angle at set start

    # Leg-still metric
    knee_still_thresh_deg: float = 20
    smoothing_window: int = 9
    move_confirm_frames: int = 4  # require N consecutive frames beyond threshold to confirm movement

    # Rep segmentation using torso angle vs horizontal (degrees)
    down_max_deg: float = 20.0     # torso angle <= this => DOWN (lying)
    up_min_deg: float = 60.0       # torso angle >= this => "pose up" region (used to detect leaving UP)


@dataclass
class SitupState:
    phase: SitupPhase = SitupPhase.CALIBRATING
    correct_rep_count: int = 0  # unused; kept for compatibility
    total_rep_count: int = 0
    rep_history: list = field(default_factory=list)

    # calibration
    _calib_n: int = 0
    _knee_sum: float = 0.0
    baseline_knee_angle: float | None = None

    # smoothing buffers
    torso_buf: list = field(default_factory=list)
    knee_buf: list = field(default_factory=list)

    # per-rep latches
    _legs_still_latched: bool = True
    _move_count: int = 0

    # IMU gate (set externally by orchestrator each frame)
    imu_up_now: bool = False
    reached_up_this_rep: bool = False

    # live debug
    latest_knee_angle: float = 0.0
    knee_dev: float = 0.0
    legs_still_now: bool = True


def _angle_deg(v1: np.ndarray, v2: np.ndarray) -> float:
    n1 = float(np.linalg.norm(v1))
    n2 = float(np.linalg.norm(v2))
    if n1 < 1e-6 or n2 < 1e-6:
        return 0.0
    c = float(np.dot(v1, v2) / (n1 * n2))
    c = max(-1.0, min(1.0, c))
    return float(math.degrees(math.acos(c)))


def _knee_angle_deg(hip: np.ndarray, knee: np.ndarray, ankle: np.ndarray) -> float:
    return _angle_deg(hip - knee, ankle - knee)


def _torso_angle_vs_horizontal_deg(shoulder: np.ndarray, hip: np.ndarray) -> float:
    v = shoulder - hip
    dx = float(v[0])
    dy = float(v[1])
    return float(math.degrees(math.atan2(abs(dy), abs(dx) + 1e-6)))


def _smooth_append(buf: list, x: float, win: int) -> float:
    buf.append(float(x))
    if len(buf) > int(win):
        buf.pop(0)
    return float(sum(buf) / len(buf))


class SitupAnalyzer:
    """
    CV sit-up analyzer.

    Responsibilities:
      - Calibrate baseline knee angle at set start (legs still reference)
      - Segment sit-up reps using torso pose for DOWN detection
      - Transition RISING -> UP ONLY when IMU height threshold is reached (imu_up_now)
      - Increment an incorrect rep if we return RISING -> DOWN without reaching UP
      - Latch per-rep "legs_still" (knee angle stays near baseline)
    """

    def __init__(self, cfg: SitupConfig | None = None):
        self.cfg = cfg or SitupConfig()
        self.state = SitupState()

    def set_imu_up_now(self, imu_up_now: bool):
        # Orchestrator calls this each frame before update_custom()
        self.state.imu_up_now = bool(imu_up_now)

    def update_custom(self, kp, image_width, image_height, timestamp_s):
        shoulder = np.array(kp["shoulder"], dtype=float)
        hip = np.array(kp["hip"], dtype=float)
        knee = np.array(kp["knee"], dtype=float)
        ankle = np.array(kp["ankle"], dtype=float)

        knee_angle = _knee_angle_deg(hip, knee, ankle)
        torso_angle = _torso_angle_vs_horizontal_deg(shoulder, hip)

        knee_s = _smooth_append(self.state.knee_buf, knee_angle, self.cfg.smoothing_window)
        torso_s = _smooth_append(self.state.torso_buf, torso_angle, self.cfg.smoothing_window)

        # live store
        self.state.latest_knee_angle = float(knee_s)

        # --- calibration (baseline knee angle) ---
        if self.state.baseline_knee_angle is None:
            self.state._knee_sum += knee_s
            self.state._calib_n += 1
            if self.state._calib_n >= int(self.cfg.calib_frames):
                self.state.baseline_knee_angle = self.state._knee_sum / self.state._calib_n
                self.state.phase = SitupPhase.DOWN  # assume lying flat at set start
                self.state._legs_still_latched = True
                self.state._move_count = 0
                self.state.reached_up_this_rep = False
            else:
                self.state.phase = SitupPhase.CALIBRATING
            return

        # --- leg still latch (per rep) + live still_now ---
        dev = abs(knee_s - float(self.state.baseline_knee_angle))
        self.state.knee_dev = float(dev)
        self.state.legs_still_now = dev <= float(self.cfg.knee_still_thresh_deg)

        if dev > float(self.cfg.knee_still_thresh_deg):
            self.state._move_count += 1
        else:
            self.state._move_count = 0

        if self.state._move_count >= int(self.cfg.move_confirm_frames):
            self.state._legs_still_latched = False

        # --- phase machine using torso for DOWN and IMU for UP ---
        phase = self.state.phase
        is_down = torso_s <= float(self.cfg.down_max_deg)
        is_up_pose = torso_s >= float(self.cfg.up_min_deg)  # only used to detect leaving UP
        imu_up_now = bool(self.state.imu_up_now)

        if phase in (SitupPhase.DOWN, SitupPhase.CALIBRATING):
            if not is_down:
                # rep starts
                self.state.phase = SitupPhase.RISING
                self.state._legs_still_latched = True
                self.state._move_count = 0
                self.state.reached_up_this_rep = False

        elif phase == SitupPhase.RISING:
            # SUCCESS: ONLY IMU decides reaching UP
            if imu_up_now:
                self.state.phase = SitupPhase.UP
                self.state.reached_up_this_rep = True

            # FAILURE: back to DOWN without ever reaching UP
            elif is_down and (not self.state.reached_up_this_rep):
                self.state.total_rep_count += 1
                self.state.rep_history.append(
                    RepFeedback(legs_still=bool(self.state._legs_still_latched))
                )

                # reset for next rep
                self.state.phase = SitupPhase.DOWN
                self.state._legs_still_latched = True
                self.state._move_count = 0
                self.state.reached_up_this_rep = False

        elif phase == SitupPhase.UP:
            # Start descending when torso pose leaves "up" region
            if not is_up_pose:
                self.state.phase = SitupPhase.DESCENDING

        elif phase == SitupPhase.DESCENDING:
            if is_down:
                # Rep complete (successful path)
                self.state.total_rep_count += 1
                self.state.rep_history.append(
                    RepFeedback(legs_still=bool(self.state._legs_still_latched))
                )

                # reset for next rep
                self.state.phase = SitupPhase.DOWN
                self.state._legs_still_latched = True
                self.state._move_count = 0
                self.state.reached_up_this_rep = False

    def get_status(self):
        latest = self.state.rep_history[-1] if self.state.rep_history else None
        return {
            "phase": self.state.phase.name,
            "correct_rep_count": self.state.correct_rep_count,
            "total_rep_count": self.state.total_rep_count,
            "last_rep_feedback": vars(latest) if latest else None,

            # live debug fields (used by orchestrator for printing + situp RED latch)
            "knee_angle": float(self.state.latest_knee_angle),
            "baseline_knee_angle": float(self.state.baseline_knee_angle) if self.state.baseline_knee_angle is not None else None,
            "knee_dev": float(self.state.knee_dev),
            "legs_still_now": bool(self.state.legs_still_now) if self.state.baseline_knee_angle is not None else None,
        }
