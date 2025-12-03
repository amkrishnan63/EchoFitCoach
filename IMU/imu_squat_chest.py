# #!/usr/bin/env python3
# """
# BerryIMU chest-mounted squat analyzer for EchoFit (TCP version):

# - Runs as a TCP server on the Raspberry Pi
# - Desktop client connects via a single socket on port 5000
# - Client sends:
#     {"cmd": "start_rep", "rep_id": N}
#     {"cmd": "end_rep", "rep_id": N}
# - Server:
#     * reads BerryIMU continuously
#     * tracks chest pitch + tempo during active rep
#     * replies with:
#       {"type": "imu_result", ...}
# """

# import socket
# import threading
# import time
# import math
# import json
# import IMU

# # ----------------------
# # CONFIG
# # ----------------------

# HOST = "192.168.1.132"          # listen on all interfaces on the Pi
# PORT = 5000        # you chose this
# SAMPLE_RATE = 50.0
# DT = 1.0 / SAMPLE_RATE

# G_GAIN = 0.070
# RAD_TO_DEG = 180.0 / math.pi
# ALPHA = 0.95

# # Gyro thresholds for tempo (deg/s)
# ECC_THR = -8       # going down
# CON_THR = 8        # going up
# PAUSE_THR = 3      # near still

# # ----------------------
# # IMU helper functions
# # ----------------------

# def init_imu():
#     IMU.detectIMU()
#     IMU.initIMU()

# def read_imu():
#     ax = IMU.readACCx()
#     ay = IMU.readACCy()
#     az = IMU.readACCz()

#     gx = IMU.readGYRx() * G_GAIN
#     gy = IMU.readGYRy() * G_GAIN
#     gz = IMU.readGYRz() * G_GAIN

#     return ax, ay, az, gx, gy, gz

# def accel_pitch(ax, ay, az):
#     eps = 1e-9
#     return math.atan2(-ax, math.sqrt(ay*ay + az*az) + eps) * RAD_TO_DEG

# def complementary_filter(prev_pitch, gyro_rate, acc_pitch, dt):
#     gyro_prediction = prev_pitch + gyro_rate * dt
#     return ALPHA * gyro_prediction + (1 - ALPHA) * acc_pitch

# # ----------------------
# # Per-rep IMU analysis
# # ----------------------

# class SquatIMURep:
#     def __init__(self, rep_id):
#         self.rep_id = rep_id
#         self.start_time = time.time()

#         self.min_pitch = 999.0
#         self.max_pitch = -999.0

#         self.phases = {
#             "eccentric": 0.0,
#             "pause": 0.0,
#             "concentric": 0.0
#         }

#         self.current_phase = "pause"
#         self.phase_start_time = time.time()

#     def update(self, pitch, pitch_vel):
#         now = time.time()

#         # Track back angle extremes
#         self.min_pitch = min(self.min_pitch, pitch)
#         self.max_pitch = max(self.max_pitch, pitch)

#         # Decide current phase based on gyro
#         if pitch_vel < ECC_THR:
#             phase = "eccentric"
#         elif pitch_vel > CON_THR:
#             phase = "concentric"
#         elif abs(pitch_vel) < PAUSE_THR:
#             phase = "pause"
#         else:
#             phase = self.current_phase  # stay in previous phase

#         # If phase changed, account for time spent
#         if phase != self.current_phase:
#             self.phases[self.current_phase] += now - self.phase_start_time
#             self.phase_start_time = now
#             self.current_phase = phase

#     def finalize(self):
#         now = time.time()
#         self.phases[self.current_phase] += now - self.phase_start_time

#         return {
#             "rep_id": self.rep_id,
#             "back_angle_min": self.min_pitch,
#             "back_angle_max": self.max_pitch,
#             "tempo": self.phases
#         }

# # ----------------------
# # Global state
# # ----------------------

# current_rep = None
# rep_lock = threading.Lock()
# running = True
# pitch = 0.0

# # ----------------------
# # IMU sampling loop
# # ----------------------

# def imu_loop():
#     global pitch, current_rep, running

#     print("[IMU] Initializing IMU...")
#     init_imu()

#     # Initial pitch estimate
#     ax, ay, az, gx, gy, gz = read_imu()
#     pitch = accel_pitch(ax, ay, az)
#     last_time = time.time()

#     print("[IMU] IMU loop running...")

#     while running:
#         now = time.time()
#         dt = now - last_time
#         last_time = now

#         ax, ay, az, gx, gy, gz = read_imu()
#         acc_p = accel_pitch(ax, ay, az)

#         # Chest-mounted: Y gyro is forward/back rotation
#         pitch_vel = gy

#         pitch = complementary_filter(pitch, pitch_vel, acc_p, dt)

