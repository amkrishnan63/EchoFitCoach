
import os
os.environ['ALSA_LOG_LEVEL'] = '0'
import speech_recognition as sr

import time

# ----------------------
# System State
# ----------------------
MODE_NO_WORKOUT = 0
MODE_EXERCISE_SELECTED = 1
MODE_ACTIVE_WORKOUT = 2

current_mode = MODE_NO_WORKOUT
current_exercise = None

# ----------------------
# Command Actions
# ----------------------
def set_exercise(ex):
    global current_mode, current_exercise
    current_exercise = ex
    current_mode = MODE_EXERCISE_SELECTED
    print(f"[SYSTEM] Exercise set to {ex}")

def start_workout():
    global current_mode
    current_mode = MODE_ACTIVE_WORKOUT
    print("[SYSTEM] Workout started.")

def stop_workout():
    global current_mode
    current_mode = MODE_NO_WORKOUT
    print("[SYSTEM] Workout stopped.")
    print("[SYSTEM] System shutting down...")
    raise SystemExit

# ----------------------
# Command Recognition
# ----------------------
def process_transcription(text):
    text = text.lower().strip()
    print(f"[DEBUG] Recognized text: {text}")

    detected = False

    if "start workout" in text or "workout started" in text:
        start_workout()
        detected = True

    if "switch to squat" in text:
        set_exercise("squat")
        detected = True

    if "switch to deadlift" in text:
        set_exercise("deadlift")
        detected = True

    if "switch to bench press" in text or "switch to bench" in text:
        set_exercise("bench press")
        detected = True

    if "stop workout" in text or "workout stopped" in text:
        stop_workout()
        detected = True

    if not detected:
        print("[SYSTEM] No valid command recognized.")

# ----------------------
# Microphone Listening
# ----------------------
recognizer = sr.Recognizer()
mic = sr.Microphone()

print("[SYSTEM] Live voice control active!")
print("[SYSTEM] Speak any command: start workout, stop workout, switch to squat...\n")

while True:
    with mic as source:
        print("[SYSTEM] Listening...")
        recognizer.adjust_for_ambient_noise(source)
        audio = recognizer.listen(source, phrase_time_limit=5)

    try:
        text = recognizer.recognize_google(audio)
        process_transcription(text)
    except sr.UnknownValueError:
        print("[SYSTEM] Could not understand audio")
    except sr.RequestError as e:
        print(f"[SYSTEM] Could not request results; {e}")

    time.sleep(0.2)
