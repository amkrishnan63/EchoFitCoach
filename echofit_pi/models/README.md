# Models Folder

## What this folder does
This folder stores external model files used by the Pi software. In this project it contains the Vosk speech-recognition model used for wake-word and command recognition.

## Where this came from
The speech model is not team-written code. It comes from the Vosk ecosystem and is included here so the Pi can run offline speech recognition without depending on an internet connection.

## Design decisions
We kept model files in their own folder because they are large, change less often than code, and should be easy to swap out. Using an offline model was an important decision because the product needed to work in real time during exercise without cloud latency.

## Known issues / bugs
Model files take up space and can make setup slower. Recognition accuracy can still drop with background noise, speaker distance, or uncommon pronunciations. If the model path changes, the speech module will fail at startup.

## Future improvements
A future version could use a larger or better-tuned model, add exercise-specific custom vocabularies, or support dynamic model selection depending on the device's available resources.