#         # Update rep if active
#         with rep_lock:
#             rep = current_rep

#         if rep is not None:
#             rep.update(pitch, pitch_vel)

#         # Maintain approx sample rate
#         sleep_time = DT - (time.time() - now)
#         if sleep_time > 0:
#             time.sleep(sleep_time)

#     print("[IMU] IMU loop stopped.")

# # ----------------------
# # TCP server / client handler
# # ----------------------

# def handle_client(conn, addr):
#     """
#     Handles a single desktop client over one TCP socket.
#     Protocol: newline-delimited JSON.
#     """
#     global current_rep, running

#     print(f"[TCP] Client connected from {addr}")

#     buffer = ""

#     try:
#         while True:
#             data = conn.recv(1024)
#             if not data:
#                 print("[TCP] Client disconnected.")
#                 break

#             buffer += data.decode()
#             while "\n" in buffer:
#                 line, buffer = buffer.split("\n", 1)
#                 line = line.strip()
#                 if not line:
#                     continue

#                 try:
#                     msg = json.loads(line)
#                 except json.JSONDecodeError:
#                     print(f"[TCP] Bad JSON: {line}")
#                     continue

#                 cmd = msg.get("cmd")
#                 rep_id = msg.get("rep_id")

#                 if cmd == "start_rep":
#                     with rep_lock:
#                         current_rep = SquatIMURep(rep_id)
#                     print(f"[TCP] start_rep received for rep_id={rep_id}")

#                 elif cmd == "end_rep":
#                     print(f"[TCP] end_rep received for rep_id={rep_id}")
#                     with rep_lock:
#                         if current_rep is not None:
#                             results = current_rep.finalize()
#                             current_rep = None
#                         else:
#                             results = {"error": "no_active_rep"}

#                     # Wrap results to tag as IMU result
#                     payload = {
#                         "type": "imu_result",
#                         **results
#                     }
#                     conn.sendall((json.dumps(payload) + "\n").encode())

#                 elif cmd == "shutdown":
#                     print("[TCP] shutdown command received.")
#                     running = False
#                     return

#                 else:
#                     print(f"[TCP] Unknown cmd: {cmd}")

#     finally:
#         conn.close()
#         print("[TCP] Connection closed.")

# def tcp_server_loop():
#     """
#     Accept a single client connection and handle it.
#     You can restart the script if the client disconnects.
#     """
#     with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
#         s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
#         s.bind((HOST, PORT))
#         s.listen(1)
#         print(f"[TCP] Listening on port {PORT} (Pi server)...")

#         conn, addr = s.accept()
#         handle_client(conn, addr)

# # ----------------------
# # Main
# # ----------------------

# def main():
#     global running

#     # Start IMU loop in background
#     imu_thread = threading.Thread(target=imu_loop, daemon=True)
#     imu_thread.start()

#     # Start TCP server (blocks until client disconnects)
#     try:
#         tcp_server_loop()
#     finally:
#         running = False
#         imu_thread.join(timeout=1.0)
#         print("[MAIN] Server exiting.")

# if __name__ == "__main__":
#     main()




#!/usr/bin/env python3
"""
IMU squat classifier for chest-mounted BerryIMU v3.

- Runs on the Raspberry Pi
- Uses I2C BerryIMU (IMU.py in same folder)
- Exposes a TCP server on port 5000
- Desktop connects and sends:
    {"cmd": "start_rep", "rep_id": N}
    {"cmd": "end_rep", "rep_id": N}
- Pi responds after end_rep with one JSON line:
    {
      "type": "imu_result",
      "rep_id": N,
      "back_angle_min": ...,
      "back_angle_max": ...,
      "forward_lean_max": ...,
      "tempo": {"eccentric": ..., "pause": ..., "concentric": ...},
      "rounding": true/false,
      "hyperextension": true/false,
      "stability_score": 0..1,
      "rating": "good" | "ok" | "bad"
    }

IMU orientation assumption (chest mount):
- Board flat on chest
- GPIO header pointing up toward chin
- Qwiic cable pointing down
- Forward lean increases pitch (more positive angle)
"""

import socket
import threading
import time
import math
import json
import IMU

# ======================= IMU & FILTER SETTINGS =======================

SAMPLE_RATE = 50.0        # Hz
DT = 1.0 / SAMPLE_RATE

# Gyro gain: convert raw gyro to deg/s (from BerryIMU examples)
G_GAIN = 0.070
RAD_TO_DEG = 180.0 / math.pi

# Complementary filter blend factor (0..1). Higher = trust gyro more.
ALPHA = 0.98

# Phase thresholds (deg/s) for detecting squat phases
ECC_THR = -8.0    # negative pitch rate (going down)
CON_THR = 8.0     # positive pitch rate (going up)
PAUSE_THR = 3.0   # near zero

