# pi/audio/speech_in.py
import os
import math
import threading
import time
from queue import Queue

import speech_recognition as sr

from pi.audio import speech_out


# ---------------- Intent parsing ----------------

def parse_intent(text: str):
    """
    Conservative intent parsing to avoid accidental triggers.
    """
    t = (text or "").lower().strip()

    # Normalize some common filler
    t = t.replace("work out", "workout").replace("dead lift", "deadlift").replace("echo fit", "echofit")

    # SWITCH EXERCISE
    if "squat" in t and ("switch" in t or t == "squat" or "to squat" in t):
        return ("SWITCH_EXERCISE", "squat")

    if "deadlift" in t and ("switch" in t or t == "deadlift" or "to deadlift" in t):
        return ("SWITCH_EXERCISE", "deadlift")

    # START / END SET
    # Require strong cues so random words don't trigger
    if "start set" in t or t == "start" or (("start" in t) and ("set" in t)):
        return ("START_SET", None)

    if "end set" in t or "stop set" in t or t == "end" or t == "stop" or (("end" in t) and ("set" in t)) or (("stop" in t) and ("set" in t)):
        return ("END_SET", None)

    # SWITCH WORKOUT (back to workout selection)
    if "switch workout" in t or (("switch" in t) and ("workout" in t)):
        return ("SWITCH_WORKOUT", None)

    return ("UNKNOWN", t)


# ---------------- Wake word ----------------

def _contains_wake(text: str) -> bool:
    """
    Keep wake word STRICT to reduce false triggers.
    Do NOT include generic words like 'echo' or 'coach' alone.
    """
    t = (text or "").lower().strip()
    if not t:
        return False

    variants = [
        "hey echofit",
        "hey echo fit",
        "hey echofit coach",
        "hey echo fit coach",
        "coach",
        "echofit",
    ]
    return any(v in t for v in variants)


# ---------------- arecord helpers ----------------

def _arecord_duration_arg(seconds: float) -> str:
    # many arecord builds require integer seconds
    return str(max(1, int(math.ceil(float(seconds)))))


def _play_beep(beep_path: str = "assets/beep.wav"):
    """
    Plays a short beep without using TTS.
    Uses aplay (fast). If file missing, just no-op.
    """
    try:
        if os.path.exists(beep_path):
            os.system(f"aplay -q {beep_path}")
    except Exception:
        pass


# ---------------- SpeechIn ----------------

