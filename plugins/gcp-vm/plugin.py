"""The gcp-vm plugin's host side. Starts this run's VM broker (host/broker.py) on YOUR machine and
hands the container nothing but its socket: the identity that creates VMs stays in the broker, so
the agent gets one VM, through `vm up`, and no way to make another or past the quota.

    on_start      the run's broker, serving on the socket the sandbox service makes and mounts
                  read-only at /run/gcp-vm (pass_socket, SEC-82), and the agent's key for its VM in
                  /run/credentials while the VM exists (VM-73: the broker puts it with the
                  credentials service, as this plugin of the run); what it keeps (its keys, the VM's
                  host keys, its log broker.log, broker.json) the run's entries of the plugin data
                  service (SEC-73, DATA-10); the exit hook stops it (it deletes the VM) and removes
                  the run's entries, keys and all
    vms           each run's VM, while it exists, as a chip on its session (`live` items, every 2 s):
                  the run's entry `items` in the plugin data service, which the broker puts (DATA-09)

GCP_VM_SERVICE_ACCOUNT, GCP_VM_AUTH_PROJECT and GCP_VM_CREDENTIAL_FILE are filled from the
gcp-service-account authentication GCP_VM_AUTH names; GCP_VM_SERVICE_ACCOUNT_VM, the VM's own, from
the one GCP_VM_VM_AUTH (vmAuth) names, if any.
"""
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

from common.host import failed_command, say, stamped, warn

READY = 30  # seconds the broker has to say it serves on its socket once started (VM-117)
LIVE = 2  # seconds between two looks at the runs' VMs: what comes and goes within seconds
SERVICE_ACCOUNT = re.compile(r"[^@\s]+@[^@\s]+\.gserviceaccount\.com")
REGION = re.compile(r"[a-z]+-[a-z]+[0-9]+")
MACHINE_TYPE = "n2-standard-4"
ITEMS = "items"  # the run's entry in the plugin data service the broker keeps its VM's chip in (DATA-09)
BROKER_ENTRY = "broker.json"  # the run's entry naming its broker's process: {"pid", "start"}
LOG = "broker.log"  # the run's entry the broker logs to (VM-106)
SERVING = " serving "  # what the broker logs once it serves on its socket (host/broker.py's main)


def register(api):
    api.on_start(start)
    api.source("vms", LIVE, vms)


# --- the run ---------------------------------------------------------------------------------------

def start(run):
    env = run.env
    account = env.get("GCP_VM_SERVICE_ACCOUNT") or ""
    if not SERVICE_ACCOUNT.fullmatch(account):
        run.die(f"authentication '{env.get('GCP_VM_AUTH') or ''}' must be a gcp-service-account with a serviceAccount (…@….iam.gserviceaccount.com).")
    region = env.get("GCP_VM_REGION") or ""
    if not REGION.fullmatch(region):
        run.die(f"'{region}' is not a region (europe-west4, say): set .plugins[\"gcp-vm\"].region in the project group's settings "
                "(it replaces zone: the VM goes in the first of the region's zones with room).")
    project = env.get("GCP_VM_PROJECT") or env.get("GCP_VM_AUTH_PROJECT") or ""
    if not project and (m := re.search(r"@([a-z0-9-]+)\.iam\.gserviceaccount\.com$", account)):
        project = m[1]
    if not project:
        run.die(f"cannot tell the project from '{account}'; set .plugins[\"gcp-vm\"].project.")
    credential = env.get("GCP_VM_CREDENTIAL_FILE") or ""
    if credential and not os.access(credential, os.R_OK):
        run.die(f"the credentialFile of authentication '{env.get('GCP_VM_AUTH') or ''}' is not readable: upload it in the sandbox settings again.")
    vm_auth = env.get("GCP_VM_VM_AUTH") or ""
    if vm_auth and not SERVICE_ACCOUNT.fullmatch(env.get("GCP_VM_SERVICE_ACCOUNT_VM") or ""):
        run.die(f"authentication '{vm_auth}' (.plugins[\"gcp-vm\"].vmAuth, the VM's) must be a gcp-service-account "
                "with a serviceAccount (…@….iam.gserviceaccount.com).")
    if not shutil.which("ssh", path=env.get("PATH")):
        run.die("the broker needs ssh (openssh-client) on this machine.")

    # A broker of this run still going (its run killed, the run resumed) ends first, and its VM with
    # it (VM-58): the run's entry broker.json names its process.
    _stop_earlier(run)
    # Its socket is the sandbox service's (SEC-82, SBX-06): made there, mounted read-only at /run/gcp-vm,
    # handed here listening; the broker serves on it and binds none itself.
    sock = run.pass_socket("vm.sock", "/run/gcp-vm")

    args = ["--socket-fd", str(sock), "--run-id", env["RUN_ID"], "--project", project, "--region", region,
            "--service-account", account, "--owner-pid", str(os.getpid())]
    for flag, name in (("--credential-file", "GCP_VM_CREDENTIAL_FILE"), ("--machine-type", "GCP_VM_MACHINE_TYPE"),
                       ("--disk-gb", "GCP_VM_DISK_GB"), ("--image", "GCP_VM_IMAGE"), ("--network", "GCP_VM_NETWORK"),
                       ("--subnetwork", "GCP_VM_SUBNETWORK")):
        if env.get(name):
            args += [flag, env[name]]
    if vm_auth:
        args += ["--vm-service-account", env["GCP_VM_SERVICE_ACCOUNT_VM"]]

    # The agent's key for each VM goes to the credentials service while the VM exists (VM-73); its own
    # keys, the VM's host keys, its log (broker.log) and its chip to the plugin data service, the run's
    # entries (SEC-73, VM-106, DATA-09, DATA-10), as this plugin of the run: its token on a descriptor
    # the broker inherits, never on its command line (SVC-32). It writes no file on the host itself.
    token = run.token_fd()
    args += ["--token-fd", str(token)]
    served_before = broker_log(run).count(SERVING)
    try:
        broker = subprocess.Popen([str(run.dir / "host/broker.py"), *args], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, pass_fds=(token, sock))
    finally:
        os.close(token)
        os.close(sock)

    # Once the container is gone: the broker deletes the VM (it sends the delete and goes; Google
    # finishes it), and the run's entries, keys and log and all, go with it (SEC-73).
    last = deque(maxlen=5)  # the last lines of its standard error (LOG-25)
    stopping = threading.Event()

    def watch():
        """LOG-25: the broker exiting on its own with a status other than 0, logged in broker.log
        with its last lines of standard error; LOG-05: its user warned."""
        for line in broker.stderr:
            last.append(line.decode("utf-8", "replace").rstrip("\n"))
        code = broker.wait()
        if code == 0 or stopping.is_set():
            return
        said = failed_command([f"run {env['RUN_ID']}: the broker"], code, "\n".join(last))
        try:
            run.data.append("run", LOG, stamped("info", "gcp-vm", said))
        except Exception:  # noqa: BLE001 - the service gone: the user is warned all the same (LOG-33's aside)
            pass
        warn("gcp-vm", f"the broker exited (status {code}): the run's VM is no longer created or deleted for it "
                       f"(log: the run's entry {LOG} of the plugin data service)")
    threading.Thread(target=watch, daemon=True, name="broker").start()

    def stop():
        stopping.set()
        broker.terminate()
        try:
            broker.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        _forget(run)
    run.on_exit(stop)

    # It serves once it says so in its log (its resume of the run's VM done, VM-84): a line more than
    # the log held before it started (a broker of the run's before may have said it too).
    deadline = time.monotonic() + READY
    while broker_log(run).count(SERVING) <= served_before:
        if broker.poll() is not None:
            stopping.set()  # its run's start ends with why: no warning besides (VM-117)
            run.die(f"the broker exited during startup.\n{broker_log(run)}")
        if time.monotonic() > deadline:
            run.die(f"the broker did not answer on its socket in {READY} s.\n{broker_log(run)}")
        time.sleep(0.1)

    machine_type = env.get("GCP_VM_MACHINE_TYPE") or MACHINE_TYPE
    run.pass_value("GCP_VM_MACHINE_TYPE", machine_type)
    if env.get("GCP_VM_BRIEFING"):
        run.pass_value("GCP_VM_BRIEFING", env["GCP_VM_BRIEFING"])
    say(f"☁️  gcp-vm: one {machine_type} VM on demand in {project}/{region} (log: the run's entry {LOG} "
          "of the plugin data service)")


