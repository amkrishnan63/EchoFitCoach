# Audio Folder

## What this folder does
This folder contains the voice interface for EchoFit Coach. `speech_in_vosk.py` handles offline speech recognition with a wake phrase followed by a limited command grammar, and `speech_out.py` handles text-to-speech feedback through the Pi's audio output.

## Where this code came from
The code here combines team-written project logic with open-source tools. Speech recognition is built on Vosk, while speech output uses eSpeak and ALSA command-line playback. The overall workflow was customized for this project so the system can guide the user hands-free during a workout.

## Design decisions
A key design decision was to use a grammar-restricted command set instead of open-ended speech recognition. That makes recognition more reliable for short workout commands like selecting an exercise, starting a set, or ending a set. Another important choice was muting listening during TTS playback to reduce the chance that the microphone hears the system's own voice.

## Known issues / bugs
The audio path is sensitive to microphone/speaker device selection and background noise. Since the grammar is intentionally limited, commands outside the expected phrases will not be recognized. There may also be occasional timing issues if playback finishes later than expected or if a USB audio adapter behaves differently on another setup.

## Future improvements
Future versions could support more natural language, configurable device selection, better echo cancellation, speaker-specific tuning, and clearer recovery messages when the microphone or sound output is unavailable.
