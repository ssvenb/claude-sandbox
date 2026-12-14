"""A stand-in for the few Compute Engine calls host/broker.py makes, in memory or over HTTP, and the
offline google-auth the broker mints its token with in a subprocess (google_stub)."""
from __future__ import annotations

import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT, ZONE, REGION = "p", "europe-west4-a", "europe-west4"


class GceState:
    """One project's VMs and quotas. `zones` are the project's zones and their status (the region's
    three, one DOWN zone of it, and another region's); an insert in a zone of `full_zones` ends with
    ZONE_RESOURCE_POOL_EXHAUSTED. `fail_insert` is an operation error code the next insert ends
    with (QUOTA_EXCEEDED, ZONE_RESOURCE_POOL_EXHAUSTED), `refuse_insert` an HTTP error it is refused
    with at once (a missing permission); `ip` the address a VM gets. `require_os_login` is the
    organization policy constraints/compute.requireOsLogin: an insert turning OS Login off is refused.
    `hostkeys` are the host keys a VM publishes as guest attributes (hostkeys/<type>) where its metadata
    turns them on."""

    def __init__(self, ip: str = "127.0.0.1"):
        self.ip = ip
        self.instances: dict[str, dict] = {}
        self.regional = {"N2_CPUS": [0, 24], "CPUS": [0, 24], "INSTANCES": [0, 10], "SSD_TOTAL_GB": [0, 1000],
                         "IN_USE_ADDRESSES": [0, 8]}
        self.project = {"CPUS_ALL_REGIONS": [0, 32]}
        self.zones = {f"{REGION}-a": "UP", f"{REGION}-b": "UP", f"{REGION}-c": "UP", f"{REGION}-d": "DOWN",
                      "us-central1-a": "UP"}
        self.full_zones: set[str] = set()
        self.refuse_zones = False  # compute.zones.list missing from the broker's role
        self.fail_insert = ""
        self.refuse_insert: tuple[int, str, str] | None = None  # (status, reason, message) the next insert is refused with
        self.require_os_login = False
        self.hostkeys = ["ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHostKeyOfTheFakeVm"]
        self.calls: list[tuple[str, str]] = []
        self.lock = threading.Lock()

    def answer(self, method: str, path: str, body: dict | None, query: dict) -> tuple[int, dict]:
        with self.lock:
            self.calls.append((method, path))
            parts = path.strip("/").split("/")
            assert parts[:2] == ["projects", PROJECT], path
            rest = parts[2:]
            if not rest:
                return 200, {"quotas": [{"metric": m, "usage": u, "limit": lim} for m, (u, lim) in self.project.items()]}
            if rest[0] == "regions":
                return 200, {"quotas": [{"metric": m, "usage": u, "limit": lim} for m, (u, lim) in self.regional.items()],
                             "zones": [f"https://x/zones/{z}" for z in self.zones if z.startswith(f"{rest[1]}-")]}
            if rest == ["zones"]:
                if self.refuse_zones:
                    return 403, {"error": {"code": 403, "message": "Required 'compute.zones.list' permission",
                                           "errors": [{"reason": "forbidden"}]}}
                return 200, {"items": [{"name": z, "status": st, "region": f"https://x/regions/{z.rsplit('-', 1)[0]}"}
                                       for z, st in self.zones.items()]}
            if rest[0] == "aggregated":
                want = dict(f.split("=", 1) for f in [query.get("filter", "")] if "=" in f)
                (label, value), = [(k.removeprefix("labels."), v) for k, v in want.items()] or [("", "")]
                items: dict = {}
                for i in self.instances.values():
                    if not label or i["labels"].get(label) == value:
                        items.setdefault(f"zones/{i['zone'].rsplit('/', 1)[-1]}", {"instances": []})["instances"].append(i)
                return 200, {"items": items}
            zone = rest[1]
            if rest[2] == "machineTypes":
                return 200, {"name": rest[3], "guestCpus": int(rest[3].rsplit("-", 1)[1])}
            if rest[2] == "operations":
                return 200, {"name": rest[3], "status": "DONE"}
            if rest[2] == "instances" and method == "POST":
                if self.refuse_insert:
                    (status, reason, message), self.refuse_insert = self.refuse_insert, None
                    return status, {"error": {"code": status, "message": message, "errors": [{"reason": reason}]}}
                metadata = {i["key"]: i["value"] for i in (body.get("metadata") or {}).get("items", [])}
                if self.require_os_login and metadata.get("enable-oslogin", "").upper() in ("FALSE", "0", "N", "NO"):
                    message = "Constraint constraints/compute.requireOsLogin violated for project 362377357855."
                    return 412, {"error": {"code": 412, "message": message, "errors": [{"reason": "conditionNotMet"}]}}
                return 200, self._insert(body, zone)
            name = rest[3]
            inst = self.instances.get(name)
            if inst is None:
                return 404, {"error": {"code": 404, "message": f"{name} not found", "errors": [{"reason": "notFound"}]}}
            if rest[4:] == ["getGuestAttributes"]:
                meta = {i["key"]: i["value"] for i in (inst.get("metadata") or {}).get("items", [])}
                found = [{"namespace": "hostkeys", "key": k.split()[0], "value": k.split()[1]} for k in self.hostkeys]
                if meta.get("enable-guest-attributes") != "TRUE" or not found:
                    return 404, {"error": {"code": 404, "message": "guestAttributes not found", "errors": [{"reason": "notFound"}]}}
                return 200, {"queryPath": query.get("queryPath", ""), "queryValue": {"items": found}}
            if method == "DELETE":
                del self.instances[name]
                self._use(inst, -1)
                return 200, {"name": f"delete-{name}", "status": "DONE"}
            return 200, inst

    def _insert(self, body: dict, zone: str) -> dict:
        if self.fail_insert or zone in self.full_zones:
            code, self.fail_insert = self.fail_insert or "ZONE_RESOURCE_POOL_EXHAUSTED", ""
            return {"name": "insert", "status": "DONE",
                    "error": {"errors": [{"code": code, "message": f"{code}: no room"}]}}
        inst = {**body, "status": "RUNNING", "zone": f"https://x/zones/{zone}",
                "creationTimestamp": "2026-12-03T10:00:00.000-00:00",
                "networkInterfaces": [{"accessConfigs": [{"natIP": self.ip}]}]}
        self.instances[body["name"]] = inst
        self._use(inst, +1)
        return {"name": "insert", "status": "DONE"}

    def _use(self, inst: dict, sign: int) -> None:
        cpus = int(inst["machineType"].rsplit("-", 1)[1])
        for metric, n in (("N2_CPUS", cpus), ("INSTANCES", 1), ("IN_USE_ADDRESSES", 1)):
            self.regional[metric][0] += sign * n
        self.project["CPUS_ALL_REGIONS"][0] += sign * cpus


