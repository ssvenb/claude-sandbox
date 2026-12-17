"""The gcp-vm plugin's host side. Starts this run's VM broker (host/broker.py) on YOUR machine and
hands the container nothing but its socket: the identity that creates VMs stays in the broker, so
the agent gets one VM, through `vm up`, and no way to make another or past the quota.

    on_start      the run's broker, its socket mounted read-only at /run/gcp-vm, and the agent's key
                  for its VM in /run/credentials while the VM exists (VM-73: the broker puts it with the
                  credentials service, as this plugin of the run); the exit hook stops it (it deletes
                  the VM) and removes the run's directory, keys and all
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
import stat
import subprocess
import time
from pathlib import Path

LIVE = 2  # seconds between two looks at the runs' VMs: what comes and goes within seconds
SERVICE_ACCOUNT = re.compile(r"[^@\s]+@[^@\s]+\.gserviceaccount\.com")
REGION = re.compile(r"[a-z]+-[a-z]+[0-9]+")
MACHINE_TYPE = "n2-standard-4"
ITEMS = "items"  # the run's entry in the plugin data service the broker keeps its VM's chip in (DATA-09)
BROKER_ENTRY = "broker.json"  # the run's entry naming its broker's process: {"pid", "start"}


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

    # One directory per run, in one of yours that no one else can enter: it holds the SSH keys.
    root = Path(env.get("TMPDIR") or "/tmp") / f"gcp-vm-{os.getuid()}"
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = os.lstat(root)
    except OSError:
        st = None
    if st is None or stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        run.die(f"'{root}' is not yours; remove it and run again.")
    root.chmod(0o700)
    directory = root / env["RUN_ID"]
    (directory / "sandbox").mkdir(mode=0o700, parents=True, exist_ok=True)
    pid_file, log, sock = directory / "broker.pid", directory / "broker.log", directory / "sandbox/vm.sock"

    _stop_earlier(pid_file)
    sock.unlink(missing_ok=True)

    args = ["--state-dir", str(directory), "--run-id", env["RUN_ID"], "--project", project, "--region", region,
            "--service-account", account, "--owner-pid", str(os.getpid())]
    for flag, name in (("--credential-file", "GCP_VM_CREDENTIAL_FILE"), ("--machine-type", "GCP_VM_MACHINE_TYPE"),
                       ("--disk-gb", "GCP_VM_DISK_GB"), ("--image", "GCP_VM_IMAGE"), ("--network", "GCP_VM_NETWORK"),
                       ("--subnetwork", "GCP_VM_SUBNETWORK")):
        if env.get(name):
            args += [flag, env[name]]
    if vm_auth:
        args += ["--vm-service-account", env["GCP_VM_SERVICE_ACCOUNT_VM"]]

    # The agent's key for each VM goes to the credentials service while the VM exists (VM-73), and its
    # chip to the plugin data service (the run's entry items, DATA-09), as this plugin of the run: its
    # token on a descriptor the broker inherits, never on its command line (SVC-32).
    token = run.token_fd()
    args += ["--token-fd", str(token)]
    # Its log goes to a file: run.sh shares its terminal with the agent's TUI.
    try:
        with open(log, "a") as out:
            broker = subprocess.Popen([str(run.dir / "host/broker.py"), *args], stdin=subprocess.DEVNULL, stdout=out,
                                      stderr=subprocess.STDOUT, env=env, pass_fds=(token,))
    finally:
        os.close(token)
    pid_file.write_text(f"{broker.pid}\n")

    # Once the container is gone: the broker deletes the VM (it sends the delete and goes; Google
    # finishes it), and the run's directory, keys and all, goes with it.
    def stop():
        broker.terminate()
        try:
            broker.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        shutil.rmtree(directory, ignore_errors=True)
    run.on_exit(stop)

    for _ in range(300):
        if sock.is_socket():
            break
        if broker.poll() is not None:
            run.die(f"the broker exited during startup.\n{log.read_text()}")
        time.sleep(0.1)
    if not sock.is_socket():
        run.die(f"the broker's socket did not appear.\n{log.read_text()}")

    # Read-only: connecting to a socket needs no write.
    run.pass_mount(str(directory / "sandbox"), "/run/gcp-vm", "ro")
    machine_type = env.get("GCP_VM_MACHINE_TYPE") or MACHINE_TYPE
    run.pass_value("GCP_VM_MACHINE_TYPE", machine_type)
    if env.get("GCP_VM_BRIEFING"):
        run.pass_value("GCP_VM_BRIEFING", env["GCP_VM_BRIEFING"])
    print(f"☁️  gcp-vm: one {machine_type} VM on demand in {project}/{region} (log: {log})", flush=True)


def _stop_earlier(pid_file: Path) -> None:
    """A broker of this run still going (its run killed, the run resumed): it ends, and its VM with it."""
    try:
        pid = int(pid_file.read_text())
        os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError):
        return
    for _ in range(100):
        try:
            os.kill(pid, 0)
        except OSError:
            return
        time.sleep(0.1)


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
