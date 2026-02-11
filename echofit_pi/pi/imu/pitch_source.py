# pi/imu/pitch_source.py
from __future__ import annotations

import math
import threading
import time
from typing import Optional

# ---------- SMBus compatibility ----------
try:
    import smbus  # type: ignore
except ImportError:
    # Raspberry Pi OS standard
    from smbus2 import SMBus as _SMBus
    class smbus:
        SMBus = _SMBus

import IMU  # your provided BerryIMU I2C implementation

# ---------- Filter constants ----------
G_GAIN = 0.00875
RAD_TO_DEG = 180.0 / math.pi
ALPHA = 0.98

# ---------- Thread state ----------
_lock = threading.RLock()
_thread: Optional[threading.Thread] = None
_running = False

_pitch_deg_raw: float = 0.0
_roll_deg_raw: float = 0.0

_last_pitch = 0.0
_last_roll = 0.0
_last_t = 0.0


def _force_lsm6dsl_config() -> None:
    """
    Force known-good LSM6DSL configuration.
    Matches your previously working IMU scripts.
    """
    bus = smbus.SMBus(1)
    addr = 0x6A

    # CTRL3_C: BDU + auto-increment
    bus.write_byte_data(addr, 0x12, 0x44)

    # CTRL1_XL: accel 104 Hz, ±2g
    bus.write_byte_data(addr, 0x10, 0x40)

    # CTRL2_G: gyro 104 Hz, ±250 dps
    bus.write_byte_data(addr, 0x11, 0x40)


def init_pitch_source() -> None:
    """
    Safe to call multiple times.
    Starts IMU thread if not running.
    """
    global _running, _thread, _last_t, _last_pitch, _last_roll

    with _lock:
        if _running:
            return

        IMU.detectIMU()
        IMU.initIMU()
        _force_lsm6dsl_config()

        # Seed filter
        ax, ay, az, gx, gy, gz = _read_imu()
        p, r = _accel_pitch_roll(ax, ay, az)

        _last_pitch = p
        _last_roll = r
        _last_t = time.time()

        _running = True
        _thread = threading.Thread(target=_loop, daemon=True)
        _thread.start()


def stop_pitch_source() -> None:
    global _running
    with _lock:
        _running = False


def read_pitch_deg_raw() -> float:
    """
    Returns RAW pitch in degrees.

    VERIFIED:
      - forward lean => pitch becomes MORE NEGATIVE
    Sign correction is applied later in imu_danger_tracker.
    """
    init_pitch_source()
    with _lock:
        return float(_pitch_deg_raw)
        
def read_roll_deg_raw() -> float:
    """Returns RAW roll in degrees (same sign as computed in _accel_pitch_roll)."""
    init_pitch_source()
    with _lock:
        return float(_roll_deg_raw)



# ---------- IMU math ----------

def _read_imu():
    ax = IMU.readACCx()
    ay = IMU.readACCy()
    az = IMU.readACCz()

    gx = IMU.readGYRx() * G_GAIN
    gy = IMU.readGYRy() * G_GAIN
    gz = IMU.readGYRz() * G_GAIN

    return ax, ay, az, gx, gy, gz


def _accel_pitch_roll(ax, ay, az):
    """
    Axis mapping (matches your working scripts):
      X = vertical
      Y = left/right
      Z = forward/back (chest)
    """
    eps = 1e-9
    pitch = math.atan2(az, ax if abs(ax) > eps else eps) * RAD_TO_DEG
    roll = math.atan2(ay, ax if abs(ax) > eps else eps) * RAD_TO_DEG
    return pitch, roll


def _complementary(prev_pitch, prev_roll, gx, gy, gz, ax, ay, az, dt):
    acc_pitch, acc_roll = _accel_pitch_roll(ax, ay, az)

    gyro_pitch = prev_pitch + gy * dt
    gyro_roll = prev_roll + gz * dt

    pitch = ALPHA * gyro_pitch + (1.0 - ALPHA) * acc_pitch
    roll = ALPHA * gyro_roll + (1.0 - ALPHA) * acc_roll
    return pitch, roll


def _loop():
    global _pitch_deg_raw, _roll_deg_raw, _last_pitch, _last_roll, _last_t

    while True:
        with _lock:
            if not _running:
                break

        now = time.time()
        dt = now - _last_t
        if dt <= 0:
            dt = 0.01
        _last_t = now

        ax, ay, az, gx, gy, gz = _read_imu()
        pitch, roll = _complementary(
            _last_pitch, _last_roll, gx, gy, gz, ax, ay, az, dt
        )

        _last_pitch = pitch
        _last_roll = roll

        with _lock:
            _pitch_deg_raw = pitch
            _roll_deg_raw = roll

        time.sleep(0.01)  # ~100 Hz
