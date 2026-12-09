import socket

host, port = "47.100.188.5", 51001
sock = socket.create_connection((host, port), 8)
print(f"tcp connected to {sock.getpeername()} from {sock.getsockname()}")
sock.settimeout(3)
try:
    data = sock.recv(64)
    print(f"recv {len(data)} bytes")
except socket.timeout:
    print("connected, no data within 3s")
except OSError as exc:
    print(f"recv error: {exc}")
sock.close()
