# IMU.py
# BerryIMU / LSM6DSL I2C helper
# FIXED: smbus compatibility for Raspberry Pi + venv

from __future__ import annotations
import time
import math

# ---------- SMBus compatibility ----------
try:
    import smbus  # type: ignore
except ImportError:
    from smbus2 import SMBus as _SMBus
    class smbus:
        SMBus = _SMBus

# ---------- I2C ----------
bus = smbus.SMBus(1)

# LSM6DSL I2C address
LSM6DSL_ADDRESS = 0x6A

# ---------- Detection ----------
def detectIMU():
    try:
        who = bus.read_byte_data(LSM6DSL_ADDRESS, 0x0F)
        if who != 0x6A:
            print(f"[IMU] Unexpected WHO_AM_I: 0x{who:02X}")
        else:
            print("[IMU] LSM6DSL detected")
    except Exception as e:
        raise RuntimeError("IMU not detected on I2C") from e


# ---------- Initialization ----------
def initIMU():
    # CTRL3_C: BDU + auto increment
    bus.write_byte_data(LSM6DSL_ADDRESS, 0x12, 0x44)

    # CTRL1_XL: 104 Hz, ±2g
    bus.write_byte_data(LSM6DSL_ADDRESS, 0x10, 0x40)

    # CTRL2_G: 104 Hz, ±250 dps
    bus.write_byte_data(LSM6DSL_ADDRESS, 0x11, 0x40)

    time.sleep(0.1)


# ---------- Low-level reads ----------
def _read_word(addr):
    low = bus.read_byte_data(LSM6DSL_ADDRESS, addr)
    high = bus.read_byte_data(LSM6DSL_ADDRESS, addr + 1)
    val = (high << 8) | low
    if val >= 32768:
        val -= 65536
    return val


# ---------- Accelerometer ----------
def readACCx():
    return _read_word(0x28)

def readACCy():
    return _read_word(0x2A)

def readACCz():
    return _read_word(0x2C)


# ---------- Gyroscope ----------
def readGYRx():
    return _read_word(0x22)

def readGYRy():
    return _read_word(0x24)

def readGYRz():
    return _read_word(0x26)
