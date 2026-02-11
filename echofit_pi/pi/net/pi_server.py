# pi/net/pi_server.py
from __future__ import annotations

import json
import socket
import threading
import traceback
from typing import Callable, Optional


class PiServer:
    """
    JSONL TCP server for EchoFit.

    Expected by pi_main.py:
      PiServer(
        host=...,
        port=...,
        on_message=fn(msg),
        on_connect=fn(),
        on_disconnect=fn()
      )
    """

    def __init__(
        self,
        host: str,
        port: int,
        on_message: Callable[[dict], None],
        on_connect: Optional[Callable[[], None]] = None,
        on_disconnect: Optional[Callable[[], None]] = None,
    ):
        self.host = host
        self.port = port
        self.on_message = on_message
        self.on_connect = on_connect
        self.on_disconnect = on_disconnect

        self._server_sock: Optional[socket.socket] = None
        self._client_sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = False

    # ----------------------------
    # Public API
    # ----------------------------

    def start(self):
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        print(f"[pi_server] Listening on {self.host}:{self.port}")

    def stop(self):
        self._stop = True
        try:
            if self._client_sock:
                self._client_sock.close()
        except Exception:
            pass
        try:
            if self._server_sock:
                self._server_sock.close()
        except Exception:
            pass

    def send(self, msg: dict):
        """
        Send JSON line to desktop.
        """
        if not self._client_sock:
            return
        try:
            line = (json.dumps(msg) + "\n").encode("utf-8")
            self._client_sock.sendall(line)
        except Exception:
            traceback.print_exc()

    # ----------------------------
    # Internal server loop
    # ----------------------------

    def _run(self):
        self._server_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._server_sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._server_sock.bind((self.host, self.port))
        self._server_sock.listen(1)

        while not self._stop:
            try:
                client_sock, addr = self._server_sock.accept()
                self._client_sock = client_sock
                print(f"[pi_server] Client connected: {addr}")

                # Notify orchestrator
                if self.on_connect:
                    try:
                        self.on_connect()
                    except Exception:
                        traceback.print_exc()

                buf = b""
                while not self._stop:
                    data = client_sock.recv(4096)
                    if not data:
                        break
                    buf += data
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            msg = json.loads(line.decode("utf-8"))
                            self.on_message(msg)
                        except Exception:
                            traceback.print_exc()

                print("[pi_server] Client disconnected")

            except Exception:
                traceback.print_exc()

            finally:
                try:
                    if self._client_sock:
                        self._client_sock.close()
                except Exception:
                    pass
                self._client_sock = None

                # Notify orchestrator
                if self.on_disconnect:
                    try:
                        self.on_disconnect()
                    except Exception:
                        traceback.print_exc()
