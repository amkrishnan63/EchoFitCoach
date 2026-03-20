# Pi Application Folder

## What this folder does
This is the main Raspberry Pi software package for EchoFit Coach. It contains the central control logic, networking code, exercise analysis modules, audio input/output, IMU processing, LED control, and supporting utilities. The Pi side acts as the workout controller: it listens for voice commands, receives pose/keypoint data from the desktop, combines that with IMU data, and sends workout results back to the UI.

## Where this code came from
Most of the integration code in this folder appears to be team-written specifically for EchoFit Coach. Some parts build on open-source tools and standard Python patterns, including Vosk for speech recognition, eSpeak/ALSA for speech output, and hardware libraries used on the Raspberry Pi.

## Design decisions
A major design choice here was to split the system into focused subfolders instead of placing everything in one file. Another important decision was using a central `orchestrator.py` state machine to coordinate workout selection, set control, feedback timing, and communication with the desktop. This keeps the workout flow consistent across squat, deadlift, and sit-up modes.

## Known issues / bugs
The Pi package still depends on several hardware- and path-specific settings, such as audio device names and sensor calibration behavior. Because multiple subsystems interact in real time, bugs can show up when one part lags behind another, especially during reconnects or when sensor data is noisy.

## Future improvements
This folder could be improved by adding stronger error logging, configuration files instead of hard-coded device settings, automated tests for the state machine, and cleaner abstractions for adding new exercises.
