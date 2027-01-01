"""The lab's client of the sandbox's services (056 to 064): the wire of src/services/interface, spoken anew in a few lines; nothing of the product is imported.
The standard library of Python 3.13 or later (TLS 1.3 with pre-shared keys). On the host, in a container of a run's, and beside a service started by hand.

    token(identity, key)                              the caller's token, signed with the stack's service key
    Wire(service, token, address=None)                a sealed connection, its hello answered; .call(op, **args) → result, or raises Error(kind, message); .lines() what comes on it after"""
import hashlib
import hmac
import json
import os
import socket
import ssl

PORTS = {"sandbox": 17810, "agent": 17811, "credentials": 17812, "plugin-data": 17813}


class Error(Exception):
    def __init__(self, kind, message):
        super().__init__(f"{kind}: {message}")
        self.kind, self.message = kind, message


def token(identity, key):
    return f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"


def address(service):
    """In a run's container by the variable the product sets there, else this machine's loopback."""
    for entry in filter(None, os.environ.get("CLAUDE_SANDBOX_SERVICES", "").split(",")):
        name, _, at = entry.partition("=")
        if name == service:
            host, _, port = at.rpartition(":")
            return host.strip("[]"), int(port)
    return "127.0.0.1", PORTS[service]


class Wire:
    def __init__(self, service, tok, at=None, timeout=900):
        identity, _, digest = tok.strip().rpartition(".")
        key = hmac.new(digest.encode(), service.encode(), hashlib.sha256).digest()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version, context.check_hostname = ssl.TLSVersion.TLSv1_3, False  # a certificate is refused: no authority is trusted
        context.set_psk_client_callback(lambda hint: (identity, key))
        self.sock = context.wrap_socket(socket.create_connection(at or address(service), timeout=timeout))
        self.answers = self.sock.makefile("rb")
        self.call("hello")

    def call(self, op, /, **args):
        self.sock.sendall(json.dumps({"v": 2, "op": op, "args": args}).encode() + b"\n")
        line = self.answers.readline()
        if not line:
            raise Error("failed", f"{op}: the service hung up")
        said = json.loads(line)
        if "error" in said:
            raise Error(said["error"]["kind"], said["error"]["message"])
        return said["ok"]

    def close(self):
        self.answers.close()
        self.sock.close()
