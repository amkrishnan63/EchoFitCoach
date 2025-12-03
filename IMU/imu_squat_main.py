#!/usr/bin/env python3
"""
IMU squat classifier for chest-mounted BerryIMU v3.

Runs on Raspberry Pi using IMU.py (I2C) + forced correct LSM6DSL register config.
TCP server receives "start_rep" / "end_rep" commands and returns metrics.
"""

import socket
import threading
import time
import math
import json
import IMU
import smbus

# ======================= IMU & FILTER SETTINGS =======================

SAMPLE_RATE = 50.0
DT = 1.0 / SAMPLE_RATE

# Correct gyro gain for LSM6DSL in ±250 dps mode
G_GAIN = 0.00875       # dps/LSB
RAD_TO_DEG = 180.0 / math.pi

ALPHA = 0.98

ECC_THR = -8.0
CON_THR = 8.0
PAUSE_THR = 3.0

MAX_FORWARD_SAFE = 70.0
MAX_BACKWARD_SAFE = -15.0

STABILITY_VAR_SCALE = 200.0

ECC_MIN, ECC_MAX = 1.0, 3.0
CON_MIN, CON_MAX = 1.0, 3.0
PAUSE_MAX = 1.5

# ======================= GLOBAL STATE =======================

current_pitch = 0.0
current_roll = 0.0
running = True
lock = threading.Lock()
current_rep = None

# ======================= IMU INITIALIZATION =======================

def force_correct_lsm6dsl_config():
    """
    BerryIMU's IMU.py initializes the IMU but often leaves the LSM6DSL
    in the wrong ODR/range modes. We override with correct registers.
    """
    bus = smbus.SMBus(1)
    addr = 0x6A  # accelerometer + gyro address

    # CTRL3_C: BDU=1, IF_INC=1
    bus.write_byte_data(addr, 0x12, 0x44)

    # CTRL1_XL: Accelerometer = 104 Hz, ±2g
    bus.write_byte_data(addr, 0x10, 0x40)

    # CTRL2_G: Gyro = 104 Hz, ±250 dps
    bus.write_byte_data(addr, 0x11, 0x40)

    print("[IMU] Forced correct LSM6DSL I2C register config.")


def init_imu():
    print("[IMU] Initializing IMU via IMU.py...")
    IMU.detectIMU()
    IMU.initIMU()
    print("[IMU] IMU.py initialization complete.")

    force_correct_lsm6dsl_config()


def read_imu():
    """
    Raw reads using IMU.py but interpreted correctly with forced config.
    Returns accelerometer + gyroscope.
    """
    ax = IMU.readACCx()
    ay = IMU.readACCy()
    az = IMU.readACCz()

    gx = IMU.readGYRx() * G_GAIN
    gy = IMU.readGYRy() * G_GAIN
    gz = IMU.readGYRz() * G_GAIN

    return ax, ay, az, gx, gy, gz

# ======================= ORIENTATION HELPERS =======================

def accel_pitch_roll(ax, ay, az):
    eps = 1e-9
    pitch = math.atan2(-ax, math.sqrt(ay * ay + az * az) + eps) * RAD_TO_DEG
    roll = math.atan2(ay, (az if az != 0 else eps)) * RAD_TO_DEG
    return pitch, roll


def complementary_update(prev_pitch, prev_roll, gx, gy, ax, ay, az, dt):
    acc_pitch, acc_roll = accel_pitch_roll(ax, ay, az)

    gyro_pitch = prev_pitch + gy * dt
    gyro_roll = prev_roll + gx * dt

    pitch = ALPHA * gyro_pitch + (1 - ALPHA) * acc_pitch
    roll = ALPHA * gyro_roll + (1 - ALPHA) * acc_roll

    return pitch, roll

# ======================= REP CLASSIFIER =======================

class IMURep:
    def __init__(self, rep_id, baseline_pitch, start_time):
        self.rep_id = rep_id
        self.baseline_pitch = baseline_pitch
        self.start_time = start_time

        self.min_pitch = 999.0
        self.max_pitch = -999.0

        self.current_phase = "pause"
        self.phase_start = start_time
        self.phases = {"eccentric": 0.0, "pause": 0.0, "concentric": 0.0}

        self.dev_samples = []

    def update(self, pitch, pitch_rate, t_now):
        self.min_pitch = min(self.min_pitch, pitch)
        self.max_pitch = max(self.max_pitch, pitch)

        dev = pitch - self.baseline_pitch
        self.dev_samples.append(dev)

        if pitch_rate < ECC_THR:
            phase = "eccentric"
        elif pitch_rate > CON_THR:
            phase = "concentric"
        elif abs(pitch_rate) < PAUSE_THR:
            phase = "pause"
        else:
            phase = self.current_phase

        if phase != self.current_phase:
            self.phases[self.current_phase] += t_now - self.phase_start
            self.current_phase = phase
            self.phase_start = t_now

    def finalize(self):
        t_now = time.time()
        self.phases[self.current_phase] += t_now - self.phase_start

        ecc_t = self.phases["eccentric"]
        pause_t = self.phases["pause"]
        con_t = self.phases["concentric"]

        forward_lean_max = self.max_pitch - self.baseline_pitch
        backward_lean_min = self.min_pitch - self.baseline_pitch

        if self.dev_samples:
            mean_dev = sum(self.dev_samples) / len(self.dev_samples)
            var = sum((d - mean_dev) ** 2 for d in self.dev_samples) / len(self.dev_samples)
        else:
            var = 0.0

        stability_score = 1.0 / (1.0 + var / STABILITY_VAR_SCALE)
        stability_score = max(0.0, min(1.0, stability_score))

        rounding = forward_lean_max > MAX_FORWARD_SAFE
        hyperext = backward_lean_min < MAX_BACKWARD_SAFE

        tempo_good = (
            ECC_MIN <= ecc_t <= ECC_MAX
            and CON_MIN <= con_t <= CON_MAX
            and pause_t <= PAUSE_MAX
        )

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
    global current_pitch, current_roll, running, current_rep

    init_imu()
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
            current_pitch, current_roll,
            gx, gy,
            ax, ay, az,
            dt
        )

        pitch_rate = gy

        current_pitch, current_roll = pitch, roll

        with lock:
            if current_rep is not None:
                current_rep.update(pitch, pitch_rate, t0)

        t_elapsed = time.time() - t0
        sleep_time = DT - t_elapsed
        if sleep_time > 0:
            time.sleep(sleep_time)

# ======================= TCP SERVER =======================

def handle_client(conn):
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
                except:
                    print("[TCP] Bad JSON:", line)
                    continue

                cmd = msg.get("cmd")
                rep_id = msg.get("rep_id")

                if cmd == "start_rep":
                    with lock:
                        baseline = current_pitch
                        t0 = time.time()
                        current_rep = IMURep(rep_id, baseline, t0)
                        print(f"[TCP] start_rep {rep_id}, baseline={baseline:.2f}")

                elif cmd == "end_rep":
                    with lock:
                        if current_rep is not None:
                            result = current_rep.finalize()
                            current_rep = None
                            conn.sendall((json.dumps(result) + "\n").encode())

                elif cmd == "shutdown":
                    running = False
                    return

    finally:
        conn.close()
        print("[TCP] Client disconnected.")

def start_server(host="", port=5000):
    global running

    imu_thread = threading.Thread(target=imu_loop, daemon=True)
    imu_thread.start()

    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind((host, port))
    s.listen(1)
    print("[TCP] Listening on port", port)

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