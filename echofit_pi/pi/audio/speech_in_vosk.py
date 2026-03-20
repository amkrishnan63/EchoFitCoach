# pi/audio/speech_in_vosk.py
import json
import os
import subprocess
import threading
import time
from queue import Queue
from typing import Optional

from vosk import Model, KaldiRecognizer
from pi.audio import speech_out


# ---------------- text normalization ----------------

def _norm(text: str) -> str:
    t = (text or "").lower().strip()

    # spacing / phrase normalizations
    t = t.replace("work out", "workout")
    t = t.replace("echo fit", "echofit")

    # deadlift common mishears (map them all to deadlift)
    t = t.replace("dead lift", "deadlift")
    t = t.replace("dead left", "deadlift")
    t = t.replace("dead lived", "deadlift")
    t = t.replace("dead list", "deadlift")
    t = t.replace("dead lips", "deadlift")

    # squat mishear
    t = t.replace("swat", "squat")

    # situp phrase
    t = t.replace("sit up", "situp")
    return t



# ---------------- intent parsing ----------------

def parse_intent(text: str):
    t = _norm(text)

    if "squat" in t:
        return ("SWITCH_EXERCISE", "squat")

    if "deadlift" in t:
        return ("SWITCH_EXERCISE", "deadlift")

    if "situp" in t:
        return ("SWITCH_EXERCISE", "situp")

    if t in ("start", "start set"):
        return ("START_SET", None)

    if t in ("end", "stop", "end set", "stop set"):
        return ("END_SET", None)

    if "switch workout" in t:
        return ("SWITCH_WORKOUT", None)

    return ("UNKNOWN", t)


# ---------------- wake detection ----------------

def _contains_wake(text: str) -> bool:
    t = _norm(text)
    wake_phrases = (
        "hey echofit",
        "hey echofit coach",
        "hey echo fit",
        "hey echo fit coach",
        "hey echo",
    )
    return any(w in t for w in wake_phrases)



def _play_beep(beep_path: str):
    try:
        if os.path.exists(beep_path):
            os.system(f"aplay -q {beep_path}")
    except Exception:
        pass


# ---------------- SpeechInVosk ----------------

class SpeechInVosk:
    """
    Continuous streaming ASR using:
      arecord -> raw PCM -> Vosk

    Grammar-restricted for high accuracy.
    Wake + single command per wake.
    """

    def __init__(
        self,
        intents_q: Queue,
        alsa_capture_device: str = "plughw:3,0",
        sample_rate: int = 16000,
        channels: int = 1,
        model_path: str = "models/vosk-model-en-us-0.22",
        beep_path: str = "assets/beep.wav",
        command_timeout_s: float = 8.0,
        debug: bool = True,
    ):
        self.q = intents_q
        self.alsa_device = alsa_capture_device
        self.rate = int(sample_rate)
        self.channels = int(channels)
        self.beep_path = beep_path
        self.command_timeout_s = float(command_timeout_s)
        self.debug = bool(debug)

        if not os.path.isdir(model_path):
            raise RuntimeError(f"Vosk model not found: {model_path}")

        # ---------------- COMMAND GRAMMAR ----------------
        grammar = json.dumps([
            # wake (STRICT)
            "hey echofit",
            "hey echofit coach",
            "hey echo fit",
            "hey echo fit coach",
            "hey echo",

            # exercise switching (deadlift variants added)
            "squat",
            "switch to squat",

            "deadlift",
            "dead lift",
            "dead left",
            "dead list",
            "dead lived",
            "dead lips",
            "switch to deadlift",
            "switch to dead lift",
            "switch to dead left",
            
            "situp",
            "sit up",
            "sit-up",
            "switch to situp",
            "switch to sit up",
            "switch to sit-up",

            # set control
            "start",
            "start set",
            "end",
            "stop",
            "end set",
            "stop set",

            # other
            "switch workout",
        ])


        self._model = Model(model_path)
        self._rec = KaldiRecognizer(self._model, self.rate, grammar)
        self._rec.SetWords(False)

        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None

        self._mode = "WAIT_WAKE"
        self._wake_time = 0.0

    # ---------------- lifecycle ----------------

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        try:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
        except Exception:
            pass

    # ---------------- internals ----------------

    def _start_arecord(self):
        cmd = [
            "arecord",
            "-q",
            "-D", self.alsa_device,
            "-f", "S16_LE",
            "-r", str(self.rate),
            "-c", str(self.channels),
            "-t", "raw",
        ]
        if self.debug:
            print("[SpeechInVosk] Starting:", " ".join(cmd))
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)

    def _wait_out_tts(self):
        while speech_out.SPEAKING.is_set() or (time.time() < speech_out.MUTE_UNTIL):
            time.sleep(0.02)

    # ---------------- main loop ----------------

    def _run(self):
        self._start_arecord()
        assert self._proc and self._proc.stdout

        while not self._stop.is_set():
            self._wait_out_tts()

            data = self._proc.stdout.read(4000)
            if not data:
                time.sleep(0.01)
                continue

            try:
                if self._rec.AcceptWaveform(data):
                    res = json.loads(self._rec.Result())
                    text = _norm(res.get("text", ""))

                    if not text:
                        continue

                    if self.debug:
                        print(f"[SpeechInVosk] Final ({self._mode}): {text}")

                    if self._mode == "WAIT_WAKE":
                        if _contains_wake(text):
                            self._mode = "WAIT_COMMAND"
                            self._wake_time = time.time()
                            _play_beep(self.beep_path)
                        continue

                    # WAIT_COMMAND
                    if (time.time() - self._wake_time) > self.command_timeout_s:
                        self._mode = "WAIT_WAKE"
                        continue

                    intent = parse_intent(text)
                    if intent[0] != "UNKNOWN":
                        self.q.put(intent)
                    elif self.debug:
                        print("[SpeechInVosk] Unknown command:", text)

                    self._mode = "WAIT_WAKE"

            except Exception as e:
                print("[SpeechInVosk] Error:", repr(e))
                time.sleep(0.05)

        try:
            if self._proc and self._proc.poll() is None:
                self._proc.terminate()
        except Exception:
            pass
