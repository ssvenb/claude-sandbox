#!/usr/bin/env python3
"""In the plugin's process's container: relay.py SECRET SUBNET VM_ADDRESS. Listens on its address on the agent's network, port 7001; a connection says `SECRET PORT\\n`, and is then joined with that port of the VM's container.
It copies the bytes and reads nothing of them, as gcp-vm's relay does. The standard library alone."""
import ipaddress
import re
import socket
import sys
import threading
import time


def copy(a, b):
    buffer = memoryview(bytearray(1 << 20))
    try:
        while n := a.recv_into(buffer):
            b.sendall(buffer[:n])
    except OSError:
        pass
    try:
        b.shutdown(socket.SHUT_WR)
    except OSError:
        pass


def serve(c, secret, vm):
    said = b""
    while not said.endswith(b"\n") and len(said) < 200:
        got = c.recv(1)
        if not got:
            return
        said += got
    given, _, port = said.decode().strip().partition(" ")
    if given != secret or port not in ("7000", "2222"):
        c.close()
        return
    v = socket.create_connection((vm, int(port)), 30)
    v.settimeout(None)
    threading.Thread(target=copy, args=(v, c), daemon=True).start()
    copy(c, v)


secret, subnet, vm = sys.argv[1:]
while not (at := [a for a in re.findall(r"\|-- (\S+)\n\s+/32 host LOCAL", open("/proc/net/fib_trie").read()) if ipaddress.ip_address(a) in ipaddress.ip_network(subnet)]):
    time.sleep(0.2)
server = socket.create_server((at[0], 7001))
print("relay at", at[0], flush=True)
while True:
    threading.Thread(target=serve, args=(server.accept()[0], secret, vm), daemon=True).start()
