import socket
import cv2
import time

PI_HOST = "192.168.1.194"  # TODO: put your Pi's IP here
PI_PORT = 5001             # Must match pi_main.py


def recv_line(sock):
    """Receive a single \n-terminated UTF-8 line. Returns None on EOF."""
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        if not chunk:
            return None
        if chunk == b"\n":
            break
        buf.extend(chunk)
    return buf.decode("utf-8")


def parse_metrics(line: str):
    """
    Parse lines like:
      METRICS total=3 correct=2 depth_ok=1 knee_warn=0 phase=TOP
    into a dict.
    """
    line = line.strip()
    if not line.startswith("METRICS"):
        return {}

    parts = line.split()[1:]  # skip "METRICS"
    out = {}
    for p in parts:
        if "=" not in p:
            continue
        key, value = p.split("=", 1)
        out[key] = value
    return out


def print_metrics(metrics):
    if not metrics:
        return
    total = metrics.get("total", "?")
    correct = metrics.get("correct", "?")
    depth_ok = metrics.get("depth_ok", "?")
    knee_warn = metrics.get("knee_warn", "?")
    phase = metrics.get("phase", "?")

    depth_str = "OK" if depth_ok == "1" else "Not OK"
    knee_str = "Warning" if knee_warn == "1" else "OK"

    print(
        f"Phase: {phase:10s} | "
        f"Total reps: {total:3s} | "
        f"Correct reps: {correct:3s} | "
        f"Depth: {depth_str:7s} | "
        f"Knees: {knee_str}"
    )


def main():
    # 1) Connect to Pi
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((PI_HOST, PI_PORT))
    print(f"[desktop_client] Connected to {PI_HOST}:{PI_PORT}")

    try:
        # 2) Receive exercise menu from Pi (e.g., "EXERCISES squat\n")
        line = recv_line(sock)
        if not line:
            print("[desktop_client] Server closed connection immediately.")
            return

        line = line.strip()
        if not line.startswith("EXERCISES"):
            print(f"[desktop_client] Unexpected menu line: {line!r}")
            return

        options = line.split()[1:]
        if not options:
            print("[desktop_client] No exercises offered by Pi.")
            return

        print("Available exercises:", ", ".join(options))
        default_ex = options[0]
        user_choice = input(f"Select exercise [{default_ex}]: ").strip() or default_ex

        # 3) Send chosen exercise back
        msg = f"EXERCISE {user_choice}\n"
        sock.sendall(msg.encode("utf-8"))

        # 4) Prompt user to start
        input("Press Enter to START the exercise (Ctrl+C to stop at any time)...")

        # 5) Open webcam
        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            print("[desktop_client] Could not open local webcam.")
            return

        print("[desktop_client] Streaming frames to Pi. Ctrl+C to stop.\n")

        try:
            while True:
                ret, frame = cap.read()
                if not ret:
                    print("[desktop_client] Failed to capture frame.")
                    break

                # Encode frame as JPEG
                ok, buf = cv2.imencode(".jpg", frame)
                if not ok:
                    continue
                data = buf.tobytes()

                # Send header + frame data
                header = f"FRAME {len(data)}\n".encode("utf-8")
                sock.sendall(header + data)
                
                time.sleep(0.15)
                
                # Read metrics back from Pi
                metrics_line = recv_line(sock)
                if not metrics_line:
                    print("[desktop_client] Pi closed connection.")
                    break

                metrics = parse_metrics(metrics_line)
                print_metrics(metrics)

        except KeyboardInterrupt:
            print("\n[desktop_client] Stopping on user request.")

        finally:
            cap.release()

    finally:
        sock.close()
        print("[desktop_client] Disconnected.")


if __name__ == "__main__":
    main()
