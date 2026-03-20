# IMU Folder

## What this folder does
This folder handles inertial-sensor processing for EchoFit Coach. It reads the BerryIMU data, runs a complementary filter for pitch and roll, calibrates baselines at the start of a set, and produces exercise-related flags such as dangerous forward/backward lean, roll instability, and sit-up height completion.

## Where this code came from
Part of this folder is based on hardware-specific IMU code and common complementary-filter ideas. In particular, `pitch_source.py` depends on the provided `IMU.py` driver and BerryIMU-style sensor access. The higher-level trackers for danger detection and sit-up height appear to be team-written for this project.

## Design decisions
The main design choice was to separate low-level sensor reading from workout-specific interpretation. `pitch_source.py` is responsible for continuously reading filtered orientation values, while the tracker classes convert those values into workout rules. This makes it easier to reuse the same sensor stream for different exercises.

## Known issues / bugs
IMU behavior can drift if the strap shifts, the baseline is captured poorly, or the sensor is not mounted consistently. The thresholds are fixed, so they may not generalize perfectly across all users. Because the system depends on calibration at set start, a bad calibration moment can affect the whole set.

## Future improvements
Future work could add better calibration validation, user-specific threshold tuning, long-term drift compensation, more robust filtering, and support for additional IMUs on other body locations to improve full-body form analysis.