def _stop_earlier(run) -> None:
    """VM-58: a broker of this run still going, as its entry broker.json names it: it ends (SIGTERM;
    it deletes its VM), waited for 10 s at most."""
    try:
        named = json.loads(run.data.get("run", BROKER_ENTRY) or "{}")
        pid, start = int(named["pid"]), named["start"]
    except (ValueError, KeyError, TypeError):
        return
    if not start or started(pid) != start:
        return
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return
    for _ in range(100):
        if started(pid) != start:
            return
        time.sleep(0.1)


def _forget(run) -> None:
    """SEC-73: every entry gcp-vm keeps of the run (its keys, the VM's host keys, its log, its broker,
    its chip) removed."""
    try:
        for key in run.data.list("run"):
            run.data.remove("run", key)
    except Exception as e:  # noqa: BLE001 - the service gone: the entries go with the run (forget_run)
        warn("gcp-vm", f"the run's entries stay until the run is deleted: {getattr(e, 'message', None) or e}")


def broker_log(run) -> str:
    try:
        return run.data.get("run", LOG) or ""
    except Exception:  # noqa: BLE001 - nothing to show
        return ""


# --- the project's view ----------------------------------------------------------------------------

def started(pid) -> str | None:
    """When process `pid` started (its stat's starttime), None where it does not run."""
    try:
        fields = Path(f"/proc/{int(pid)}/stat").read_text().rsplit(")", 1)[1].split()
    except (OSError, IndexError, TypeError, ValueError):
        return None
    return None if fields[0] in ("Z", "X") else fields[19]


def broker_gone(view, run: str, keys: list) -> bool:
    """Whether the run's broker, as its entry broker.json names it, no longer runs: it no longer has
    the VM (VM-72), whatever the entry items still says (a run whose process was killed is closed on
    the plugin data service before its broker could take its chip away)."""
    if BROKER_ENTRY not in keys:
        return False
    try:
        named = json.loads(view.data.get("run", BROKER_ENTRY, run=run) or "{}")
    except ValueError:
        return False
    return not isinstance(named, dict) or started(named.get("pid")) != named.get("start")


def vms(view):
    """Each run's VM while it exists, on its session: the runs' entries `items`, as the brokers last
    put them (DATA-09), each item with its `run_id`; none of a run whose broker no longer runs."""
    found = []
    for run, keys in view.data.list("run").items():
        if ITEMS not in keys or broker_gone(view, run, keys):
            continue
        try:
            listed = json.loads(view.data.get("run", ITEMS, run=run) or "[]")
        except ValueError:  # not ours to read
            continue
        found += [i for i in listed if isinstance(i, dict)] if isinstance(listed, list) else []
    return {"live": found}