class InMemory:
    """broker.Compute's interface on a GceState, without HTTP."""

    def __init__(self, state: GceState, error_class):
        self.state, self.error = state, error_class
        self.project = PROJECT

    def call(self, method, path, body=None, query=None):
        status, answer = self.state.answer(method, f"/projects/{PROJECT}/{path}".rstrip("/"), body, query or {})
        if status >= 400:
            err = answer["error"]
            raise self.error(err["errors"][0]["reason"], err["message"], status)
        return answer

    def get(self, path, **query):
        return self.call("GET", path, query=query)

    def wait(self, op, zone):
        errors = (op.get("error") or {}).get("errors")
        if errors:
            raise self.error(errors[0]["code"], errors[0]["message"])


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, state: GceState):
        self.state = state
        super().__init__(("127.0.0.1", 0), self.Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/compute/v1"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _do(self):
            url = urllib.parse.urlparse(self.path)
            assert self.headers["Authorization"] == "Bearer fake-token"
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length)) if length else None
            query = dict(urllib.parse.parse_qsl(url.query))
            status, answer = self.server.state.answer(self.command, url.path.removeprefix("/compute/v1"), body, query)
            data = json.dumps(answer).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_POST = do_DELETE = _do


def google_stub(root: Path) -> Path:
    """A google.auth that mints `fake-token` offline, for PYTHONPATH ahead of the real one."""
    auth = root / "google" / "auth"
    (auth / "transport").mkdir(parents=True)
    (auth / "__init__.py").write_text(
        "class _Creds:\n"
        "    token, valid = 'fake-token', True\n"
        "    def refresh(self, request): pass\n"
        "def default(scopes=None):\n"
        "    return _Creds(), 'p'\n")
    (auth / "impersonated_credentials.py").write_text(
        "from google.auth import _Creds\n"
        "def Credentials(**kw):\n"
        "    return _Creds()\n")
    (auth / "identity_pool.py").write_text(
        "from google.auth import _Creds\n"
        "class Credentials:\n"
        "    @staticmethod\n"
        "    def from_file(path, scopes=None): return _Creds()\n")
    (auth / "transport" / "__init__.py").write_text("")
    (auth / "transport" / "requests.py").write_text("class Request: pass\n")
    return root
