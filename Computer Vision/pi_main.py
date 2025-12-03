import socket
from squat_main import run_squat_session

HOST = ""       # Listen on all interfaces
PORT = 5001     # Must match the desktop client


def recv_line(sock):
    """Receive a single \n-terminated UTF-8 line. Returns None on EOF."""
    buf = bytearray()
    while True:
        chunk = sock.recv(1)
        if not chunk:
            # Connection closed
            return None
        if chunk == b"\n":
            break
        buf.extend(chunk)
    return buf.decode("utf-8")


def handle_client(conn, addr):
    print(f"[pi_main] Client connected from {addr}")

    try:
        # 1) Send exercise menu (for now: only "squat")
        # Format: "EXERCISES <opt1> <opt2> ...\n"
        menu_line = "EXERCISES squat\n"
        conn.sendall(menu_line.encode("utf-8"))

        # 2) Wait for user choice from desktop
        # Expected format: "EXERCISE squat\n"
        line = recv_line(conn)
        if not line:
            print("[pi_main] Client disconnected before choosing exercise.")
            return

        parts = line.strip().split(maxsplit=1)
        if len(parts) != 2 or parts[0].upper() != "EXERCISE":
            print(f"[pi_main] Invalid exercise selection: {line!r}")
            conn.sendall(b"ERROR Invalid exercise selection\n")
            return

        exercise_name = parts[1].lower()
        print(f"[pi_main] Selected exercise: {exercise_name}")

        # 3) Route to the appropriate exercise handler
        if exercise_name == "squat":
            run_squat_session(conn)  # defined in squat_main.py
        else:
            msg = f"ERROR Unknown exercise '{exercise_name}'\n"
            conn.sendall(msg.encode("utf-8"))
            print("[pi_main] Unknown exercise, closing connection.")

    finally:
        conn.close()
        print(f"[pi_main] Client disconnected: {addr}")


def main():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((HOST, PORT))
        server.listen(1)
        print(f"[pi_main] Listening on {HOST or '0.0.0.0'}:{PORT}")

        while True:
            conn, addr = server.accept()
            handle_client(conn, addr)


if __name__ == "__main__":
    main()
