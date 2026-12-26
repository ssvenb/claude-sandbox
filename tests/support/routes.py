"""The credential proxy's routes, as a test finds them without a container:

    served(home)                      the route sets served now in that HOME, {(a run's id on the services, a set's name): its routes}: what the
                                      credential proxy keeps of its open runs (CPX-01)
    connect(proxy, route)             a client's end of a connection to `route` (a _Route of `proxy`, src/services/credproxy/host/proxy.py), as
                                      a tunnel to it is (CPX-07), without the service: what answers it runs in this process
    ask(proxy, route, method, path, …)   one request on such a connection: (its response, its body)"""
import http.client
import json
import socket
import threading
from pathlib import Path


def served(home) -> dict:
    kept = [json.loads(f.read_text()) for f in (Path(home) / ".local/state/claude-sandbox/credproxy/runs").glob("*/run.json")]
    return {(run["run"], name): one["routes"] for run in kept for name, one in (run["state"].get("sets") or {}).items()}


def connect(proxy, route, timeout: float = 10) -> socket.socket:
    client, its = socket.socketpair()
    client.settimeout(timeout)

    def answer():
        with its:
            try:
                proxy._handler_for(route)(its, ("a test", 0), None)
            except OSError:  # the client went
                pass
    threading.Thread(target=answer, daemon=True).start()
    return client


def ask(proxy, route, method: str, path: str, body=None, headers=None):
    conn = http.client.HTTPConnection("localhost")
    conn.sock = connect(proxy, route)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        return resp, resp.read()
    finally:
        conn.close()
