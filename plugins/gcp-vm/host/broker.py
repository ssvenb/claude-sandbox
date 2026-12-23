#!/usr/bin/env python3
"""One Google Compute Engine VM for one sandbox, and the only way into it.

Runs on the HOST, one per run: its host stage (plugin.py) starts it, and it ends with the run. It acts as a
gcp-service-account authentication, which never enters the container, so the agent cannot make
a second VM or get past the quota check.

Usage: broker.py --socket-fd N --token-fd N --run-id ID --project P --region R [options, see main()]

`up` tries the region's zones that are UP, in name order, and creates the VM in the first with room
for the machine type; it answers "capacity" only when none has. The VM's zone is in `status`.

What it keeps is the run's entries in the plugin data service (DATA-10, SEC-73), put as the run's
gcp-vm plugin (its token on --token-fd, SVC-32), which the plugin's exit hook removes: two SSH keys,
broker_ed25519, the broker's own (made on first start, kept for a resumed run), which the agent never
sees, and agent_ed25519, the agent's, made anew for each VM it creates (VM-73); known_hosts, the VM's
SSH host keys, learnt from its guest attributes before any login to it, which the broker's logins and
the agent's `ssh vm` take alone (ssh reads the keys and known_hosts at the files the service keeps them
in, DATA-04); its log, broker.log (VM-106); and broker.json, its process (VM-72). It writes no file on
the host itself.

Its socket is the sandbox service's (SEC-82, SBX-06): the listening socket the plugin's host stage
asked for (run.pass_socket), inherited on --socket-fd; the container gets it at /run/gcp-vm/vm.sock.
It takes one JSON request per connection, {"op": ...}, and answers one JSON line:

  up      the run's VM, created if there is none, once its SSH answers: {"vm": {...}}; or
          {"error": "quota" | "capacity" | "gce", "message": ..., "blocking": [...]}
  status  {"vm": {...} | null}
  quota   {"available": bool, "blocking": [...]}: whether a VM fits in the project's quota now
  down    deletes it: {"vm": null}; or {"error": "gce", ...}, the VM kept, where Google failed to delete it
  key     {"key": "<the agent's private key>"}, the VM's; {"error": "request", ...} without a VM
  hostkeys  {"hostkeys": ["<type> <base64>", ...]}: the VM's host keys, none without a VM
  ssh     {"ok": true}, then the connection becomes a raw relay to the VM's SSH port

The VM is deleted
  - on `down`;
  - when idle: no relayed connection open and no process of the agent's left in the VM (a
    detached test, tmux) for IDLE seconds. The broker checks for processes over its own SSH
    login, once a minute while nothing is connected;
  - when the run ends (SIGTERM, or the run's process, --owner-pid, gone);
  - by Google itself after MAX_RUN (scheduling.maxRunDuration with instanceTerminationAction
    DELETE), whatever happens to this host;
  - by a later broker on this host, which deletes this host's VMs whose run has no broker left
    (none of its processes runs host/broker.py for that run).

With --token-fd (the descriptor its run's plugin.py hands it the plugin's token on: SVC-32), the
agent's key is put with the credentials service (put_credential, CRED-02) as /run/credentials/
gcp-vm-agent-key from the VM's creation, and removed (CRED-03) at its deletion; nowhere else in the
sandbox (VM-73). `ssh vm` logs in with it.

With --token-fd too, the VM is a chip on the run's session in the web UI while it exists: the run's
entry `items` in the plugin data service (DATA-09), put as the plugin of the run, which its source
`vms` reads back every 2 s.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import hmac
import http.client
import json
import os
import re
import shlex
import signal
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# The checkout's src/ (common.host, the services' clients): this runs as a script of its own.
sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "src"))
from common.host import Repeated, debug_on, get_logger, stamped  # noqa: E402

API = "https://compute.googleapis.com/compute/v1"
IDLE = 5 * 60          # seconds with nothing connected and nothing running before the VM goes
MAX_RUN = 5 * 3600     # Google deletes the VM this long after it started
PROBE_EVERY = 60       # how often the VM is asked for the agent's processes while nothing is connected
TICK = 10              # the idle watch's beat
HOSTKEYS_SETTLE = 5    # seconds after the first host key, for the guest agent to publish the rest
READY_TIMEOUT = 300    # for a new VM's SSH to take the broker's key
TAG = "claude-sandbox-vm"  # the network tag a firewall rule lets the host's SSH in by
RUN_LABEL, HOST_LABEL = "claude-sandbox-run", "claude-sandbox-host"
AGENT_USER, BROKER_USER = "agent", "broker"
ITEMS = "items"  # the run's entry in the plugin data service its web UI items are kept in (DATA-09)
# The run's entry naming the broker's process ({"pid", "start"}): its chip is shown only while that
# process runs (VM-72), since one the run's process outlived (SIGKILL) cannot remove it any more.
BROKER_ENTRY = "broker.json"
LOG = "broker.log"  # the run's entry the broker logs to (VM-106)
BROKER_KEY, AGENT_KEY, KNOWN_HOSTS = "broker_ed25519", "agent_ed25519", "known_hosts"  # the run's entries (SEC-73)
CREDENTIAL = "gcp-vm-agent-key"  # the agent's key, as /run/credentials/<this> (VM-73)
TIMEOUT = 60

# Any process in the agent user's slice but its systemd --user manager (init.scope) is the agent's:
# a session's shell, a job it left running, whatever it started with sudo from there.
PROBE = (f"u=$(id -u {AGENT_USER} 2>/dev/null) || {{ echo 0; exit 0; }}; "
         "find /sys/fs/cgroup/user.slice/user-$u.slice -name cgroup.procs ! -path '*/init.scope/*' "
         "-exec cat {} + 2>/dev/null | wc -l")

QUOTA_REASONS = {"QUOTA_EXCEEDED", "quotaExceeded"}
CAPACITY_REASONS = {"ZONE_RESOURCE_POOL_EXHAUSTED", "ZONE_RESOURCE_POOL_EXHAUSTED_WITH_DETAILS",
                    "resourcePoolExhausted"}
# What a zone without room for the machine type (or without the type at all) says: another zone may have it.
CAPACITY_MESSAGE = re.compile(r"RESOURCE_POOL_EXHAUSTED|STOCKOUT|enough resources|does not exist in zone|"
                              r"not available in zone", re.IGNORECASE)


COMPONENT = "gcp-vm"


class BrokerLog:
    """The broker's diagnostics (LOG-15): lines of the run's entry broker.log (VM-106) in the
    diagnostics' format (LOG-10), debug only with CLAUDE_SANDBOX_LOG=debug (LOG-12), appended through
    the plugin data service as the run's gcp-vm plugin once the broker has it (`to`); before that, or
    with the service gone, on its standard error (get_logger)."""

    def __init__(self):
        self.to = []
        self.stderr = get_logger("gcp-vm")

    def _line(self, level: str, msg: str) -> None:
        if level == "debug" and not debug_on():
            return
        for data in self.to:
            try:
                data.append("run", LOG, stamped(level, COMPONENT, msg))
                return
            except Exception:  # noqa: BLE001 - the service gone: on its standard error instead
                pass
        getattr(self.stderr, level)(msg)

    def error(self, msg: str) -> None:
        self._line("error", msg)

    def warning(self, msg: str) -> None:
        self._line("warning", msg)

    def info(self, msg: str) -> None:
        self._line("info", msg)

    def debug(self, msg: str) -> None:
        self._line("debug", msg)


log = BrokerLog()


class HostKeyError(Exception):
    """The VM presented a host key other than those it published (SEC-72)."""


class GceError(Exception):
    """A Compute Engine error, its reason one of QUOTA_REASONS, CAPACITY_REASONS or another."""

    def __init__(self, reason: str, message: str, status: int = 0):
        super().__init__(message)
        self.reason, self.message, self.status = reason, message, status

    @property
    def kind(self) -> str:
        if self.reason in QUOTA_REASONS:
            return "quota"
        if self.reason in CAPACITY_REASONS or CAPACITY_MESSAGE.search(self.message):
            return "capacity"
        return "gce"


def _operation_error(op: dict) -> GceError | None:
    errors = (op.get("error") or {}).get("errors") or []
    if not errors:
        return None
    first = next((e for e in errors if e.get("code") in QUOTA_REASONS | CAPACITY_REASONS), errors[0])
    return GceError(first.get("code", ""), "; ".join(e.get("message", "") for e in errors))


def google_token(service_account: str, credential_file: str):
    """A function returning a cloud-platform access token for service_account, minted as the host's
    application default credentials (or as credential_file, a workload identity federation config),
    as token-auth's gcp-service-account does; re-minted before it lapses."""
    import google.auth
    import google.auth.transport.requests
    from google.auth import identity_pool, impersonated_credentials
    scopes = ["https://www.googleapis.com/auth/cloud-platform"]
    if credential_file:
        creds = identity_pool.Credentials.from_file(credential_file, scopes=scopes)
    else:
        creds, _ = google.auth.default(scopes=scopes)
        if service_account:
            creds = impersonated_credentials.Credentials(source_credentials=creds, target_principal=service_account,
                                                         target_scopes=scopes)
    lock = threading.Lock()

    def token() -> str:
        with lock:
            if not creds.valid:
                creds.refresh(google.auth.transport.requests.Request())
            return creds.token
    return token