# Back angle thresholds (relative to neutral)
MAX_FORWARD_SAFE = 70.0    # too far forward -> rounding
MAX_BACKWARD_SAFE = -15.0  # leaning back too far -> hyperextension

# Stability parameters
STABILITY_WINDOW = 0.2     # seconds window for local variance (not used heavily)
STABILITY_VAR_SCALE = 200.0   # larger -> more forgiving

# Tempo "good" ranges (seconds)
ECC_MIN, ECC_MAX = 1.0, 3.0
CON_MIN, CON_MAX = 1.0, 3.0
PAUSE_MAX = 1.5

# ======================= GLOBAL STATE =======================

current_pitch = 0.0  # smoothed torso pitch (deg)
current_roll = 0.0   # not used yet, but could be
running = True
lock = threading.Lock()
current_rep = None   # instance of IMURep or None

# ======================= IMU LOW-LEVEL HELPERS =======================


def init_imu():
    """
    Initialize the BerryIMU via IMU.py
    (We already forced IMU.py to use I2C, not SPI).
    """
    print("[IMU] Initializing IMU...")
    IMU.detectIMU()
    IMU.initIMU()
    print("[IMU] IMU detected and initialized.")


def read_imu():
    """
    Read raw accelerometer and gyro from IMU.
    Returns: (ax, ay, az, gx_deg_s, gy_deg_s, gz_deg_s)
    """
    ax = IMU.readACCx()
    ay = IMU.readACCy()
    az = IMU.readACCz()

    gx = IMU.readGYRx() * G_GAIN
    gy = IMU.readGYRy() * G_GAIN
    gz = IMU.readGYRz() * G_GAIN

    return ax, ay, az, gx, gy, gz


def accel_pitch_roll(ax, ay, az):
    """
    Compute pitch and roll from accelerometer (deg).
    Chest-mounted IMU, pitch is forward/back lean.
    """
    eps = 1e-9
    pitch = math.atan2(-ax, math.sqrt(ay * ay + az * az) + eps) * RAD_TO_DEG
    roll = math.atan2(ay, (az if az != 0 else eps)) * RAD_TO_DEG
    return pitch, roll


def complementary_update(prev_pitch, prev_roll, gx, gy, ax, ay, az, dt):
    """
    Complementary filter combining gyro integration and accel tilt.
    gx, gy are in deg/s; ax, ay, az raw accel.
    """
    acc_pitch, acc_roll = accel_pitch_roll(ax, ay, az)

    # integrate gyro
    gyro_pitch = prev_pitch + gy * dt   # gy rotates in sagittal plane
    gyro_roll = prev_roll + gx * dt

    # blend
    pitch = ALPHA * gyro_pitch + (1 - ALPHA) * acc_pitch
    roll = ALPHA * gyro_roll + (1 - ALPHA) * acc_roll

    return pitch, roll

# ======================= REP CLASSIFIER =======================


class IMURep:
    """
    Tracks one rep's torso kinematics and tempo.
    """

    def __init__(self, rep_id, baseline_pitch, start_time):
        self.rep_id = rep_id
        self.baseline_pitch = baseline_pitch
        self.start_time = start_time

        self.min_pitch = 999.0
        self.max_pitch = -999.0

        self.current_phase = "pause"
        self.phase_start = start_time
        self.phases = {"eccentric": 0.0, "pause": 0.0, "concentric": 0.0}

        # store deviations from baseline to compute stability etc.
        self.dev_samples = []

    def update(self, pitch, pitch_rate, t_now):
        """
        Update this rep with current pitch (deg) and pitch_rate (deg/s).
        """
        # update angle stats
        self.min_pitch = min(self.min_pitch, pitch)
        self.max_pitch = max(self.max_pitch, pitch)

        dev = pitch - self.baseline_pitch
        self.dev_samples.append(dev)

        # determine phase based on pitch rate
        if pitch_rate < ECC_THR:
            phase = "eccentric"
        elif pitch_rate > CON_THR:
            phase = "concentric"
        elif abs(pitch_rate) < PAUSE_THR:
            phase = "pause"
        else:
            # keep current phase to avoid flicker
            phase = self.current_phase

        # accumulate phase durations
        if phase != self.current_phase:
            self.phases[self.current_phase] += t_now - self.phase_start
            self.current_phase = phase
            self.phase_start = t_now

    def finalize(self):
        """
        Compute final metrics for this rep and return a rich result dict.
        """
        t_now = time.time()
        self.phases[self.current_phase] += t_now - self.phase_start

        ecc_t = self.phases["eccentric"]
        pause_t = self.phases["pause"]
        con_t = self.phases["concentric"]

        # angles
        forward_lean_max = self.max_pitch - self.baseline_pitch
        backward_lean_min = self.min_pitch - self.baseline_pitch

        # simple stability: variance of deviation
        if self.dev_samples:
            mean_dev = sum(self.dev_samples) / len(self.dev_samples)
            var = sum((d - mean_dev) ** 2 for d in self.dev_samples) / len(self.dev_samples)
        else:
            var = 0.0
        stability_score = 1.0 / (1.0 + var / STABILITY_VAR_SCALE)
        stability_score = max(0.0, min(1.0, stability_score))

        # rounding & hyperextension flags
        rounding = forward_lean_max > MAX_FORWARD_SAFE
        hyperext = backward_lean_min < MAX_BACKWARD_SAFE

        # tempo score
        tempo_good = (
            ECC_MIN <= ecc_t <= ECC_MAX
            and CON_MIN <= con_t <= CON_MAX
            and pause_t <= PAUSE_MAX
        )

        # rating heuristic
        if (not rounding and not hyperext and tempo_good and stability_score > 0.7):
            rating = "good"
        elif not rounding and not hyperext:
            rating = "ok"
        else:
            rating = "bad"

        return {
            "type": "imu_result",
            "rep_id": self.rep_id,
            "baseline_pitch": self.baseline_pitch,
            "back_angle_min": self.min_pitch,
            "back_angle_max": self.max_pitch,
            "forward_lean_max": forward_lean_max,
            "backward_lean_min": backward_lean_min,
            "tempo": {
                "eccentric": ecc_t,
                "pause": pause_t,
                "concentric": con_t,
            },
            "rounding": rounding,
            "hyperextension": hyperext,
            "stability_score": stability_score,
            "rating": rating,
        }

