# pi/orchestrator.py
import time
from typing import Optional

from pi.protocol import make_msg
from pi.analysis.squat_analyzer import SquatAnalyzer
from pi.analysis.deadlift_analyzer import DeadliftAnalyzer
from pi.led.ws2812_ring import WS2812Ring, WS2812Config

from pi.imu.imu_danger_tracker import IMUDangerTracker


class Orchestrator:
    """
    Central state machine for EchoFit Pi.

    CV:
      - SquatAnalyzer / DeadliftAnalyzer produce total_rep_count + last_rep_feedback
      - We detect new reps by delta in total_rep_count

    IMU:
      - Baseline pitch calibrated at START_SET (upright)
      - Per rep, IMU latches danger_forward/danger_backward
      - On rep completion, orchestrator finalizes IMU flags and combines with CV metrics

    Rep correctness (UPDATED):
      Squat:    rep_correct = depth_ok   AND NOT danger_forward AND NOT danger_backward
      Deadlift: rep_correct = lockout_ok AND NOT danger_forward AND NOT danger_backward

    Threshold editing (Option B):
      - DO NOT pass thresholds here.
      - Edit defaults inside pi/imu/imu_danger_tracker.py instead.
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

        # IMU dangerous lean tracker (thresholds are edited in imu_danger_tracker.py)
        self.imu = IMUDangerTracker()
        # WS2812 LED ring (optional; turns red when IMU exceeds thresholds during a set)
        self.led = WS2812Ring(WS2812Config(gpio_pin=18, dma=5))
        # LED state
        self._good_pos_latched = False         # stays True once bottom/top reached until rep completes
        self._led_rgb = None                   # cache last color to avoid spamming strip





    # ---------------- Speech Helper ----------------
    def speak_prompt(self, text: str):
        self.last_prompt = text
        try:
            self.speech_out.say(text)
        except Exception as e:
            print(f"[pi] Prompt TTS failed: {e}")

    def _handle_unrecognized_command(self):
        # During a set, ignore unknown speech (prevents chatter)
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
            self.imu.stop_set()
        except Exception:
            pass
        
        self._good_pos_latched = False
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

        # If we just accepted a command, ignore UNKNOWN for a moment
        if intent == "UNKNOWN" and now < self._ignore_unknown_until:
            return

        if intent == "SWITCH_EXERCISE":
            # Don't allow switching workouts during an active set
            if self.state == self.STATE_SET_ACTIVE:
                # Optional: remind user what they can do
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
            # Never allow switching workouts during an active set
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
        if exercise not in ("squat", "deadlift"):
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

        if self.exercise == "squat":
            self.analyzer = SquatAnalyzer()
        elif self.exercise == "deadlift":
            self.analyzer = DeadliftAnalyzer()
        else:
            return

        self.state = self.STATE_SET_ACTIVE

        # IMU: start + baseline calibration at set start (upright)
        try:
            self.imu.start_set()
            self.imu.calibrate_baseline()
            print("[pi] IMU baseline calibrated at set start.")
        except Exception as e:
            # Do not crash set if IMU fails
            print(f"[pi] IMU baseline calibration failed: {e}")
        
        self._good_pos_latched = False
        self._set_led_rgb((0, 0, 255))  # BLUE


        self.send_to_desktop("SET_STARTED", {"exercise": self.exercise})
        try:
            self.speech_out.say("Set started")
        except Exception:
            pass
        self.speak_prompt("Say End Set to Stop")

    def _end_set(self):
        self._ignore_unknown_until = time.time() + 3.0

        try:
            self.imu.stop_set()
        except Exception:
            pass
        
        self._good_pos_latched = False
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
            self.imu.stop_set()
        except Exception:
            pass

        self.exercise = None
        self.state = self.STATE_SELECT_WORKOUT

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

        # Update analyzer (correct API for your analyzers)
        self.analyzer.update_custom(kp, int(w), int(h), float(ts))
        status = self.analyzer.get_status() or {}
        
        # Latch "good position reached" for LED (stays latched until rep completes)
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
        elif self.exercise == "deadlift":
            lockout_ok = bool(last_fb.get("lockout_ok", False))
            depth_ok = None
        else:
            depth_ok = None
            lockout_ok = None

        # Emit REP_RESULT once per new rep
        for _ in range(reps_new):
            # Finalize IMU flags for this rep (resets for next rep)
            try:
                imu_flags = self.imu.finalize_rep()
            except Exception:
                imu_flags = {"danger_forward": False, "danger_backward": False}

            danger_forward = bool(imu_flags.get("danger_forward", False))
            danger_backward = bool(imu_flags.get("danger_backward", False))
            danger_roll_pos = bool(imu_flags.get("danger_roll_pos", False))
            danger_roll_neg = bool(imu_flags.get("danger_roll_neg", False))
            


            # Combine CV + IMU into rep correctness
            if self.exercise == "squat":
                rep_correct = bool(depth_ok) and (not danger_forward) and (not danger_backward) and (not danger_roll_pos) and (not danger_roll_neg)


            elif self.exercise == "deadlift":
                rep_correct = bool(lockout_ok) and (not danger_forward) and (not danger_backward) and (not danger_roll_pos) and (not danger_roll_neg)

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

            self.send_to_desktop("REP_RESULT", out)
            # Rep completed: reset to BLUE for next rep (danger can still override in tick)
            self._good_pos_latched = False
            self._set_led_rgb((0, 0, 255))  # BLUE


    # ---------------- Main loop ----------------
    def tick(self):
        if self.state == self.STATE_SELECT_WORKOUT and self.exercise is None and self.last_prompt is None:
            self.send_workout_ready()
            self.speak_prompt("Ready for Workout Selection. say switch to your desired workout.")

        while not self.intents_q.empty():
            intent, value = self.intents_q.get()
            self._handle_intent(intent, value)

        # Drain frames_q if unused
        while not self.frames_q.empty():
            _ = self.frames_q.get()

        # IMU sampling/update while set is active
        if self.state == self.STATE_SET_ACTIVE:
            try:
                self.imu.update()
            except Exception:
                pass
            
            # LED priority: RED (danger) > GREEN (good position latched) > BLUE (default)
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

