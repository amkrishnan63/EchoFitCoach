# Analysis Folder

## What this folder does
This folder contains the exercise-analysis logic for squat, deadlift, and sit-up. These files take in pose/keypoint information and determine movement phase, rep count, and exercise-specific quality checks such as squat depth, deadlift lockout, or sit-up completion.

## Where this code came from
This analysis logic appears to be custom code built for EchoFit Coach. The overall ideas come from exercise biomechanics and state-machine style rep tracking, but the exact thresholds and transitions were implemented for this project.

## Design decisions
The project uses one analyzer per exercise instead of a single universal analyzer. That decision makes the code easier to tune because each movement has different form rules and rep phases. The analyzers also smooth pose data over short windows to reduce noise from frame-to-frame keypoint jitter.

## Known issues / bugs
Since the logic mainly tracks one body side from pose estimation, occlusion or poor keypoint detection can cause false rep counts or missed transitions.

## Future improvements
Future work could add adaptive thresholds, confidence-based filtering, better handling for missing keypoints, and support for more exercises such as push-ups or lunges. A future version could also log raw metrics to help with tuning and debugging.