# ======================= IMU LOOP THREAD =======================


def imu_loop():
    """
    Background thread: continuously reads IMU and updates global pitch/roll
    and the current rep object if one is active.
    """
    global current_pitch, current_roll, running, current_rep

    init_imu()

    # initial read to seed filter
    ax, ay, az, gx, gy, gz = read_imu()
    current_pitch, current_roll = accel_pitch_roll(ax, ay, az)
    last_t = time.time()
    print("[IMU] IMU loop running...")

    while running:
        t0 = time.time()
        dt = t0 - last_t
        last_t = t0

        ax, ay, az, gx, gy, gz = read_imu()
        pitch, roll = complementary_update(
            current_pitch, current_roll, gx, gy, ax, ay, az, dt
        )

        pitch_rate = gy  # deg/s in sagittal plane

        current_pitch, current_roll = pitch, roll

        with lock:
            if current_rep is not None:
                current_rep.update(pitch, pitch_rate, t0)

        # maintain sample rate
        t_elapsed = time.time() - t0
        sleep_time = DT - t_elapsed
        if sleep_time > 0:
            time.sleep(sleep_time)

# ======================= TCP SERVER =======================


def handle_client(conn):
    """
    Handle commands from a single desktop client over TCP.
    """
    global current_rep, running

    buffer = ""
    try:
        while True:
            data = conn.recv(1024)
            if not data:
                break
            buffer += data.decode()

            while "\n" in buffer:
                line, buffer = buffer.split("\n", 1)
                line = line.strip()
                if not line:
                    continue

                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    print("[TCP] Bad JSON:", line)
                    continue

                cmd = msg.get("cmd")
                rep_id = msg.get("rep_id")

                if cmd == "start_rep":
                    with lock:
                        # snapshot current baseline pitch when rep starts
                        baseline = current_pitch
                        t0 = time.time()
                        current_rep = IMURep(rep_id, baseline, t0)
                        print(f"[TCP] start_rep {rep_id}, baseline={baseline:.2f}")

                elif cmd == "end_rep":
                    with lock:
                        if current_rep is not None:
                            result = current_rep.finalize()
                            print(f"[TCP] end_rep {rep_id}, sending result")
                            current_rep = None
                            conn.sendall((json.dumps(result) + "\n").encode())

                elif cmd == "shutdown":
                    print("[TCP] Shutdown command received.")
                    running = False
                    return

    finally:
        conn.close()
        print("[TCP] Client disconnected.")


def start_server(host="", port=5000):
    """
    Start IMU loop thread and TCP server.
    """
    global running

    imu_thread = threading.Thread(target=imu_loop, daemon=True)
    imu_thread.start()

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind((host, port))
    s.listen(1)
    print(f"[TCP] Listening on port {port} (Pi server)...")

    try:
        conn, addr = s.accept()
        print("[TCP] Client connected from", addr)
        handle_client(conn)
    finally:
        running = False
        imu_thread.join()
        s.close()
        print("[TCP] Server shut down.")


if __name__ == "__main__":
    start_server()