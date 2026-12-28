"""The gcp-vm plugin's host side. Starts this run's VM broker (host/broker.py) in a container of its own
(SBX-38), which the agent's reaches at its address with a secret, and has nothing else of (SBX-39, VM-101): the identity
that creates VMs stays in the broker, so
the agent gets one VM, through `vm up`, and no way to make another or past the quota.

    on_start      the run's broker, serving the agent at the port PORT of `gcp-vm`, and the agent's key for its VM in
                  /run/credentials while the VM exists (VM-73: the broker puts it with the
                  credentials service, as this plugin of the run); what it keeps (its keys, the VM's
                  host keys, its log broker.log, broker.json) the run's entries of the plugin data
                  service (SEC-73, DATA-10). As the session ends the sandbox service tells it to end (it deletes the VM);
                  the exit hook waits for that and removes the run's entries, keys and all
    vms           each run's VM, while it exists, as a chip on its session (`live` items, every 2 s):
                  the run's entry `items` in the plugin data service, which the broker puts (DATA-09)

GCP_VM_SERVICE_ACCOUNT, GCP_VM_AUTH_PROJECT and GCP_VM_CREDENTIAL_FILE are filled from the
gcp-service-account authentication GCP_VM_AUTH names; GCP_VM_SERVICE_ACCOUNT_VM, the VM's own, from
the one GCP_VM_VM_AUTH (vmAuth) names, if any.
"""
import json
import os
import re
import threading
import time

from common.host import failed_command, say, stamped, warn

PORT = 7022  # where the broker serves the agent, in its own container (SEC-82); bin/vm knows it too
READY = 30  # seconds the broker has to say it serves on its port once started (VM-117)
LOOK = 0.2  # seconds between two looks at whether it runs, as somebody waits for it
WATCH = 2.0  # and as nobody does
ENDS = 40  # seconds the exit hook waits for the broker's end at most: more than it has (30 from the session's end on, SBX-38)
# The files of the run's plan it goes by (VM-59): the authentication's credentialFile, or your application default credentials (USR-11).
FILES = ("GCP_VM_CREDENTIAL_FILE", "GOOGLE_APPLICATION_CREDENTIALS")
LIVE = 2  # seconds between two looks at the runs' VMs: what comes and goes within seconds
SERVICE_ACCOUNT = re.compile(r"[^@\s]+@[^@\s]+\.gserviceaccount\.com")
REGION = re.compile(r"[a-z]+-[a-z]+[0-9]+")
MACHINE_TYPE = "n2-standard-4"
ITEMS = "items"  # the run's entry in the plugin data service the broker keeps its VM's chip in (DATA-09)
BROKER_ENTRY = "broker.json"  # the run's entry the broker says with that the run has one
BROKERS = "brokers/"  # the plugin's own entry of each run's broker, for the other runs' brokers (VM-83)
LOG = "broker.log"  # the run's entry the broker logs to (VM-106)
GONE = "gone"
SERVING = " serving "  # what the broker logs once it serves on its port (host/broker.py's main)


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

    # A broker of this run from before is gone (VM-58, SBX-26).
    args = ["--listen", str(PORT), "--run-id", env["RUN_ID"], "--project", project, "--region", region, "--service-account", account]
    for flag, name in (("--credential-file", "GCP_VM_CREDENTIAL_FILE"), ("--machine-type", "GCP_VM_MACHINE_TYPE"),
                       ("--disk-gb", "GCP_VM_DISK_GB"), ("--image", "GCP_VM_IMAGE"), ("--network", "GCP_VM_NETWORK"),
                       ("--subnetwork", "GCP_VM_SUBNETWORK")):
        if env.get(name):
            args += [flag, env[name]]
    if vm_auth:
        args += ["--vm-service-account", env["GCP_VM_SERVICE_ACCOUNT_VM"]]

    # The agent's key for each VM goes to the credentials service while the VM exists (VM-73); its own
    # keys, the VM's host keys, its log (broker.log) and its chip to the plugin data service, the run's
    # entries (SEC-73, VM-106, DATA-09, DATA-10), as this plugin of the run: its container is handed the token (SBX-38).
    served_before = broker_log(run).count(SERVING)
    broker = run.start_process("broker", ["host/broker.py", *args], files=FILES, serves=PORT)
    stopping = threading.Event()

    def stop():
        """The run is over, and the broker was told so: it sends the VM's deletion and goes (VM-81). The run's entries, keys and log and all, go after
        it, which writes them (SEC-73)."""
        stopping.set()
        until = time.monotonic() + ENDS
        while _ended(run, broker) is None and time.monotonic() < until:
            time.sleep(LOOK)
        _no_broker(run)
        _forget(run)
    run.on_exit(stop)

    # It serves once it says so in its log (its resume of the run's VM done, VM-84): a line more than
    # the log held before it started (a broker of the run's before may have said it too).
    deadline = time.monotonic() + READY
    while broker_log(run).count(SERVING) <= served_before:
        if (code := _ended(run, broker)) is not None:
            run.die(f"the broker exited during startup (status {code}).\n{broker_log(run)}{_last_lines(run, broker)}")
        if time.monotonic() > deadline:
            run.die(f"the broker did not answer on its port {PORT} in {READY} s.\n{broker_log(run)}{_last_lines(run, broker)}")
        time.sleep(LOOK)

    def watch():
        """LOG-25: the broker exiting on its own with a status other than 0, logged in broker.log
        with its last lines; LOG-05: its user warned."""
        while (code := _ended(run, broker)) is None:
            if stopping.wait(WATCH):
                return
        if stopping.is_set() or code == GONE:  # the session's end
            return
        said = failed_command([f"run {env['RUN_ID']}: the broker"], code, _last_lines(run, broker))
        _no_broker(run)
        if code == 0:
            return
        try:
            run.data.append("run", LOG, stamped("info", "gcp-vm", said))
        except Exception:  # noqa: BLE001 - the service gone: the user is warned all the same (LOG-33's aside)
            pass
        warn("gcp-vm", f"the broker exited (status {code}): the run's VM is no longer created or deleted for it "
                       f"(log: the run's entry {LOG} of the plugin data service)")
    threading.Thread(target=watch, daemon=True, name="broker").start()

    machine_type = env.get("GCP_VM_MACHINE_TYPE") or MACHINE_TYPE
    run.pass_value("GCP_VM_MACHINE_TYPE", machine_type)
    if env.get("GCP_VM_BRIEFING"):
        run.pass_value("GCP_VM_BRIEFING", env["GCP_VM_BRIEFING"])
    say(f"☁️  gcp-vm: one {machine_type} VM on demand in {project}/{region} (log: the run's entry {LOG} "
          "of the plugin data service)")


