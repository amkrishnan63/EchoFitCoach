import math
import numpy as np
from dataclasses import dataclass, field
from enum import Enum, auto


class SquatPhase(Enum):
    TOP = auto()
    DESCENDING = auto()
    BOTTOM = auto()
    ASCENDING = auto()


@dataclass
class RepFeedback:
    depth_ok: bool
    torso_ok: bool
    knee_forward_warning: bool


@dataclass
class SquatConfig:
    hip_angle_top: float = 165.0
    hip_angle_depth: float = 100.0
    knee_angle_min_squat: float = 90.0
    torso_angle_max_safe: float = 50.0
    min_depth_drop: float = 30.0
    min_rep_duration_s: float = 0.5
    smoothing_window: int = 5


@dataclass
class SquatState:
    phase: SquatPhase = SquatPhase.TOP
    correct_rep_count: int = 0
    total_rep_count: int = 0
    last_top_time: float = None

    # Theoretical form metrics
    min_hip_angle: float = 999
    min_knee_angle: float = 999
    max_torso_angle: float = 0
    max_knee_forward_offset: float = 0

    rep_history: list = field(default_factory=list)


# ---------------- UTILS ----------------------

def vector_angle(a, b):
    """Angle in degrees between vectors."""
    normA = np.linalg.norm(a)
    normB = np.linalg.norm(b)
    if normA < 1e-6 or normB < 1e-6:
        return math.nan
    dot = np.clip(np.dot(a, b) / (normA * normB), -1.0, 1.0)
    return math.degrees(math.acos(dot))


# ------------- MAIN CLASS ---------------------

class SquatAnalyzer:
    def __init__(self, config: SquatConfig = None):
        self.config = config or SquatConfig()
        self.state = SquatState()

        self.hip_buff = []
        self.knee_buff = []
        self.torso_buff = []

    def update_custom(self, kp, image_width, image_height, timestamp_s):
        """
        kp = dict with:
            shoulder = (x,y)
            hip      = (x,y)
            knee     = (x,y)
            ankle    = (x,y)
        """
        shoulder = np.array(kp["shoulder"])
        hip = np.array(kp["hip"])
        knee = np.array(kp["knee"])
        ankle = np.array(kp["ankle"])

        # Compute raw angles
        hip_angle = vector_angle(shoulder - hip, knee - hip)
        knee_angle = vector_angle(hip - knee, ankle - knee)
        torso_angle = vector_angle(shoulder - hip, np.array([0,1]))

        knee_forward = (knee[0] - ankle[0]) / image_height

        # Smooth
        self.hip_buff.append(hip_angle)
        self.knee_buff.append(knee_angle)
        self.torso_buff.append(torso_angle)

        hip_s = np.mean(self.hip_buff[-self.config.smoothing_window:])
        knee_s = np.mean(self.knee_buff[-self.config.smoothing_window:])
        torso_s = np.mean(self.torso_buff[-self.config.smoothing_window:])

        self._update_phase(hip_s, knee_s, torso_s, knee_forward, timestamp_s)

    def _update_phase(self, hip, knee, torso, knee_forward, t):
        s = self.state
        c = self.config

        if s.last_top_time is None:
            s.last_top_time = t

        # Track metrics
        s.min_hip_angle = min(s.min_hip_angle, hip)
        s.min_knee_angle = min(s.min_knee_angle, knee)
        s.max_torso_angle = max(s.max_torso_angle, torso)
        s.max_knee_forward_offset = max(s.max_knee_forward_offset, abs(knee_forward))

        if s.phase == SquatPhase.TOP:
            if hip < c.hip_angle_top - 5:
                s.phase = SquatPhase.DESCENDING
                # Reset per-rep metrics
                s.min_hip_angle = hip
                s.min_knee_angle = knee
                s.max_torso_angle = torso
                s.max_knee_forward_offset = abs(knee_forward)

        elif s.phase == SquatPhase.DESCENDING:
            if  knee <= c.knee_angle_min_squat: #hip <= c.hip_angle_depth and Functions better without
                s.phase = SquatPhase.BOTTOM
            elif hip > c.hip_angle_top - 3:
                s.total_rep_count +=1
                s.last_top_time = t
                self._finish_rep()
                s.phase = SquatPhase.TOP

        elif s.phase == SquatPhase.BOTTOM:
            if hip > c.hip_angle_depth + 5:
                s.phase = SquatPhase.ASCENDING

        elif s.phase == SquatPhase.ASCENDING:
            if hip >= c.hip_angle_top - 5:
 #               if (t - s.last_top_time) > c.min_rep_duration_s: Might add back if we want to set tempo constraints
                s.correct_rep_count += 1
                s.total_rep_count +=1
                s.last_top_time = t
                self._finish_rep()
                s.phase = SquatPhase.TOP

    def _finish_rep(self):
        s = self.state
        c = self.config

        depth_ok = (
            (c.hip_angle_top - s.min_hip_angle) >= c.min_depth_drop
            and s.min_hip_angle <= c.hip_angle_depth
            and s.min_knee_angle <= c.knee_angle_min_squat
        )

        torso_ok = s.max_torso_angle <= c.torso_angle_max_safe
        knee_warn = s.max_knee_forward_offset > 0.25

        s.rep_history.append(RepFeedback(depth_ok, torso_ok, knee_warn))

        # Reset metrics for next rep
        s.min_hip_angle = 999
        s.min_knee_angle = 999
        s.max_torso_angle = 0
        s.max_knee_forward_offset = 0

    def get_status(self):
        latest = self.state.rep_history[-1] if self.state.rep_history else None
        return {
            "phase": self.state.phase.name,
            "correct_rep_count": self.state.correct_rep_count,
            "total_rep_count": self.state.total_rep_count,
            "last_rep_feedback": vars(latest) if latest else None
        }
