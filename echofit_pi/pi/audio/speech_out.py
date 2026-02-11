import os
import threading
import time
import wave  # <-- add this

SPEAKING = threading.Event()
MUTE_UNTIL = 0.0


class SpeechOut:
    def __init__(self, device: str = "plughw:3,0"):
        self._lock = threading.Lock()
        self.device = device

    def say(self, text: str) -> None:
        global MUTE_UNTIL

        with self._lock:
            print(f"[TTS] {text}")
            wav_path = "/tmp/echofit_tts.wav"

            SPEAKING.set()
            try:
                # Generate wav file
                os.system(f'espeak -w {wav_path} "{text}"')

                # Compute WAV duration so mic stays muted for the full playback length
                try:
                    with wave.open(wav_path, "rb") as wf:
                        frames = wf.getnframes()
                        rate = wf.getframerate()
                        dur = frames / float(rate) if rate else 0.0
                except Exception:
                    dur = 1.8  # fallback

                # Mute for full duration + tail (echo/buffer)
                MUTE_UNTIL = time.time() + dur + 1.3

                # Play through the USB adapter
                os.system(f"aplay -D {self.device} {wav_path}")

                # small gap prevents back-to-back clipping on some adapters
                time.sleep(0.05)

            finally:
                # Extra safety tail after playback ends
                MUTE_UNTIL = max(MUTE_UNTIL, time.time() + 0.6)
                SPEAKING.clear()