def _ended(run, broker: str) -> int | str | None:
    """The exit status of the broker's container, GONE where it is there no more, or the run is not; None while it runs, or nobody can say."""
    try:
        found = run.runtime("workload.inspect", {"name": broker})
    except Exception as e:  # noqa: BLE001 - the service away, or the runtime: it is asked again
        return GONE if getattr(e, "kind", None) in ("not_found", "refused") else None
    return found["exit"] if found["state"] == "ended" else None


def _last_lines(run, broker: str) -> str:
    """The last 5 lines it printed: what it could not put in its log."""
    try:
        return run.runtime("workload.log", {"name": broker, "tail": 5}).rstrip("\n")
    except Exception:  # noqa: BLE001 - nothing to show
        return ""


def _no_broker(run) -> None:
    """The run's broker has ended: what it said of itself removed, with which its chip goes (VM-72), and its VM
    is any later broker's to delete (VM-83)."""
    for scope, key in (("run", BROKER_ENTRY), ("plugin", f"{BROKERS}{run.env['RUN_ID']}")):
        try:
            run.data.remove(scope, key)
        except Exception as e:  # noqa: BLE001 - the service gone: the run is closed there soon, which says the same
            warn("gcp-vm", f"that the run's broker has ended could not be noted: {getattr(e, 'message', None) or e}")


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

def vms(view):
    """Each run's VM while it exists, on its session: the runs' entries `items`, as the brokers last
    put them (DATA-09), each item with its `run_id`; none of a run whose broker no longer runs (its entry
    broker.json gone, or the run not open: DATA-13)."""
    found, is_open = [], view.data.runs()
    for run, keys in view.data.list("run").items():
        if ITEMS not in keys or BROKER_ENTRY not in keys or not is_open.get(run):
            continue
        try:
            listed = json.loads(view.data.get("run", ITEMS, run=run) or "[]")
        except ValueError:  # not ours to read
            continue
        found += [i for i in listed if isinstance(i, dict)] if isinstance(listed, list) else []
    return {"live": found}
