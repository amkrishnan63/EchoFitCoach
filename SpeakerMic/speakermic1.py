import os
import sys
import time
import threading
import speech_recognition as sr

log_file = open("results.txt", "w")

def log(text):
    print(text)
    log_file.write(text + "\n")
    log_file.flush()

def speak(text):
    log(f"[AI] {text}")
    os.system(f'espeak "{text}"')

MODE_HOME = 0
MODE_START_WORKOUT = 1
MODE_ACTIVE_WORKOUT = 2

current_mode = MODE_HOME
current_exercise = None

squat_reps = 0
deadlift_reps = 0
bench_reps = 0

rep_lock = threading.Lock()
stop_event = threading.Event()
counting_active = False

def rep_counter():
    global squat_reps, deadlift_reps, bench_reps, current_exercise
    while True:
        if counting_active and current_exercise:
            rep_time = 3.25
            interval = 0.05
            elapsed = 0
            while elapsed < rep_time:
                if stop_event.is_set():
                    break
                time.sleep(interval)
                elapsed += interval
            else:
                with rep_lock:
                    if current_exercise == "squat":
                        squat_reps += 1
                        speak(f"Squat rep {squat_reps}")
                    elif current_exercise == "deadlift":
                        deadlift_reps += 1
                        speak(f"Deadlift rep {deadlift_reps}")
                    elif current_exercise == "bench press":
                        bench_reps += 1
                        speak(f"Bench press rep {bench_reps}")
        else:
            time.sleep(0.1)

threading.Thread(target=rep_counter, daemon=True).start()

def choose_exercise():
    global current_mode, current_exercise, counting_active
    current_mode = MODE_START_WORKOUT
    current_exercise = None
    speak("Workout started! Please choose an exercise: squat, deadlift, or bench press. Say 'stop workout' to finish.")

def set_exercise(ex):
    global current_mode, current_exercise
    current_exercise = ex
    current_mode = MODE_EXERCISE_SELECTED
    speak(f"Exercise selected: {ex}")

def start_exercise(ex):
    global current_mode, current_exercise, counting_active
    stop_event.clear()
    current_exercise = ex
    current_mode = MODE_ACTIVE_WORKOUT
    counting_active = True
    speak(f"Starting {current_exercise}. I will count reps for you!")

def pause_exercise():
    global counting_active, current_mode, current_exercise
    counting_active = False
    stop_event.set()
    if current_exercise == "squat":
        log_file.write(f"Squats completed: {squat_reps}\n")
    elif current_exercise == "deadlift":
        log_file.write(f"Deadlifts completed: {deadlift_reps}\n")
    elif current_exercise == "bench press":
        log_file.write(f"Bench press completed: {bench_reps}\n")
    log_file.flush()
    speak(f"{current_exercise} workout paused. Returning to workout menu.")
    current_mode = MODE_START_WORKOUT
    current_exercise = None
    speak("Choose another exercise or say 'stop workout' to end.")

def stop_workout():
    global counting_active
    counting_active = False
    stop_event.set()
    speak("Workout stopped. Reps completed:")
    speak(f"Squats: {squat_reps}, Deadlifts: {deadlift_reps}, Bench press: {bench_reps}")
    log_file.write(f"FINAL SUMMARY: Squats: {squat_reps}, Deadlifts: {deadlift_reps}, Bench Press: {bench_reps}\n")
    log_file.flush()
    speak("Good job! Ending session.")
    log_file.close()
    sys.exit(0)

def process_transcription(text):
    global current_mode, current_exercise
    text = text.lower().strip()
    log(f"[DEBUG] Recognized text: {text}")
    if current_mode == MODE_HOME:
        if "start workout" in text:
            choose_exercise()
        else:
            speak("Say 'start workout' to begin your session.")
    elif current_mode == MODE_START_WORKOUT:
        if "squat" in text:
            start_exercise("squat")
        elif "deadlift" in text:
            start_exercise("deadlift")
        elif "bench" in text:
            start_exercise("bench press")
        elif "stop workout" in text:
            stop_workout()
        else:
            speak("Please choose an exercise: squat, deadlift, or bench press. Or say 'stop workout' to end.")
    elif current_mode == MODE_ACTIVE_WORKOUT:
        if "stop this exercise" in text or "stop" in text:
            pause_exercise()
        elif "squat" in text:
            start_exercise("squat")
        elif "deadlift" in text:
            start_exercise("deadlift")
        elif "bench" in text:
            start_exercise("bench press")
        elif "stop workout" in text:
            stop_workout()

recognizer = sr.Recognizer()
mics = sr.Microphone.list_microphone_names()
print("[SYSTEM] Available microphones:")
for i, name in enumerate(mics):
    print(f"{i}: {name}")

usb_mic_index = None
for i, name in enumerate(mics):
    if "USB" in name.upper():
        usb_mic_index = i
        break

if usb_mic_index is not None:
    mic = sr.Microphone(device_index=usb_mic_index)
else:
    mic = sr.Microphone()

with mic as source:
    recognizer.adjust_for_ambient_noise(source, duration=2)

speak("Hello! Welcome to EchoFit!")
speak("You can begin the session by saying 'start workout' ")

while True:
    try:
        with mic as source:
            print("[SYSTEM] Listening...")
            audio = recognizer.listen(source, phrase_time_limit=5)
        text = recognizer.recognize_google(audio)
        process_transcription(text)
    except sr.UnknownValueError:
        continue
    except sr.RequestError as e:
        speak(f"Could not request results; {e}")
    except KeyboardInterrupt:
        speak("Exiting EchoFit")
        break