class Compute:
    """The few Compute Engine calls the broker makes, on one project."""

    def __init__(self, project: str, token, api: str = API):
        self.project = project
        self.base, self.token = f"{api.rstrip('/')}/projects/{project}", token

    def call(self, method: str, path: str, body: dict | None = None, query: dict | None = None):
        url = f"{self.base}/{path}" if path else self.base
        if query:
            url += "?" + urllib.parse.urlencode(query)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token()}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            try:
                err = json.load(e).get("error", {})
            except ValueError:
                err = {}
            reason = next((x.get("reason", "") for x in err.get("errors", [])), "")
            raise GceError(reason, err.get("message") or f"HTTP {e.code}", e.code) from None
        except TimeoutError as e:  # no answer in TIMEOUT: Google may hold a `wait` longer (2 minutes)
            raise GceError("timeout", f"Compute Engine did not answer within {TIMEOUT}s: {e}") from None
        except (OSError, http.client.HTTPException) as e:
            raise GceError("unreachable", f"Compute Engine is not reachable at {self.base}: {e}") from None

    def get(self, path: str, **query):
        return self.call("GET", path, query=query or None)

    def wait(self, op: dict, zone: str) -> None:
        """Until the zone operation op is done; its error raised. A `wait` Google holds past the
        client's time-out is not done yet: it is asked again, for READY_TIMEOUT at most (#397)."""
        deadline = time.monotonic() + READY_TIMEOUT
        while op.get("status") != "DONE":
            if time.monotonic() > deadline:
                raise GceError("timeout", f"operation {op.get('name')} was not done in {READY_TIMEOUT}s")
            try:
                op = self.call("POST", f"zones/{zone}/operations/{op['name']}/wait")
            except GceError as e:
                if e.reason != "timeout":
                    raise
        if err := _operation_error(op):
            raise err


