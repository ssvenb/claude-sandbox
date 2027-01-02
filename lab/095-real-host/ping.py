#!/usr/bin/env python3
"""ping, since the session's image has none: ping.py ADDRESS. Exit 0 where an echo comes back within 2 s. The kernel's own ICMP sockets, which need no right."""
import os, socket, sys
six = ":" in sys.argv[1]; s = socket.socket(socket.AF_INET6 if six else socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMPV6 if six else socket.IPPROTO_ICMP); s.settimeout(2)
s.sendto(bytes([128 if six else 8, 0, 0, 0, 0, 1, 0, 1]) + b"lab", (sys.argv[1], 0)); sys.exit(0 if s.recv(99)[0] == (129 if six else 0) else 1)