class SpeechIn:
    """
    Wake-word gated speech input using ALSA arecord.

    Flow:
      WAIT_WAKE:
        - record wake clip
        - transcribe
        - if wake phrase detected -> beep -> go to WAIT_COMMAND

      WAIT_COMMAND:
        - record one command clip (single chunk)
        - transcribe
        - parse intent and push into intents queue
    """

    def __init__(
        self,
        intents_q: Queue,
        speech_out=None,          # compatibility with pi_main.py; not used
        speech_out_obj=None,      # compatibility; not used
        alsa_capture_device: str = "hw:3,0",
        sample_rate: int = 16000,
        channels: int = 2,

        wake_clip_seconds: float = 1.0,
        wake_cooldown_s: float = 0.1,

        command_seconds: float = 3.0,
        command_timeout_s: float = 6.0,

        post_wake_delay_s: float = 0.1,      # 0.0 = start command record immediately
        beep_path: str = "assets/beep.wav",

        ambient_adjust_seconds: float = 0.0,
    ):
        self.q = intents_q

        self.alsa_device = alsa_capture_device
        self.rate = sample_rate
        self.channels = channels

        self.wake_clip_seconds = float(wake_clip_seconds)
        self.wake_cooldown_s = float(wake_cooldown_s)

        self.command_seconds = float(command_seconds)
        self.command_timeout_s = float(command_timeout_s)

        self.post_wake_delay_s = float(max(0.0, post_wake_delay_s))
        self.beep_path = beep_path

        self.ambient_adjust_seconds = float(ambient_adjust_seconds)

        self._stop = threading.Event()
        self._thread = None

        self._r = sr.Recognizer()
        try:
            self._r.dynamic_energy_threshold = True
        except Exception:
            pass

        self._waiting_for_command = False
        self._wake_time = 0.0
        self._last_wake_trigger = 0.0

        self._last_unknown_t = 0.0
        self._unknown_cooldown = 2.0

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _record_wav(self, wav_path: str, seconds: float) -> bool:
        dur = _arecord_duration_arg(seconds)
        cmd = (
            f"arecord -q -D {self.alsa_device} "
            f"-f S16_LE -r {self.rate} -c {self.channels} "
            f"-d {dur} {wav_path}"
        )
        rc = os.system(cmd)
        return rc == 0 and os.path.exists(wav_path) and os.path.getsize(wav_path) > 2000

    def _recognize_wav(self, wav_path: str) -> str:
        with sr.AudioFile(wav_path) as source:
            if self.ambient_adjust_seconds and self.ambient_adjust_seconds > 0:
                try:
                    self._r.adjust_for_ambient_noise(source, duration=self.ambient_adjust_seconds)
                except Exception:
                    pass
            audio = self._r.record(source)
        return self._r.recognize_google(audio)

    def _wait_out_tts(self):
        # Avoid self-trigger during other system TTS prompts
        while speech_out.SPEAKING.is_set() or (time.time() < speech_out.MUTE_UNTIL):
            time.sleep(0.05)

    def _run(self):
        wav_wake = "/tmp/echofit_wake.wav"
        wav_cmd = "/tmp/echofit_cmd.wav"

        while not self._stop.is_set():
            try:
                self._wait_out_tts()

                if self._waiting_for_command and (time.time() - self._wake_time) > self.command_timeout_s:
                    self._waiting_for_command = False

                # ---------- WAIT_WAKE ----------
                if not self._waiting_for_command:
                    if time.time() - self._last_wake_trigger < self.wake_cooldown_s:
                        time.sleep(0.02)
                        continue

                    ok = self._record_wav(wav_wake, self.wake_clip_seconds)
                    if not ok:
                        time.sleep(0.02)
                        continue

                    try:
                        text = self._recognize_wav(wav_wake)
                        if text:
                            print("[SpeechIn] Heard (wake-scan):", text)
                    except sr.UnknownValueError:
                        continue
                    except sr.RequestError as e:
                        print("[SpeechIn] Google SR request failed:", e)
                        time.sleep(0.2)
                        continue

                    if _contains_wake(text):
                        self._waiting_for_command = True
                        self._wake_time = time.time()
                        self._last_wake_trigger = time.time()

                        _play_beep(self.beep_path)

                        if self.post_wake_delay_s > 0:
                            time.sleep(self.post_wake_delay_s)

                    continue

                # ---------- WAIT_COMMAND ----------
                ok = self._record_wav(wav_cmd, self.command_seconds)
                if not ok:
                    self._waiting_for_command = False
                    time.sleep(0.02)
                    continue

                try:
                    text = self._recognize_wav(wav_cmd)
                    print("[SpeechIn] Heard (command):", text)
                except sr.UnknownValueError:
                    self._waiting_for_command = False
                    continue
                except sr.RequestError as e:
                    print("[SpeechIn] Google SR request failed:", e)
                    self._waiting_for_command = False
                    time.sleep(0.2)
                    continue

                self._waiting_for_command = False

                intent = parse_intent(text)
                if not intent:
                    continue

                # Drop empty UNKNOWN
                if intent[0] == "UNKNOWN" and (not intent[1] or not intent[1].strip()):
                    continue

                # Cooldown UNKNOWN to avoid spam
                if intent[0] == "UNKNOWN":
                    now = time.time()
                    if now - self._last_unknown_t < self._unknown_cooldown:
                        continue
                    self._last_unknown_t = now

                self.q.put(intent)

            except Exception as e:
                print("[SpeechIn] Error:", repr(e))
                time.sleep(0.1)
