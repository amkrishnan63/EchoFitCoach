import socket
import json
import time

# Your Raspberry Pi IP address
HOST = "192.168.1.134"    # <-- Replace only if your Pi IP changes
PORT = 5000               # TCP port

def send_json(sock, obj):
    """Send a JSON object with newline terminator."""
    msg = json.dumps(obj) + "\n"
    sock.sendall(msg.encode())

def main():
    print("[CLIENT] Connecting to Pi IMU server...")

    # Connect to the Pi server
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.connect((HOST, PORT))
    print("[CLIENT] Connected!")

    # Start a rep
    start_msg = {"cmd": "start_rep", "rep_id": 1}
    send_json(sock, start_msg)
    print("[CLIENT] Sent start_rep")

    # Wait 8 seconds (simulate doing a squat)
    time.sleep(8)

    # End the rep
    end_msg = {"cmd": "end_rep", "rep_id": 1}
    send_json(sock, end_msg)
    print("[CLIENT] Sent end_rep")

    # Read IMU result
    print("[CLIENT] Waiting for IMU result...")
    data = sock.recv(4096).decode().strip()
    print("[CLIENT] Received:", data)

    # Nice clean exit
    sock.close()
    print("[CLIENT] Connection closed.")

if __name__ == "__main__":
    main()