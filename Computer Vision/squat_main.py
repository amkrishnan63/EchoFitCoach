import socket
import time
import cv2
import numpy as np
from ultralytics import YOLO

from squat_analyzer import SquatAnalyzer

# ---- AUDIO ADDITION ----
import pygame
pygame.mixer.init()

# Load sound files (must be in same directory)
try:
    good_rep_sound = pygame.mixer.Sound("good_rep.wav")
except:
    good_rep_sound = None
    print("[audio] WARNING: good_rep.wav not found")

try:
    bad_rep_sound = pygame.mixer.Sound("bad_rep.wav")
except:
    bad_rep_sound = None
    print("[audio] WARNING: bad_rep.wav not found")

# ---------- YOLO model (loaded once) ----------

MODEL_PATH = "yolov8n-pose.pt"  # must be present on the Pi or auto-download
print("[squat_main] Loading YOLOv8n-pose model...")
model = YOLO(MODEL_PATH)
print("[squat_main] YOLO model loaded.")


# ---------- Network helpers ----------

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


def recv_exact(sock, n_bytes):
    """Receive exactly n_bytes from the socket, or None on EOF."""
    data = bytearray()
    while len(data) < n_bytes:
        chunk = sock.recv(n_bytes - len(data))
        if not chunk:
            return None
        data.extend(chunk)
    return bytes(data)


def recv_frame(sock):
    """
    Receive one JPEG frame from the desktop.

    Protocol:
        FRAME <num_bytes>\n
        <num_bytes> raw JPEG data
    Returns:
        frame (H x W x 3 BGR) or None on EOF or decode error.
    """
    header = recv_line(sock)
    if header is None:
        return None

    header = header.strip()
    if not header.startswith("FRAME "):
        # Protocol error or keepalive — just bail out
        print(f"[squat_main] Invalid frame header: {header!r}")
        return None

    try:
        size_str = header.split()[1]
        num_bytes = int(size_str)
    except (IndexError, ValueError):
        print(f"[squat_main] Could not parse frame size from: {header!r}")
        return None

    jpeg_data = recv_exact(sock, num_bytes)
    if jpeg_data is None:
        return None

    # Decode JPEG to image
    arr = np.frombuffer(jpeg_data, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        print("[squat_main] Failed to decode JPEG frame.")
        return None

    return frame


def send_metrics(sock, status):
    """
    Send squat metrics back to the desktop as a single line.

    Expected `status` from SquatAnalyzer.get_status():
        {
            "phase": str,
            "correct_rep_count": int,
            "total_rep_count": int,
            "last_rep_feedback": {
                "depth_ok": bool,
                "torso_ok": bool,
                "knee_forward_warning": bool
            } or None
        }
    """
    if status is None:
        line = "METRICS total=0 correct=0 depth_ok=NA knee_warn=NA phase=NO_PERSON\n"
        sock.sendall(line.encode("utf-8"))
        return

    total = status.get("total_rep_count", 0)
    correct = status.get("correct_rep_count", 0)
    phase = status.get("phase", "UNKNOWN")

    fb = status.get("last_rep_feedback") or {}
    depth_ok = fb.get("depth_ok", False)
    knee_warn = fb.get("knee_forward_warning", False)

    # Encode booleans as 0/1 so parsing is easy on desktop
    depth_flag = 1 if depth_ok else 0
    knee_flag = 1 if knee_warn else 0

    line = (
        f"METRICS total={total} "
        f"correct={correct} "
        f"depth_ok={depth_flag} "
        f"knee_warn={knee_flag} "
        f"phase={phase}\n"
    )
    sock.sendall(line.encode("utf-8"))


# ---------- YOLO keypoint helper ----------

def extract_keypoints(result):
    """
    Extract right-side squat keypoints from YOLO Pose.
    Returns dictionary of pixel coordinates or None.

    Uses COCO keypoint indices:
      6: right shoulder
     12: right hip
     14: right knee
     16: right ankle
    """
    if result.keypoints is None or len(result.keypoints) == 0:
        return None

    kps = result.keypoints[0].xy[0]  # shape: (17, 2)
    # Guard in case YOLO returns fewer keypoints than expected
    if kps.shape[0] < 17:
        return None

    return {
        "shoulder": tuple(kps[6]),
        "hip":      tuple(kps[12]),
        "knee":     tuple(kps[14]),
        "ankle":    tuple(kps[16]),
    }


# ---------- Public entry point for pi_main.py ----------

def run_squat_session(conn: socket.socket):
    """
    Handles one full squat session over the given TCP connection.

    - Receives frames from desktop.
    - Runs YOLOv8n-pose on Pi.
    - Updates SquatAnalyzer.
    - Sends back metrics every frame.
    """
    print("[squat_main] Starting squat session.")
    analyzer = SquatAnalyzer()
    last_rep_count = 0
    try:
        while True:
            frame = recv_frame(conn)
            if frame is None:
                print("[squat_main] No more frames (client closed?). Ending session.")
                break

            h, w = frame.shape[:2]

            # Run YOLO Pose
            results = model(frame, verbose=False)
            keypoints = extract_keypoints(results[0])

            status = None
            if keypoints:
                analyzer.update_custom(
                    keypoints,
                    image_width=w,
                    image_height=h,
                    timestamp_s=time.time()
                )
                status = analyzer.get_status()
            # ---- AUDIO ADDITION (REP FEEDBACK) ----
            if status:
                rep_count = status["total_rep_count"]
                fb = status["last_rep_feedback"]

                if rep_count > last_rep_count:
                    # Rep completed
                    if fb:
                        depth_ok = fb["depth_ok"]
                        knee_warn = fb["knee_forward_warning"]

                        # Good rep
                        if depth_ok and not knee_warn:
                            if good_rep_sound:
                                good_rep_sound.play()
                        else:
                            if bad_rep_sound:
                                bad_rep_sound.play()

                    last_rep_count = rep_count
            # Send metrics back to desktop
            send_metrics(conn, status)

    except Exception as e:
        print(f"[squat_main] Error during squat session: {e}")
    finally:
        print("[squat_main] Squat session ended.")
