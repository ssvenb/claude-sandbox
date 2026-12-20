"""The supervisor's control client: ctl.py SOCKET status | ctl.py SOCKET restart NAME [group|tree]"""
import json
import socket
import sys

c = socket.socket(socket.AF_UNIX)
c.connect(sys.argv[1])
req = {"op": sys.argv[2]}
if sys.argv[2] == "restart":
    req.update(name=sys.argv[3], mode=sys.argv[4] if len(sys.argv) > 4 else "group")
c.sendall((json.dumps(req) + "\n").encode())
print("    supervisor ->", c.makefile().readline().strip())
