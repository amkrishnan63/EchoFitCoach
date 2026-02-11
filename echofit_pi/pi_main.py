#!/usr/bin/env python3
import argparse
import time
from queue import Queue

from pi.net.pi_server import PiServer
from pi.audio.speech_in_vosk import SpeechInVosk
from pi.audio.speech_out import SpeechOut
from pi.orchestrator import Orchestrator

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=9999)
    args = ap.parse_args()

    intents_q = Queue()
    frames_q = Queue()

    speech_out = SpeechOut()
    # Startup audio (plays once when the Pi program launches)
    try:
        speech_out.say("EchoFit Coach Active")
    except Exception as e:
        print(f"[pi] Startup TTS failed: {e}")

    orchestrator = Orchestrator(intents_q=intents_q, frames_q=frames_q, speech_out=speech_out)

    server = PiServer(
        host=args.host,
        port=args.port,
        on_message=orchestrator.handle_desktop_message,
        on_connect=orchestrator.handle_desktop_connect,
        on_disconnect=orchestrator.handle_desktop_disconnect,
    )
    server.start()
    orchestrator.attach_server(server)

    # Tell user to connect desktop (but do NOT start listening yet)
    speech_out.say("Please connect the desktop")

    # Wait until the desktop is truly ready (connected + camera warmed + DESKTOP_READY received)
    print("[pi_main] Waiting for desktop readiness (DESKTOP_READY)...")
    while not orchestrator.desktop_ready:
        time.sleep(0.1)


    # Start speech recognition only AFTER desktop is ready
    speech_in = SpeechInVosk(
        intents_q=intents_q,
        alsa_capture_device="plughw:3,0",
        sample_rate=16000,
        channels=1,  # IMPORTANT: mono for Vosk
        model_path="models/vosk-model-small-en-us-0.15",
        beep_path="assets/beep.wav",
        command_timeout_s=8.0,
        debug=True,
    )

    speech_in.start()

    # Now start orchestrator + prompt user
    orchestrator.send_workout_ready()

    try:
        while True:
            orchestrator.tick()
            time.sleep(0.01)
    except KeyboardInterrupt:
        speech_out.say("Exiting EchoFit")
    finally:
        speech_in.stop()
        server.stop()

if __name__ == "__main__":
    main()
