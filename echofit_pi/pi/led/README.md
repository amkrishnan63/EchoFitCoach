# LED Folder

## What this folder does
This folder controls the WS2812 LED ring used for visual feedback on the Raspberry Pi side of EchoFit Coach. The ring can display simple solid-color states that correspond to workout feedback, such as neutral, correct movement, or incorrect/danger states.

## Where this code came from
The code is a lightweight wrapper around the `rpi_ws281x` library. The wrapper logic appears to be project-specific, while the underlying hardware interface comes from the standard NeoPixel/WS2812 Raspberry Pi ecosystem.

## Design decisions
The wrapper is intentionally simple: it supports turning the whole ring on, off, or setting it to one solid RGB color. Another good design decision was making the LED code fail safely if the LED library is missing, so the rest of the application can still run without crashing on non-Pi systems.

## Known issues / bugs
The LED behavior is currently basic and depends on correct hardware wiring and Pi-specific library support. Since the code mostly sets the whole ring to one color, it cannot yet show more detailed progress or segment-based feedback.

## Future improvements
Future versions could add animations, partial-ring indicators, brightness controls tied to battery usage, and more nuanced workout feedback such as countdowns, rep progress, or left/right balance cues.
