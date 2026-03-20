# EchoFit Pi Bundle

This folder contains the Raspberry Pi side of EchoFit Coach. The main runtime entry point is `pi_main.py`, which starts the TCP server, waits for the desktop CV system to become ready, and then launches the voice-controlled workout flow.

README files have been added to the main source subfolders so each section explains:
- what the code in that folder does,
- where the code or ideas came from,
- major design decisions,
- possible bugs or limitations, and
- future improvements.

See the README files inside `assets/`, `models/`, `pi/`, `pi/analysis/`, `pi/audio/`, `pi/cv/`, `pi/imu/`, `pi/led/`, and `pi/net/`.
