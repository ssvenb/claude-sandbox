"""Unit tests of the shared Web test support (tests/support/web.py)."""
import json
import socket
import subprocess
import sys
import time

from support.web import FAKE_DOCKER


def test_the_fake_vs_code_server_ends_its_answer_with_an_end_not_a_reset(tmp_path):
    """It answers once it has a request's head; the rest of the request, still unread, must not turn
    its close into a reset, which a relay reads as a failed answer (#388)."""
    docker = tmp_path / "docker"
    docker.write_text(FAKE_DOCKER)
    path = tmp_path / "socket"
    (tmp_path / "docker.create").write_text(json.dumps({"name": "c", "Env": [f"WEB_SOCKET={path}"]}))
    server = subprocess.Popen([sys.executable, "-I", str(docker), "start", "--attach", "c"])
    try:
        for _ in range(500):
            if path.exists():
                break
            time.sleep(0.01)
        with socket.socket(socket.AF_UNIX) as c:
            c.connect(str(path))
            body = b"x" * 100_000  # more than its one read takes: left unread when it answers
            c.sendall(b"POST / HTTP/1.1\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
            got = b""
            while chunk := c.recv(65536):
                got += chunk
        assert got.startswith(b"HTTP/1.1 200 OK\r\n") and b"POST / HTTP/1.1\r\n" in got
    finally:
        server.kill()
        server.wait()
