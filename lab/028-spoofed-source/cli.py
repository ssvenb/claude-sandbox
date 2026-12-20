# Connect (from source address $SRC, if set) to argv[1] (IPv4, IPv6, or fe80::x%dev) on PORT with a 3 s timeout; print CONNECTED and the answer, or FAILED.
import os, socket, sys
ip = sys.argv[1]; port = int(os.environ.get("PORT", "8000"))
try:
    fam, typ, proto, _, addr = socket.getaddrinfo(ip, port, type=socket.SOCK_STREAM)[0]
    s = socket.socket(fam, typ); s.settimeout(3)
    if os.environ.get("SRC"):
        s.bind((os.environ["SRC"], 0))
    s.connect(addr); print("CONNECTED", s.recv(200).decode().strip(), f"(uid {os.getuid()})")
except Exception as e:
    print("FAILED", type(e).__name__, e, f"(uid {os.getuid()})")
