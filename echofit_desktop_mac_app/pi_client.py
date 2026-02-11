import json
import socket
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, Optional

from PySide6.QtCore import QObject, Signal


def now_ts() -> float:
    return time.time()


@dataclass
class PiMessage:
    type: str
    ts: float
    source: str
    payload: Dict[str, Any]


class PiClient(QObject):
    connected = Signal()
    disconnected = Signal(str)
    message = Signal(object)   # PiMessage
    error = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._sock: Optional[socket.socket] = None
        self._sock_lock = threading.Lock()
        self._stop = threading.Event()
        self._rx_thread: Optional[threading.Thread] = None

    def is_connected(self) -> bool:
        return self._sock is not None

    def connect_to_pi(self, host: str, port: int) -> None:
        self.disconnect_from_pi()

        self._stop.clear()
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(4.0)
            sock.connect((host, port))
            sock.settimeout(None)
            with self._sock_lock:
                self._sock = sock
        except Exception as e:
            with self._sock_lock:
                self._sock = None
            self.error.emit(f"Connect failed: {e}")
            return

        self._rx_thread = threading.Thread(target=self._rx_loop, daemon=True)
        self._rx_thread.start()

        self.send("DESKTOP_UI_HELLO", {"client": "echofit_ui", "version": "m2"})
        self.connected.emit()

    def disconnect_from_pi(self) -> None:
        self._stop.set()
        with self._sock_lock:
            sock = self._sock
            self._sock = None

        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                sock.close()
            except Exception:
                pass

    def send(self, msg_type: str, payload: Optional[Dict[str, Any]] = None) -> None:
        with self._sock_lock:
            sock = self._sock
        if sock is None:
            return

        msg = {
            "type": msg_type,
            "ts": now_ts(),
            "source": "desktop",
            "payload": payload or {},
        }
        try:
            sock.sendall((json.dumps(msg) + "\n").encode("utf-8"))
        except Exception as e:
            self.error.emit(f"Send failed: {e}")
            self.disconnect_from_pi()
            self.disconnected.emit("send_failed")

    def _rx_loop(self) -> None:
        with self._sock_lock:
            sock = self._sock
        if sock is None:
            return

        try:
            f = sock.makefile("r", encoding="utf-8", newline="\n")
        except Exception as e:
            self.error.emit(f"Socket makefile failed: {e}")
            self.disconnect_from_pi()
            self.disconnected.emit("rx_init_failed")
            return

        while not self._stop.is_set():
            try:
                line = f.readline()
            except Exception as e:
                self.error.emit(f"Read failed: {e}")
                break

            if not line:
                break

            line = line.strip()
            if not line:
                continue

            try:
                raw = json.loads(line)
            except Exception:
                self.error.emit(f"Bad JSON from Pi: {line[:120]}")
                continue

            mtype = str(raw.get("type", "UNKNOWN"))
            ts = float(raw.get("ts", now_ts()))
            source = str(raw.get("source", "pi"))
            payload = raw.get("payload") or {}
            if not isinstance(payload, dict):
                payload = {"_payload": payload}

            self.message.emit(PiMessage(type=mtype, ts=ts, source=source, payload=payload))

        self.disconnect_from_pi()
        self.disconnected.emit("connection_closed")
