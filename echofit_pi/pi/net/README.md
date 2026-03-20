# Networking Folder

## What this folder does
This folder contains the Raspberry Pi networking code used to communicate with the desktop application. The main file, `pi_server.py`, runs a JSON-over-TCP server so the Pi can receive keypoint frames and send back connection status, workout state, and rep results.

## Where this code came from
This is a team-written socket code built specifically for the EchoFit Coach system architecture. It uses standard Python networking libraries and a simple custom JSONL message format.

## Design decisions
A major design decision was to use a lightweight TCP socket with one JSON message per line. This is easy to debug and works well for local network communication between the Pi hotspot and the desktop app. Keeping the server logic separate from the workout logic also makes the code easier to maintain.

## Known issues / bugs
The server currently looks like a single-client design and does not include advanced reconnect, authentication, or security features. Network interruptions can still affect the user experience if the client disconnects during a set.

## Future improvements
Future improvements could include stronger reconnect handling, message acknowledgments, timeouts and heartbeat checks, encrypted communication, and a more formal protocol definition for scaling beyond one client.
