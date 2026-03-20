# pi/orchestrator.py
import time
from typing import Optional

from pi.protocol import make_msg
from pi.analysis.squat_analyzer import SquatAnalyzer
from pi.analysis.deadlift_analyzer import DeadliftAnalyzer
from pi.analysis.situp_analyzer import SitupAnalyzer
from pi.led.ws2812_ring import WS2812Ring, WS2812Config

from pi.imu.imu_danger_tracker import IMUDangerTracker
from pi.imu.imu_situp_height_tracker import IMUSitupHeightTracker


class Orchestrator:
    """
    Central state machine for EchoFit Pi.

    CV:
      - SquatAnalyzer / DeadliftAnalyzer / SitupAnalyzer produce total_rep_count + last_rep_feedback
      - We detect new reps by delta in total_rep_count

    IMU:
      - Squat/Deadlift: Baseline pitch calibrated at START_SET (upright), per-rep danger latch
      - Situp: Baseline pitch calibrated at START_SET (flat), per-rep height check (rise_ok)

    Rep correctness:
      Squat:    rep_correct = depth_ok   AND NOT danger_forward/backward/roll
      Deadlift: rep_correct = lockout_ok AND NOT danger_forward/backward/roll
      Situp:    rep_correct = legs_still AND rise_ok
    """

    STATE_SELECT_WORKOUT = "SELECT_WORKOUT"
    STATE_READY_FOR_SET = "READY_FOR_SET"
    STATE_SET_ACTIVE = "SET_ACTIVE"

    def __init__(self, intents_q, frames_q, speech_out):
        self._ignore_unknown_until = 0.0
        self.desktop_ready = False
        self.last_prompt = None

        self.intents_q = intents_q
        self.frames_q = frames_q
        self.speech_out = speech_out

        self.server = None

        self.state = self.STATE_SELECT_WORKOUT
        self.exercise: Optional[str] = None

        self.rep_count = 0
        self.correct_rep_count = 0
        self.analyzer = None

        # Rep + phase tracking
        self._last_total_reps = 0
        self._prev_phase = None
        self._last_phase_send = 0.0
        self._phase_interval = 0.5  # seconds

        # IMU trackers
        self.imu = IMUDangerTracker()
        self.imu_situp = IMUSitupHeightTracker()

        # WS2812 LED ring
        self.led = WS2812Ring(WS2812Config(gpio_pin=18, dma=5))

        # LED state
        self._good_pos_latched = False   # squat/deadlift only
        self._led_rgb = None             # cache last color
        self._legs_moved_latched = False # situp: latch RED until rep completes

        # Debug throttle
        self._last_knee_print = 0.0

    # ---------------- Speech Helper ----------------
    def speak_prompt(self, text: str):
        self.last_prompt = text
        try:
            self.speech_out.say(text)
        except Exception as e:
            print(f"[pi] Prompt TTS failed: {e}")

    def _handle_unrecognized_command(self):
        if self.state == self.STATE_SET_ACTIVE:
            return
        try:
            self.speech_out.say("Command not recognized")
            if self.last_prompt:
                self.speech_out.say(self.last_prompt)
        except Exception as e:
            print(f"[pi] Unrecognized command TTS failed: {e}")

    # ---------------- LED Helper ----------------
    def _set_led_rgb(self, rgb):
        if self._led_rgb == rgb:
            return
        self._led_rgb = rgb
        try:
            self.led.on(rgb=rgb)
        except Exception:
            pass

    def _led_off(self):
        self._led_rgb = None
        try:
            self.led.off()
        except Exception:
            pass

    # ---------------- Networking ----------------
    def attach_server(self, server):
        self.server = server

    def send_to_desktop(self, msg_type, payload=None):
        if self.server is None:
            return
        self.server.send(make_msg(msg_type, source="pi", payload=payload))

    def send_workout_ready(self):
        self.send_to_desktop("WORKOUT_READY", {})

    # ---------------- Desktop events ----------------
    def handle_desktop_connect(self):
        self.send_to_desktop("PI_CONNECTED", {})
        self.speech_out.say("Desktop Connected")

    def handle_desktop_disconnect(self):
        self.desktop_ready = False
        self.analyzer = None
        if self.state == self.STATE_SET_ACTIVE:
            self.state = self.STATE_READY_FOR_SET

        try:
            if self.exercise == "situp":
                self.imu_situp.stop_set()
            else:
                self.imu.stop_set()
        except Exception:
            pass

        self._good_pos_latched = False
        self._legs_moved_latched = False
        self._led_off()

        try:
            self.speech_out.say("Desktop Disconnected")
        except Exception as e:
            print(f"[pi] TTS failed on desktop disconnect: {e}")

    def handle_desktop_message(self, msg):
        msg_type = msg.get("type")
        payload = msg.get("payload") or {}

        if msg_type == "DESKTOP_READY":
            self.desktop_ready = True
            return

        if msg_type == "KEYPOINT_FRAME":
            if self.state == self.STATE_SET_ACTIVE:
                self._handle_keypoints(payload)

    # ---------------- Speech intents ----------------
    def _handle_intent(self, intent, value):
        now = time.time()

        if intent == "UNKNOWN" and now < self._ignore_unknown_until:
            return

        if intent == "SWITCH_EXERCISE":
            if self.state == self.STATE_SET_ACTIVE:
                try:
                    self.speech_out.say("Say End Set to stop")
                except Exception:
                    pass
                return

            self._ignore_unknown_until = now + 1.5
            self._select_exercise(value)

        elif intent == "START_SET":
            if self.state == self.STATE_READY_FOR_SET:
                self._ignore_unknown_until = now + 1.5
                self._start_set()

        elif intent == "END_SET":
            if self.state == self.STATE_SET_ACTIVE:
                self._ignore_unknown_until = now + 1.5
                self._end_set()

        elif intent == "SWITCH_WORKOUT":
            if self.state == self.STATE_SET_ACTIVE:
                try:
                    self.speech_out.say("Say End Set to stop")
                except Exception:
                    pass
                return

            if self.state == self.STATE_READY_FOR_SET:
                self._ignore_unknown_until = now + 1.5
                self._reset_to_workout_selection()
            else:
                self._handle_unrecognized_command()

        else:
            self._handle_unrecognized_command()

    # ---------------- State transitions ----------------
    def _select_exercise(self, exercise):
        exercise = (exercise or "").strip().lower()
        if exercise not in ("squat", "deadlift", "situp"):
            self._handle_unrecognized_command()
            return

        self.exercise = exercise
        self.state = self.STATE_READY_FOR_SET

        self.send_to_desktop("EXERCISE_SELECTED", {"exercise": exercise})
        self.speak_prompt(f"{exercise} selected, say Start Set or switch workout")

    def _start_set(self):
        self.rep_count = 0
        self.correct_rep_count = 0
        self._last_total_reps = 0
        self._prev_phase = None
        self._last_phase_send = 0.0
        self._good_pos_latched = False
        self._legs_moved_latched = False

        if self.exercise == "squat":
            self.analyzer = SquatAnalyzer()
        elif self.exercise == "deadlift":
            self.analyzer = DeadliftAnalyzer()
        elif self.exercise == "situp":
            self.analyzer = SitupAnalyzer()
        else:
            return

        self.state = self.STATE_SET_ACTIVE

        # IMU: start + baseline calibration at set start
        try:
            if self.exercise == "situp":
                self.imu_situp.start_set()
                self.imu_situp.calibrate_baseline_flat()
                print("[pi] IMU flat baseline calibrated at set start (situp).")
            else:
                self.imu.start_set()
                self.imu.calibrate_baseline()
                print("[pi] IMU upright baseline calibrated at set start.")
        except Exception as e:
            print(f"[pi] IMU baseline calibration failed: {e}")

        # Default LED BLUE at set start
        self._set_led_rgb((0, 0, 255))

        self.send_to_desktop("SET_STARTED", {"exercise": self.exercise})
        try:
            self.speech_out.say("Set started")
        except Exception:
            pass
        self.speak_prompt("Say End Set to Stop")

    def _end_set(self):
        self._ignore_unknown_until = time.time() + 3.0

        try:
            if self.exercise == "situp":
                self.imu_situp.stop_set()
            else:
                self.imu.stop_set()
        except Exception:
            pass

        self._good_pos_latched = False
        self._legs_moved_latched = False

        self._led_off()

        self.state = self.STATE_READY_FOR_SET
        self.analyzer = None

        self.send_to_desktop("SET_ENDED", {
            "total_reps": self.rep_count,
            "correct_reps": self.correct_rep_count,
        })

        try:
            self.speech_out.say("Set ended")
        except Exception:
            pass
        self.speak_prompt("say Start set, or switch workout")

    def _reset_to_workout_selection(self):
        try:
            if self.exercise == "situp":
                self.imu_situp.stop_set()
            else:
                self.imu.stop_set()
        except Exception:
            pass

        self.exercise = None
        self.state = self.STATE_SELECT_WORKOUT

        self._good_pos_latched = False
        self._legs_moved_latched = False
        self._led_off()

        self.send_to_desktop("WORKOUT_ENDED", {})
        self.speak_prompt("Ready for Workout Selection. Say switch to your desired workout.")

    # ---------------- CV processing ----------------
    def _handle_keypoints(self, payload):
        if not self.analyzer:
            return

        kp = payload.get("kp") or payload.get("keypoints")
        if kp is None:
            return

        w = payload.get("w") or payload.get("width") or 0
        h = payload.get("h") or payload.get("height") or 0
        ts = payload.get("ts") or payload.get("timestamp") or time.time()

        # ---- SITUP: compute IMU "UP achieved" signal BEFORE analyzer update ----
        if self.exercise == "situp":
            try:
                latest_imu = self.imu_situp.get_latest()
                peak = float(latest_imu.get("peak_pitch_rel", 0.0))
                imu_up_now = peak >= float(self.imu_situp.rise_thresh_deg)
            except Exception:
                imu_up_now = False

            # Pass IMU gate into analyzer (RISING -> UP is IMU-driven)
            try:
                self.analyzer.set_imu_up_now(imu_up_now)
            except Exception:
                pass

        # Update analyzer (CV)
        self.analyzer.update_custom(kp, int(w), int(h), float(ts))
        status = self.analyzer.get_status() or {}

        # Latch "good position reached" for squat/deadlift LED
        phase_now = status.get("phase")
        if self.exercise == "squat" and phase_now == "BOTTOM":
            self._good_pos_latched = True
        elif self.exercise == "deadlift" and phase_now == "TOP":
            self._good_pos_latched = True

        # Throttled phase updates
        t = time.time()
        if (t - self._last_phase_send) >= self._phase_interval:
            self._last_phase_send = t
            phase = status.get("phase")
            if phase is not None and phase != self._prev_phase:
                self._prev_phase = phase
                self.send_to_desktop("PHASE_UPDATE", {"exercise": self.exercise, "phase": phase})

        # Detect rep increments via analyzer total_rep_count
        total = int(status.get("total_rep_count", 0))
        reps_new = 0
        if total > self._last_total_reps:
            reps_new = total - self._last_total_reps
            self._last_total_reps = total
            self.rep_count = total

        last_fb = status.get("last_rep_feedback") or {}

        # Pull CV correctness metric
        if self.exercise == "squat":
            depth_ok = bool(last_fb.get("depth_ok", False))
            lockout_ok = None
            legs_still = None
        elif self.exercise == "deadlift":
            lockout_ok = bool(last_fb.get("lockout_ok", False))
            depth_ok = None
            legs_still = None
        elif self.exercise == "situp":
            # IMPORTANT: default True so empty last_rep_feedback doesn't force "moved"
            legs_still = bool(last_fb.get("legs_still", True))
            depth_ok = None
            lockout_ok = None
        else:
            depth_ok = None
            lockout_ok = None
            legs_still = None

        # Emit REP_RESULT once per new rep
        for _ in range(reps_new):

            # --- Finalize IMU for this rep ---
            if self.exercise == "situp":
                try:
                    imu_out = self.imu_situp.finalize_rep()
                except Exception:
                    imu_out = {"rise_ok": False, "peak_pitch_rel": 0.0}

                rise_ok = bool(imu_out.get("rise_ok", False))
                peak_pitch_rel = float(imu_out.get("peak_pitch_rel", 0.0))

                danger_forward = False
                danger_backward = False
                danger_roll_pos = False
                danger_roll_neg = False

            else:
                try:
                    imu_flags = self.imu.finalize_rep()
                except Exception:
                    imu_flags = {
                        "danger_forward": False,
                        "danger_backward": False,
                        "danger_roll_pos": False,
                        "danger_roll_neg": False,
                    }

                danger_forward = bool(imu_flags.get("danger_forward", False))
                danger_backward = bool(imu_flags.get("danger_backward", False))
                danger_roll_pos = bool(imu_flags.get("danger_roll_pos", False))
                danger_roll_neg = bool(imu_flags.get("danger_roll_neg", False))

                rise_ok = None
                peak_pitch_rel = None

            # --- Combine CV + IMU into rep correctness ---
            if self.exercise == "squat":
                rep_correct = (
                    bool(depth_ok)
                    and (not danger_forward)
                    and (not danger_backward)
                    and (not danger_roll_pos)
                    and (not danger_roll_neg)
                )
            elif self.exercise == "deadlift":
                rep_correct = (
                    bool(lockout_ok)
                    and (not danger_forward)
                    and (not danger_backward)
                    and (not danger_roll_pos)
                    and (not danger_roll_neg)
                )
            elif self.exercise == "situp":
                rep_correct = bool(legs_still) and bool(rise_ok)
            else:
                rep_correct = False

            if rep_correct:
                self.correct_rep_count += 1
                try:
                    self.speech_out.say("Correct rep")
                except Exception:
                    pass
            else:
                try:
                    self.speech_out.say("Incorrect rep")
                except Exception:
                    pass

            out = {
                "rep_count": self.rep_count,
                "correct_rep_count": self.correct_rep_count,
                "rep_correct": rep_correct,
                "danger_forward": danger_forward,
                "danger_backward": danger_backward,
                "danger_roll_pos": danger_roll_pos,
                "danger_roll_neg": danger_roll_neg,
            }

            if self.exercise == "squat":
                out["depth_ok"] = bool(depth_ok)
            elif self.exercise == "deadlift":
                out["lockout_ok"] = bool(lockout_ok)
            elif self.exercise == "situp":
                out["legs_still"] = bool(legs_still)
                out["rise_ok"] = bool(rise_ok)
                out["rise_peak_pitch_rel"] = float(peak_pitch_rel)

            self.send_to_desktop("REP_RESULT", out)

            # Rep completed: reset squat/deadlift good-pos latch
            self._good_pos_latched = False

            # Default back to BLUE for next rep (situp tick may override with GREEN/RED)
            self._set_led_rgb((0, 0, 255))

    # ---------------- Main loop ----------------
    def tick(self):
        if self.state == self.STATE_SELECT_WORKOUT and self.exercise is None and self.last_prompt is None:
            self.send_workout_ready()
            self.speak_prompt("Ready for Workout Selection. say switch to your desired workout.")

        while not self.intents_q.empty():
            intent, value = self.intents_q.get()
            self._handle_intent(intent, value)

        while not self.frames_q.empty():
            _ = self.frames_q.get()

        # IMU sampling/update while set is active
        if self.state == self.STATE_SET_ACTIVE:
            if self.exercise == "situp":
                # Situp LED priority:
                # RED while legs are wrong
                # otherwise GREEN if target height reached
                # otherwise BLUE
                try:
                    self.imu_situp.update()
                    latest = self.imu_situp.get_latest()
                    peak = float(latest.get("peak_pitch_rel", 0.0))

                    legs_still_now = True
                    if self.analyzer is not None:
                        status = self.analyzer.get_status() or {}
                        legs_still_now = bool(status.get("legs_still_now", True))

                    height_reached = peak >= float(self.imu_situp.rise_thresh_deg)

                    if not legs_still_now:
                        self._set_led_rgb((255, 0, 0))   # RED
                    elif height_reached:
                        self._set_led_rgb((0, 255, 0))   # GREEN
                    else:
                        self._set_led_rgb((0, 0, 255))   # BLUE
                except Exception:
                    pass

            else:
                # Squat/Deadlift: existing danger LED behavior
                try:
                    self.imu.update()
                except Exception:
                    pass

                try:
                    latest = self.imu.get_latest()
                    danger_now = bool(latest.get("danger_now", False))

                    if danger_now:
                        self._set_led_rgb((255, 0, 0))      # RED
                    elif self._good_pos_latched:
                        self._set_led_rgb((0, 255, 0))      # GREEN
                    else:
                        self._set_led_rgb((0, 0, 255))      # BLUE
                except Exception:
                    pass
