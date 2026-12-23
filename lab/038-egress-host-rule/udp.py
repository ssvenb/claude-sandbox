# UDP echo: "srv PORT" answers every datagram with "echo:<data>"; "cli IP PORT" sends one and waits 2 s.
import os, socket, sys
if sys.argv[1] == "srv":
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("0.0.0.0", int(sys.argv[2])))
    while True:
        d, a = s.recvfrom(100); s.sendto(b"echo:" + d, a)
else:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(2)
    try:
        s.sendto(b"hi", (sys.argv[2], int(sys.argv[3]))); print("UDP ANSWERED", s.recv(100).decode(), f"(uid {os.getuid()})")
    except Exception as e:
        print("UDP FAILED", type(e).__name__, e, f"(uid {os.getuid()})")