class Entries:
    """What the broker keeps (its keys, known_hosts): the run's entries in the plugin data service,
    `data` the service as the run's gcp-vm plugin (DATA-02, DATA-04). get(key) its text or None;
    put(key, text); remove(key); path(key) the file the service keeps it in (0600, DATA-12), for ssh,
    which only reads it, or None."""

    def __init__(self, data):
        self.data = data

    def get(self, key: str) -> str | None:
        return self.data.get("run", key)

    def put(self, key: str, text: str) -> None:
        self.data.put("run", key, text)

    def remove(self, key: str) -> None:
        self.data.remove("run", key)

    def path(self, key: str) -> str | None:
        return self.data.path("run", key)


def ed25519_pair(keep, key: str, comment: str) -> tuple[str, bool]:
    """The OpenSSH public key of the key `key` that `keep` holds, made there if missing; and whether it was."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
    made = False
    pem = keep.get(key)
    if pem is None:
        pem = ed25519.Ed25519PrivateKey.generate().private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption()).decode()
        keep.put(key, pem)
        made = True
    private = serialization.load_ssh_private_key(pem.encode(), password=None)
    public = private.public_key().public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return f"{public.decode()} {comment}", made


def publish(data, run_id: str, item: dict | None) -> None:
    """The run's item for the web UI (plugin.py's source `vms` reads it), or none with None: the run's
    entry `items` in the plugin data service (DATA-09), the list of the run's items as JSON, put whole;
    `data` the service as the run's gcp-vm plugin."""
    if item:
        data.put("run", ITEMS, json.dumps([{**item, "run_id": run_id}]))
    else:
        data.remove("run", ITEMS)


def host_id() -> str:
    """This host and user, as a label value: which VMs a broker here may sweep."""
    return hashlib.sha256(f"{socket.gethostname()}:{os.getuid()}".encode()).hexdigest()[:12]


def process_start(pid: int) -> str | None:
    """When process `pid` started (its stat's starttime), None where it does not run: a pid taken
    again by another process is not the broker's."""
    try:
        fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return None
    return None if fields[0] in ("Z", "X") else fields[19]


