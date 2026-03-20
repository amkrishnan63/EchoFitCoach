# EchoFit Desktop Application

## What this folder does
This folder contains the desktop side of EchoFit Coach. It runs the camera and pose model, extracts body keypoints, connects to the Raspberry Pi over TCP, and displays the live PySide6 user interface showing workout state, rep counts, and form feedback.

## Where this code came from
Most of this desktop integration appears to be team-written for EchoFit Coach. It uses open-source tools including Ultralytics YOLO for pose estimation, OpenCV for camera access, and PySide6 for the graphical interface.

## Design decisions
The desktop side was split into focused files: `cv_worker.py` handles camera/model inference, `cv_keypoints.py` converts raw pose output into the smaller keypoint dictionary used by the project, `pi_client.py` manages JSON/TCP communication, and `ui_main.py` manages the interface and set history. This separation keeps the GUI, networking, and CV logic from being too tightly coupled.

Another important design choice was warming up the camera and YOLO model before marking the desktop as ready. That prevents the Pi from starting voice control before the camera pipeline can actually deliver stable frames.

## Known issues / bugs
The desktop app still depends on a local model file and working camera access, so setup can break if file paths, permissions, or packaging details change. The CV pipeline currently extracts a limited set of right-side keypoints, which can reduce robustness if the user turns the wrong way or keypoints are occluded. Performance may also vary a lot across computers.

## Future improvements
Future versions could add better camera selection, more detailed error handling in the UI, model confidence filtering, left/right side support, automatic reconnect logic, packaged configuration files, and broader exercise coverage.