def broker_alive(run_id: str) -> bool:
    """Whether a broker of the run runs on this host: a process of host/broker.py with `--run-id
    run_id` (not this one)."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        if int(pid) == os.getpid():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                args = fh.read().split(b"\0")
        except OSError:
            continue
        if any(a.endswith(b"broker.py") for a in args) and b"--run-id" in args \
                and args[args.index(b"--run-id") + 1:][:1] == [run_id.encode()] and process_start(int(pid)):
            return True
    return False


class Broker:
    def __init__(self, compute: Compute, *, run_id: str, region: str, machine_type: str, image: str,
                 disk_gb: int, disk_type: str, network: str, subnetwork: str, keep,
                 vm_service_account: str = "", service_account: str = "", ssh_port: int = 22,
                 credentials=None, data=None, clock=time.monotonic):
        self.compute, self.run_id, self.region = compute, run_id, region
        self.zone = ""                   # the zone the VM is in, once it is somewhere
        self.machine_type, self.image, self.disk_gb, self.disk_type = machine_type, image, disk_gb, disk_type
        self.network, self.subnetwork = network, subnetwork
        self.vm_service_account, self.service_account = vm_service_account, service_account
        self.keep, self.ssh_port, self.clock = keep, ssh_port, clock  # keep: its keys and known_hosts (Entries)
        self.credentials = credentials  # the credentials service, as the run's gcp-vm plugin: put, remove
        self.data = data  # the plugin data service, as the run's gcp-vm plugin: the run's entry items
        self.name = f"sandbox-vm-{run_id}"
        self.host = host_id()
        self.broker_pub, made_broker = ed25519_pair(keep, BROKER_KEY, BROKER_USER)
        self.agent_pub, made_agent = ed25519_pair(keep, AGENT_KEY, AGENT_USER)
        self.fresh_keys = made_broker or made_agent
        self.hostkeys: list[str] = []    # the VM's, "type base64", learnt from its guest attributes
        self._vm: dict | None = None     # {name, ip, machineType, zone, deletedBy}
        self.busy = threading.Lock()     # one up or down at a time
        self.state = threading.Lock()    # connections and last_active
        self.connections = 0
        self.last_active = clock()
        self.last_probe = 0.0
        self._cpus: int | None = None

    @property
    def vm(self) -> dict | None:
        return self._vm

    @property
    def broker_key(self) -> str:
        """The file the broker's own key is kept in, for ssh."""
        return self.keep.path(BROKER_KEY) or "/dev/null"

    @property
    def known_hosts(self) -> str:
        """The file the VM's host keys are kept in, for ssh: none known, an empty one (never /dev/null,
        which ssh would take as no file of the broker's at all)."""
        path = self.keep.path(KNOWN_HOSTS)
        if path is None:
            self.keep.put(KNOWN_HOSTS, "")
            path = self.keep.path(KNOWN_HOSTS)
        return path

    @vm.setter
    def vm(self, vm: dict | None) -> None:
        """The VM, shown on the run's session in the web UI while there is one; its host keys forgotten with it."""
        self._vm = vm
        if not vm:
            self._forget_hostkeys()
        self._hand_over_key(bool(vm))
        if self.data is not None:
            try:
                publish(self.data, self.run_id, self.item())
            except Exception as e:  # noqa: BLE001 - the service's error or its socket's: said, the VM kept
                log.warning(f"publishing the VM to the web UI failed: {getattr(e, 'message', None) or e}")

    def announce(self) -> None:
        """The broker's process as the run's entry broker.json, before it shows any VM: the source
        shows the run's chip only while this process runs (VM-72). A run whose process is gone (a
        SIGKILL) is closed on the plugin data service before the broker sees it (SVC-34, VM-81), so
        the broker's removal of the chip is refused then; its exit ends the chip all the same."""
        if self.data is None:
            return
        try:
            self.data.put("run", BROKER_ENTRY, json.dumps({"pid": os.getpid(), "start": process_start(os.getpid())}))
        except Exception as e:  # noqa: BLE001 - said; the chip then shows while the entry items says so
            log.warning(f"announcing the broker to the web UI failed: {getattr(e, 'message', None) or e}")

    def _hand_over_key(self, present: bool) -> None:
        """The agent's key in the run's credentials while there is a VM, gone with it (VM-73): put with
        the credentials service, and removed."""
        if self.credentials is None:
            return
        try:
            if not present:
                self.credentials.remove(CREDENTIAL)
                return
            key = self.keep.get(AGENT_KEY)
            if key is not None:
                self.credentials.put(CREDENTIAL, key)
        except Exception as e:  # noqa: BLE001 - the service's refusal, or its being out of reach: said
            log.warning(f"handing over the agent's key failed: {getattr(e, 'message', None) or e}")

    def _new_agent_key(self) -> None:
        """A new key for the agent, for the VM about to be created (VM-73)."""
        self.keep.remove(AGENT_KEY)
        self.agent_pub, _ = ed25519_pair(self.keep, AGENT_KEY, AGENT_USER)

    def item(self) -> dict | None:
        """The VM as the web UI draws it (models.Item): a chip opening it in the Cloud console."""
        vm = self._vm
        if not vm:
            return None
        return {"title": f"VM {vm['name']}: {vm['machineType']} in {vm['zone']}",
                "ref": "VM", "icon": "vm",
                "url": f"https://console.cloud.google.com/compute/instancesDetail/zones/{vm['zone']}/instances/"
                       f"{vm['name']}?project={urllib.parse.quote(self.compute.project)}"}

    # --- what the agent asks -------------------------------------------------------------

    def handle(self, request: dict) -> dict:
        op = request.get("op")
        try:
            if op == "up":
                return self.up()
            if op == "down":
                self.down("asked to")
                return {"vm": None}
            if op == "hostkeys":
                return {"hostkeys": list(self.hostkeys) if self.vm else []}
            if op == "status":
                return {"vm": self.describe()}
            if op == "quota":
                return self.quota()
            if op == "key":
                if not self.vm:
                    return {"error": "request", "message": "there is no VM: run `vm up` first"}
                return {"key": self.keep.get(AGENT_KEY) or ""}
        except GceError as e:
            return {"error": e.kind, "message": e.message}
        return {"error": "request", "message": f"unknown op {op!r}"}

    def describe(self) -> dict | None:
        vm = self.vm
        if not vm:
            return None
        with self.state:
            idle = 0 if self.connections else int(self.clock() - self.last_active)
            out = {**{k: v for k, v in vm.items() if k != "ip"}, "connections": self.connections,
                   "idleSeconds": idle, "idleLimitSeconds": IDLE}
        return out

    def up(self) -> dict:
        with self.busy:
            if self.vm:
                return {"vm": self.describe()}
            if self.vm_service_account and self.vm_service_account.lower() == self.service_account.lower():
                return {"error": "gce", "message": f"vmAuth's service account {self.vm_service_account} is the broker's "
                        "own: the VM may not carry the broker's identity. Give vmAuth an account of its own."}
            zones = self.zones()
            if not zones:
                return {"error": "gce", "message": f"no zone of the region {self.region} is UP"}
            check = self.quota()
            if not check["available"]:
                return {"error": "quota", "message": "the project's quota has no room for this VM now: "
                        + "; ".join(_blocking_text(b) for b in check["blocking"]), "blocking": check["blocking"]}
            self._new_agent_key()
            full = []
            for zone in zones:
                answer = self._create_in(zone)
                if answer.get("error") != "capacity":
                    return answer
                full.append(f"{zone}: {answer['message']}")
            return {"error": "capacity", "message": f"no zone in {self.region} had room for {self.machine_type}: "
                    + "; ".join(full)}

    def _create_in(self, zone: str) -> dict:
        """The VM made in zone and ready; or why not ("capacity": try another zone)."""
        self.zone = zone
        began = time.monotonic()
        log.debug(f"creating {self.name} ({self.machine_type} in {zone})")
        try:
            self.compute.wait(self.compute.call("POST", f"zones/{zone}/instances", self.instance_body()), zone)
            ip = self._running_ip()
            self._learn_hostkeys(ip)
            self._wait_ready(ip)
        except GceError as e:
            log.warning(f"creating {self.name} in {zone} failed: {e.reason} {e.message}")
            self._delete_quietly()
            if self._refused_service_account(e):
                sa = self.vm_service_account
                return {"error": "service-account", "message": (
                    f"Compute Engine could not attach the service account {sa} to the VM: {e.message} "
                    f"The broker's identity needs roles/iam.serviceAccountUser on {sa} "
                    "(iam.serviceAccounts.actAs) and compute.instances.setServiceAccount.")}
            out = {"error": e.kind, "message": e.message}
            if e.kind == "quota":
                out["blocking"] = self.quota()["blocking"]
            return out
        except (TimeoutError, HostKeyError) as e:
            log.warning(f"creating {self.name} in {zone} failed: {e}")
            self._delete_quietly()
            return {"error": "gce", "message": str(e)}
        self._adopt(ip)
        log.info(f"created {self.name} ({self.machine_type}) in {zone}, run {self.run_id}, "
                 f"in {time.monotonic() - began:.0f} s")  # LOG-23, LOG-26
        return {"vm": self.describe()}

    def zones(self) -> list[str]:
        """The region's zones that are UP, by name. Without compute.zones.list (a role made before
        the broker listed zones), all of the region's, as the region lists them."""
        try:
            found, token = [], None
            while True:
                page = self.compute.get("zones", **({"pageToken": token} if token else {}))
                found += [z["name"] for z in page.get("items", [])
                          if z.get("region", "").rsplit("/", 1)[-1] == self.region and z.get("status") == "UP"]
                if not (token := page.get("nextPageToken")):
                    return sorted(found)
        except GceError as e:
            if e.status != 403:
                raise
            log.warning(f"listing the zones was refused ({e.message}): trying every zone of {self.region}")
            return sorted(z.rsplit("/", 1)[-1] for z in self.compute.get(f"regions/{self.region}").get("zones", []))

    def _refused_service_account(self, e: GceError) -> bool:
        """A refusal over the VM's service account: no actAs on it, or no setServiceAccount."""
        text = e.message.lower()
        return bool(self.vm_service_account) and e.status in (400, 403) and any(
            m in text for m in ("service account", "serviceaccount", "actas"))

    def down(self, why: str, wait: bool = True) -> None:
        """Delete the VM; with wait, until Compute Engine has (its quota is free again), the VM kept
        and Google's error raised where it failed to (VM-120)."""
        with self.busy:
            if not self.vm:
                return
            log.info(f"deleting {self.name} in {self.zone}, run {self.run_id}: {why}")  # LOG-23
            if not wait:
                self.vm = None
                self._delete_quietly()
                return
            try:
                self.compute.wait(self.compute.call("DELETE", f"zones/{self.zone}/instances/{self.name}"), self.zone)
            except GceError as e:
                if e.status != 404:
                    log.warning(f"deleting {self.name} failed: {e.message}")
                    raise GceError(e.reason, f"deleting {self.name} failed, it is kept: {e.message}", e.status) from None
            self.vm = None

    def quota(self) -> dict:
        """What of the project's quota one more VM would exceed: its vCPUs (the machine family's
        metric, else CPUS, and CPUS_ALL_REGIONS), an instance, its disk and its external address."""
        cpus = self._machine_cpus()
        regional = {q["metric"]: q for q in self.compute.get(f"regions/{self.region}").get("quotas", [])}
        family = self.machine_type.split("-", 1)[0].upper()
        cpu_metric = f"{family}_CPUS" if f"{family}_CPUS" in regional else "CPUS"
        disk_metric = "DISKS_TOTAL_GB" if self.disk_type == "pd-standard" else "SSD_TOTAL_GB"
        needs = [(regional, self.region, cpu_metric, cpus), (regional, self.region, "INSTANCES", 1),
                 (regional, self.region, disk_metric, self.disk_gb), (regional, self.region, "IN_USE_ADDRESSES", 1)]
        project = {q["metric"]: q for q in self.compute.get("").get("quotas", [])}
        needs.append((project, "global", "CPUS_ALL_REGIONS", cpus))
        blocking = []
        for quotas, scope, metric, needed in needs:
            q = quotas.get(metric)
            if q and q.get("usage", 0) + needed > q.get("limit", 0):
                blocking.append({"metric": metric, "scope": scope, "limit": q.get("limit", 0),
                                 "usage": q.get("usage", 0), "needed": needed})
        return {"available": not blocking, "blocking": blocking}

    # --- the VM ----------------------------------------------------------------------------

    def instance_body(self) -> dict:
        nic = {"accessConfigs": [{"type": "ONE_TO_ONE_NAT", "name": "External NAT"}]}
        if self.subnetwork:
            nic["subnetwork"] = f"regions/{self.region}/subnetworks/{self.subnetwork}"
        else:
            nic["network"] = f"global/networks/{self.network}"
        return {
            "name": self.name,
            "machineType": f"zones/{self.zone}/machineTypes/{self.machine_type}",
            "labels": {RUN_LABEL: self.run_id, HOST_LABEL: self.host},
            "tags": {"items": [TAG]},
            "advancedMachineFeatures": {"enableNestedVirtualization": True},
            "scheduling": {"provisioningModel": "STANDARD", "instanceTerminationAction": "DELETE",
                           "maxRunDuration": {"seconds": str(MAX_RUN)}},
            # The disk is named after the VM: a custom role's condition on sandbox-vm-* covers both.
            "disks": [{"boot": True, "autoDelete": True, "initializeParams": {
                "diskName": self.name, "sourceImage": self.image, "diskSizeGb": str(self.disk_gb),
                "diskType": f"zones/{self.zone}/diskTypes/{self.disk_type}"}}],
            "networkInterfaces": [nic],
            # By default none: the VM gives the agent no Google identity. With one, the agent in the
            # VM has what that account's IAM roles allow (reading a bucket of disk images, say).
            "serviceAccounts": [{"email": self.vm_service_account,
                                 "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}]
                               if self.vm_service_account else [],
            # Not the ssh-keys metadata, which OS Login turns off, and not enable-oslogin FALSE, which
            # an organization policy (constraints/compute.requireOsLogin) may forbid: local users'
            # authorized_keys, which sshd reads with OS Login on or off.
            "metadata": {"items": [
                {"key": "startup-script", "value": self.startup_script()},
                {"key": "block-project-ssh-keys", "value": "TRUE"},
                # The guest agent publishes the VM's SSH host keys as guest attributes (SEC-70).
                {"key": "enable-guest-attributes", "value": "TRUE"}]},
        }

    def startup_script(self) -> str:
        """Run as root by the guest agent at every boot: the agent and the broker as local users,
        each with its own key alone, and the agent with sudo."""
        return "\n".join([
            "#!/bin/bash",
            "# claude-sandbox gcp-vm: the users ssh vm and the broker log in as.",
            "set -eu",
            "add() {",
            '  id -u "$1" >/dev/null 2>&1 || useradd -m -s /bin/bash "$1"',
            '  home=$(getent passwd "$1" | cut -d: -f6)',
            '  mkdir -p "$home/.ssh"',
            '  printf \'%s\\n\' "$2" >"$home/.ssh/authorized_keys"',
            '  chmod 700 "$home/.ssh"; chmod 600 "$home/.ssh/authorized_keys"',
            '  chown -R "$1:" "$home/.ssh"',
            "}",
            f"add {AGENT_USER} {shlex.quote(self.agent_pub)}",
            f"add {BROKER_USER} {shlex.quote(self.broker_pub)}",
            f"rm -f /etc/sudoers.d/90-claude-sandbox-{AGENT_USER}",
            f"echo '{AGENT_USER} ALL=(ALL) NOPASSWD:ALL' >/etc/sudoers.d/90-claude-sandbox-{AGENT_USER}",
            f"chmod 440 /etc/sudoers.d/90-claude-sandbox-{AGENT_USER}",
            ""])

    def _machine_cpus(self) -> int:
        """The machine type's vCPUs, as the first of the region's zones that has it says."""
        if self._cpus is None:
            for zone in self.zones():
                try:
                    self._cpus = int(self.compute.get(f"zones/{zone}/machineTypes/{self.machine_type}")["guestCpus"])
                    break
                except GceError as e:
                    if e.status != 404:
                        raise
            else:
                raise GceError("notFound", f"no zone of {self.region} has the machine type {self.machine_type}", 404)
        return self._cpus

    def _instance(self) -> dict | None:
        try:
            return self.compute.get(f"zones/{self.zone}/instances/{self.name}")
        except GceError as e:
            if e.status == 404:
                return None
            raise

    def _running_ip(self) -> str:
        deadline = self.clock() + READY_TIMEOUT
        while True:
            inst = self._instance()
            if inst and inst.get("status") == "RUNNING":
                ip = next((a.get("natIP") for n in inst.get("networkInterfaces", [])
                           for a in n.get("accessConfigs", []) if a.get("natIP")), None)
                if ip:
                    return ip
            if inst is None or inst.get("status") in ("STOPPING", "TERMINATED", "SUSPENDED"):
                raise GceError("", f"{self.name} is {inst.get('status') if inst else 'gone'}")
            if self.clock() > deadline:
                raise TimeoutError(f"{self.name} did not reach RUNNING in {READY_TIMEOUT}s")
            time.sleep(2)

    def _learn_hostkeys(self, ip: str) -> None:
        """The VM's SSH host keys, from the guest attributes its guest agent publishes (hostkeys/),
        kept as the run's entry known_hosts for the broker's logins to ip (SEC-70, SEC-73)."""
        deadline = self.clock() + READY_TIMEOUT
        while not (keys := self._published_hostkeys()):
            if self.clock() > deadline:
                raise TimeoutError(f"{self.name} published no SSH host keys (guest attributes hostkeys/) "
                                   f"in {READY_TIMEOUT}s")
            time.sleep(3)
        time.sleep(HOSTKEYS_SETTLE)  # the guest agent publishes the key types one by one (#397)
        keys = self._published_hostkeys() or keys
        self.hostkeys = keys
        self._write_known_hosts(ip)

    def _published_hostkeys(self) -> list[str]:
        """The host keys in the VM's guest attributes (hostkeys/); none while not yet published."""
        try:
            found = self.compute.get(f"zones/{self.zone}/instances/{self.name}/getGuestAttributes",
                                     queryPath="hostkeys/")
        except GceError as e:
            if e.status not in (400, 404):  # not yet published (or not yet on)
                raise
            return []
        return [f"{i['key']} {i['value']}" for i in (found.get("queryValue") or {}).get("items", [])
                if i.get("namespace") == "hostkeys" and i.get("key") and i.get("value")]

    def _write_known_hosts(self, ip: str) -> None:
        """The host keys as known_hosts lines for ip (`[ip]:port` off port 22), the name hashed as
        `ssh-keygen -H` writes it: an exact match, where `[` would be a pattern elsewhere."""
        host = ip if self.ssh_port == 22 else f"[{ip}]:{self.ssh_port}"
        salt = os.urandom(20)
        digest = hmac.new(salt, host.encode(), hashlib.sha1).digest()
        name = f"|1|{base64.b64encode(salt).decode()}|{base64.b64encode(digest).decode()}"
        self.keep.put(KNOWN_HOSTS, "".join(f"{name} {k}\n" for k in self.hostkeys))

    def _forget_hostkeys(self) -> None:
        self.hostkeys = []
        try:
            self.keep.remove(KNOWN_HOSTS)
        except Exception as e:  # noqa: BLE001 - the service gone: said; the VM goes all the same
            log.warning(f"forgetting the host keys failed: {getattr(e, 'message', None) or e}")

    def _wait_ready(self, ip: str) -> None:
        """Until the broker's own key logs in: the startup script has put both keys in place. A host
        key the VM did not publish ends it at once (HostKeyError)."""
        deadline = self.clock() + READY_TIMEOUT
        while self.ssh(ip, "true") is None:
            if self.clock() > deadline:
                raise TimeoutError(f"{self.name} took no SSH login in {READY_TIMEOUT}s")
            time.sleep(3)

    def _adopt(self, ip: str, created: str | None = None) -> None:
        started = created or datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        start = datetime.datetime.fromisoformat(started)
        self.vm = {"name": self.name, "zone": self.zone, "machineType": self.machine_type, "ip": ip,
                   "deletedBy": (start + datetime.timedelta(seconds=MAX_RUN)).isoformat(timespec="seconds")}
        with self.state:
            self.last_active, self.last_probe = self.clock(), self.clock()

    def _delete_quietly(self) -> None:
        """The VM's deletion sent, its host keys forgotten; a failure logged."""
        self._forget_hostkeys()
        try:
            self.compute.call("DELETE", f"zones/{self.zone}/instances/{self.name}")
        except GceError as e:
            if e.status != 404:
                log.warning(f"deleting {self.name} failed: {e.message}")

    def ssh(self, ip: str, command: str) -> str | None:
        """command's output as the broker in the VM, or None if it could not be run; HostKeyError where
        the VM presented a host key it did not publish (SEC-71)."""
        try:
            done = subprocess.run(
                ["ssh", "-i", self.broker_key, "-p", str(self.ssh_port), "-o", "BatchMode=yes",
                 "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
                 "-o", f"UserKnownHostsFile={self.known_hosts}", "-o", "GlobalKnownHostsFile=/dev/null",
                 "-o", "CheckHostIP=no", "-o", "ConnectTimeout=10", "-o", "LogLevel=ERROR", f"{BROKER_USER}@{ip}", command],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0 and "host key verification failed" in done.stderr.lower():
            raise HostKeyError(f"{self.name} presented an SSH host key it did not publish: {done.stderr.strip()}")
        return done.stdout if done.returncode == 0 else None

    def agent_busy(self) -> bool:
        vm = self.vm
        try:
            out = self.ssh(vm["ip"], PROBE) if vm else None
        except HostKeyError as e:
            log.warning(f"the idle watch's login was refused: {e}")
            out = None
        try:
            return int((out or "0").strip() or 0) > 0
        except ValueError:
            return False

    # --- the run's start, its idle watch and its end ---------------------------------------

    def resume(self) -> None:
        """A VM of this run's already, in any zone (run.sh killed, the run resumed): keep it if the
        keys it was made with and its host keys are still here, else delete it."""
        listing = self.compute.get("aggregated/instances", filter=f"labels.{RUN_LABEL}={self.run_id}")
        inst = next((i for scope in (listing.get("items") or {}).values() for i in scope.get("instances", [])
                     if i.get("name") == self.name), None)
        if not inst:
            return
        self.zone = inst.get("zone", "").rsplit("/", 1)[-1]
        known = self.keep.get(KNOWN_HOSTS) or ""
        self.hostkeys = [" ".join(line.split()[1:3]) for line in known.splitlines() if len(line.split()) >= 3]
        ip = next((a.get("natIP") for n in inst.get("networkInterfaces", [])
                   for a in n.get("accessConfigs", []) if a.get("natIP")), None)
        if self.fresh_keys or not self.hostkeys or inst.get("status") != "RUNNING":
            log.info(f"deleting {self.name} in {self.zone}, run {self.run_id}: left from before")
            self._delete_quietly()
            return
        if ip:
            self._write_known_hosts(ip)
            created = inst.get("creationTimestamp")
            self._adopt(ip, datetime.datetime.fromisoformat(created).isoformat(timespec="seconds") if created else None)
            log.info(f"{self.name} in {self.zone}, run {self.run_id}: kept from before")

    def sweep(self) -> None:
        """Delete this host's VMs whose run has no broker left (a host restart, a killed broker)."""
        listing = self.compute.get("aggregated/instances", filter=f"labels.{HOST_LABEL}={self.host}")
        for scope in (listing.get("items") or {}).values():
            for inst in scope.get("instances", []):
                run = inst.get("labels", {}).get(RUN_LABEL, "")
                if not run or run == self.run_id or broker_alive(run):
                    continue
                zone = inst.get("zone", "").rsplit("/", 1)[-1]
                log.info(f"sweeping {inst['name']} in {zone}: its run {run} has no broker")
                try:
                    self.compute.call("DELETE", f"zones/{zone}/instances/{inst['name']}")
                except GceError as e:
                    log.warning(f"sweeping {inst['name']} failed: {e.message}")

    def opened(self) -> None:
        with self.state:
            self.connections += 1
            self.last_active = self.clock()

    def closed(self) -> None:
        with self.state:
            self.connections -= 1
            self.last_active = self.clock()

    def tick(self) -> None:
        """One beat of the idle watch: probe while nothing is connected, delete once idle long enough,
        and forget a VM Google deleted (its maximum run time)."""
        if not self.vm:
            return
        now = self.clock()
        with self.state:
            connected = self.connections > 0
            if connected:
                self.last_active = now
            probe = not connected and now - self.last_probe >= PROBE_EVERY
        if probe:
            self.last_probe = now
            if self.agent_busy():
                with self.state:
                    self.last_active = self.clock()
            else:
                self._check_gone()
        with self.state:
            idle = self.connections == 0 and self.clock() - self.last_active >= IDLE
        if idle and self.busy.acquire(blocking=False):
            self.busy.release()
            self.down(f"idle for {IDLE // 60} minutes", wait=False)

    def _check_gone(self) -> None:
        try:
            inst = self._instance()
        except GceError:
            return
        if inst is None or inst.get("status") in ("STOPPING", "TERMINATED"):
            log.info(f"{self.name} is gone ({inst.get('status') if inst else 'deleted'})")
            with self.busy:
                self.vm = None
            if inst:
                self._delete_quietly()


def _blocking_text(b: dict) -> str:
    return f"{b['metric']} in {b['scope']}: {b['usage']:g} of {b['limit']:g} used, {b['needed']:g} needed"


# --- the socket ------------------------------------------------------------------------------

def relay(a: socket.socket, b: socket.socket) -> None:
    """Copy both ways until both sides are done: one side's end of input is passed on as the
    other's (a half-close), and the replies still flow back."""
    def pump(src, dst):
        try:
            while data := src.recv(65536):
                dst.sendall(data)
        except OSError:
            pass
        try:
            dst.shutdown(socket.SHUT_WR)
        except OSError:
            pass
    t = threading.Thread(target=pump, args=(b, a), daemon=True)
    t.start()
    pump(a, b)
    t.join()


def serve(broker: Broker, listening: socket.socket) -> socketserver.ThreadingUnixStreamServer:
    """The broker's server on `listening`, a socket listening already (the sandbox service's, SEC-82):
    it binds none itself."""
    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            line = self.rfile.readline(65536)
            try:
                request = json.loads(line)
                if not isinstance(request, dict):
                    raise ValueError
            except ValueError:
                return self._answer({"error": "request", "message": "one JSON object per connection"})
            if request.get("op") == "ssh":
                return self._ssh()
            self._answer(broker.handle(request))

        def _answer(self, body: dict):
            self.wfile.write(json.dumps(body).encode() + b"\n")
            self.wfile.flush()

        def _ssh(self):
            vm = broker.vm
            if not vm:
                return self._answer({"error": "no-vm", "message": "this sandbox has no VM: run `vm up` first"})
            try:
                upstream = socket.create_connection((vm["ip"], broker.ssh_port), timeout=TIMEOUT)
                upstream.settimeout(None)
            except OSError as e:
                return self._answer({"error": "gce", "message": f"the VM's SSH did not answer: {e}"})
            broker.opened()
            try:
                self._answer({"ok": True})
                relay(self.connection, upstream)
            finally:
                upstream.close()
                broker.closed()

    server = socketserver.ThreadingUnixStreamServer(None, Handler, bind_and_activate=False)
    server.socket.close()
    server.socket = listening
    server.server_address = listening.getsockname()
    server.daemon_threads = True
    return server


def services_of(fd: int):
    """The credentials service and the plugin data service as the plugin of the run, its token read
    from descriptor `fd` (SVC-32), through the service interface's client half (this checkout's):
    (credentials, data), (None, None) without one."""
    if fd < 0:
        return None, None
    with os.fdopen(fd, "rb") as f:
        token = f.read().decode().strip()
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "src"))
    from interfaces.service.host.credentials import Credentials
    from interfaces.service.host.plugin_data import PluginData
    return Credentials(token), PluginData(token)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--socket-fd", type=int, required=True, help="the listening socket the sandbox service made (SBX-06)")
    p.add_argument("--run-id", required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--region", required=True, help="the VM goes in the first of its zones with room")
    p.add_argument("--machine-type", default="n2-standard-4")
    p.add_argument("--image", default="projects/debian-cloud/global/images/family/debian-12")
    p.add_argument("--disk-gb", type=int, default=50)
    p.add_argument("--disk-type", default="pd-balanced")
    p.add_argument("--network", default="default")
    p.add_argument("--subnetwork", default="")
    p.add_argument("--service-account", default="")
    p.add_argument("--credential-file", default="")
    p.add_argument("--vm-service-account", default="", help="attached to the VM (default: none)")
    p.add_argument("--owner-pid", type=int, default=0, help="the run's process (its host stage's): the run ends with it")
    p.add_argument("--token-fd", type=int, required=True, help="a descriptor the plugin's token is on: the agent's key goes to "
                                                               "the credentials service with it (/run/credentials); its keys, "
                                                               "known_hosts, log and chip to the plugin data service (the run's entries)")
    p.add_argument("--api", default=os.environ.get("GCP_VM_API", API), help=argparse.SUPPRESS)
    p.add_argument("--ssh-port", type=int, default=int(os.environ.get("GCP_VM_SSH_PORT", 22)), help=argparse.SUPPRESS)
    args = p.parse_args(argv)

    listening = socket.socket(fileno=args.socket_fd)
    credentials, data = services_of(args.token_fd)
    if data is not None:
        log.to.append(data)
    try:
        token = google_token(args.service_account, args.credential_file)
        token()
    except Exception as e:  # noqa: BLE001 - google-auth's errors are many; each ends the start the same way
        log.error(f"no Google token{' for ' + args.service_account if args.service_account else ''} "
            f"(gcloud auth application-default login? roles/iam.serviceAccountTokenCreator?): {e}")
        return 2
    try:
        broker = Broker(Compute(args.project, token, args.api), run_id=args.run_id, region=args.region,
                        machine_type=args.machine_type, image=args.image, disk_gb=args.disk_gb,
                        disk_type=args.disk_type, network=args.network, subnetwork=args.subnetwork,
                        keep=Entries(data), vm_service_account=args.vm_service_account,
                        service_account=args.service_account, ssh_port=args.ssh_port,
                        credentials=credentials, data=data)
    except Exception as e:  # noqa: BLE001 - the plugin data service's refusal, or its being out of reach
        log.error(f"the run's keys cannot be kept in the plugin data service: {getattr(e, 'message', None) or e}")
        return 2
    broker.announce()
    try:
        broker.resume()
    except GceError as e:
        log.error(f"{e.message if e.reason == 'unreachable' else 'Compute Engine refused: ' + e.message}")
        return 2

    server = serve(broker, listening)
    stop = threading.Event()

    def end(why: str):
        if not stop.is_set():
            stop.set()
            broker.down(why, wait=False)  # the run is ending: send the delete, do not hold it up
            threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=end, args=("the run ended",)).start())

    def watch():
        threading.Thread(target=lambda: _quietly(broker.sweep), daemon=True).start()
        while not stop.wait(TICK):
            if args.owner_pid and not _alive(args.owner_pid):
                end("the run's process is gone")
                return
            _quietly(broker.tick)

    threading.Thread(target=watch, daemon=True).start()
    log.info(f"serving {args.run_id}'s VM ({args.machine_type} in {args.region}, project {args.project})")
    server.serve_forever()
    server.server_close()
    return 0


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


_failing = {}  # what the watch calls, each a repeated operation (LOG-34..LOG-36)


def _quietly(fn, *args) -> None:
    try:
        fn(*args)
    except Exception as e:  # noqa: BLE001 - the watch outlives any one failed call
        _failing.setdefault(fn, Repeated(log, f"the idle watch's {getattr(fn, '__name__', fn)}")).failed(
            str(e) or "no reason given", "tried again at its next beat")  # LOG-34, LOG-35
        return
    if fn in _failing:
        _failing[fn].succeeded()  # LOG-36


if __name__ == "__main__":
    sys.exit(main())
