"""gcp-vm in a run's start (REQUIREMENTS.md › Plugins › gcp-vm › Broker's VM-58, VM-97, VM-111..VM-117,
› VM and agent tools' VM-51; SECURITY.md › Plugins › gcp-vm): the settings the VM is made from, what
stops a run before its broker starts, the broker's identity, what the container gets, and what the
run keeps on the host (SEC-73, SEC-82, VM-106, DATA-10)."""
import pathlib
import json
import os
import stat

import pytest
from common.host import Die
from interfaces.driver.host import auth as host_auth
from acceptance.services import ask
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
SA = "vms@p.iam.gserviceaccount.com"
VM_SA = "reader@p.iam.gserviceaccount.com"
MANIFEST = json.loads((REPO / "plugins/gcp-vm/plugin.json").read_text())


def configured(gcp, sb, auth: dict, group: dict, project: dict) -> dict:
    """The project's settings (gcp-vm on) and auth.json, the authentications' fields filled in as run.sh does."""
    path = sb.tmp / "auth.json"
    path.write_text(json.dumps(auth))
    path.chmod(0o600)
    sb.config({"plugins": {"gcp-vm": {"enabled": True, **group, **project}}})
    env = {"SANDBOX_SETTINGS_DIR": str(sb.tmp), "GCP_VM_AUTH": group.get("auth", ""), "GCP_VM_VM_AUTH": group.get("vmAuth", "")}
    host_auth.apply_auth(env, [("gcp-vm", MANIFEST["settings"])])
    return {k: v for k, v in env.items() if v}


# --- VM-51: the settings --------------------------------------------------------------------------

def test_VM_51_the_defaults(gcp, sb):
    """VM-51: machineType n2-standard-4, diskSizeGb 50, Debian 12 (VM-95), network default; the project
    from the service account's address."""
    env = configured(gcp, sb, {"vms": {"type": "gcp-service-account", "serviceAccount": SA}},
                     {"auth": "vms", "region": fake.REGION}, {})
    gcp.hosted("gcp-vm", **env)
    assert gcp.vm("up").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["machineType"].endswith("/machineTypes/n2-standard-4")
    params = body["disks"][0]["initializeParams"]
    assert str(params["diskSizeGb"]) == "50" and params["sourceImage"] == "projects/debian-cloud/global/images/family/debian-12"
    assert body["networkInterfaces"][0]["network"].endswith("/networks/default")
    assert body["serviceAccounts"] == []
    assert all(p.startswith("/projects/p") for _, p in gcp.gce.calls)


def test_VM_51_the_projects_settings_and_the_groups(gcp, sb, mcp):
    """VM-51: machineType, diskSizeGb, image and briefing from the project's settings; auth, region,
    project, subnetwork and vmAuth from the project group's."""
    env = configured(gcp, sb, {"vms": {"type": "gcp-service-account", "serviceAccount": "vms@other-one.iam.gserviceaccount.com"},
                               "reader": {"type": "gcp-service-account", "serviceAccount": VM_SA}},
                     {"auth": "vms", "region": fake.REGION, "project": "p", "subnetwork": "vms", "vmAuth": "reader"},
                     {"machineType": "n2-standard-8", "diskSizeGb": 100, "image": "projects/p/global/images/win",
                      "briefing": "The image is gs://b/win.qcow2."})
    group = json.loads((sb.tmp / "groups" / "test.json").read_text())["plugins"]["gcp-vm"]
    assert {"auth", "region", "project", "subnetwork", "vmAuth"} <= set(group)
    assert not {"machineType", "diskSizeGb", "image", "briefing"} & set(group)
    stage = gcp.hosted("gcp-vm", **env)
    assert gcp.vm("up").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["machineType"].endswith("/machineTypes/n2-standard-8")
    params = body["disks"][0]["initializeParams"]
    assert str(params["diskSizeGb"]) == "100" and params["sourceImage"] == "projects/p/global/images/win"
    assert body["networkInterfaces"][0]["subnetwork"].endswith(f"regions/{fake.REGION}/subnetworks/vms")
    assert [a["email"] for a in body["serviceAccounts"]] == [VM_SA]
    assert all(p.startswith("/projects/p") for _, p in gcp.gce.calls)
    passed = dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))
    tools = mcp(**passed).send("tools/list")["tools"]
    assert all("The image is gs://b/win.qcow2." in t["description"] for t in tools)


def test_VM_51_the_project_from_the_authentications_project(gcp, sb):
    """VM-51: no `project`: the `auth` authentication's `project`, before its service account's address."""
    env = configured(gcp, sb, {"vms": {"type": "gcp-service-account", "project": "p",
                                       "serviceAccount": "vms@other-one.iam.gserviceaccount.com"}},
                     {"auth": "vms", "region": fake.REGION, "network": "vpc"}, {})
    gcp.hosted("gcp-vm", **env)
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.bodies[NAME]["networkInterfaces"][0]["network"].endswith("/networks/vpc")
    assert all(p.startswith("/projects/p") for _, p in gcp.gce.calls)


# --- what stops a run before its broker starts --------------------------------------------------

@pytest.mark.parametrize("req,env,message", [
    ("VM-111", {"GCP_VM_SERVICE_ACCOUNT": "me@example.com"}, "vms"),
    ("VM-111", {"GCP_VM_SERVICE_ACCOUNT": ""}, "vms"),
    ("VM-112", {"GCP_VM_REGION": "europe-west4-a"}, "group"),
    ("VM-112", {"GCP_VM_REGION": ""}, "group"),
    ("VM-113", {"GCP_VM_SERVICE_ACCOUNT": "x@developer.gserviceaccount.com"}, "project"),
    ("VM-114", {"GCP_VM_CREDENTIAL_FILE": "/nonexistent/credentials.json"}, "upload"),
    ("VM-115", {"GCP_VM_VM_AUTH": "reader", "GCP_VM_SERVICE_ACCOUNT_VM": "reader@example.com"}, "reader"),
    ("VM-115", {"GCP_VM_VM_AUTH": "reader"}, "reader"),
])
def test_VM_111_to_VM_115_a_run_whose_settings_cannot_work_stops_before_its_broker(gcp, capfd, req, env, message):
    """VM-111..VM-115: the run stops with an error message, and no broker started."""
    with pytest.raises(Die):
        gcp.start(**env)
    err = capfd.readouterr().err
    assert "gcp-vm" in err and message in err, (req, err)
    assert "broker.json" not in gcp.entries() and gcp.gce.calls == [], req


def test_VM_97_no_ssh_on_the_host_stops_the_run_before_its_broker(gcp, sb, capfd, tmp_path):
    """VM-97"""
    bare = tmp_path / "no-ssh"
    bare.mkdir()
    for d in sb.env["PATH"].split(os.pathsep):
        for tool in os.scandir(d) if os.path.isdir(d) else []:
            if tool.name != "ssh" and not os.path.lexists(bare / tool.name):
                os.symlink(tool.path, bare / tool.name)
    with pytest.raises(Die):
        gcp.start(PATH=str(bare))
    assert "ssh" in capfd.readouterr().err
    assert "broker.json" not in gcp.entries() and gcp.gce.calls == []


# --- VM-116, VM-117: a broker that cannot start -----------------------------------------------

def test_VM_116_VM_117_a_broker_without_its_google_token_stops_the_run_with_its_log(gcp, sb, capfd):
    """VM-116: no access token, the cause named; VM-117: the run stops with the broker's log."""
    (sb.tmp / "stub/google/auth/__init__.py").write_text(
        "class _Creds:\n    token, valid = None, False\n"
        "    def refresh(self, request): raise RuntimeError('Reauthentication is needed: gcloud auth application-default login')\n"
        "def default(scopes=None):\n    return _Creds(), 'p'\n")
    with pytest.raises(Die):
        gcp.start()
    assert "Reauthentication is needed" in capfd.readouterr().err


def test_VM_116_VM_117_compute_engine_refusing_the_resume_lookup_stops_the_run(gcp, capfd):
    """VM-116: Compute Engine refuses the look for the run's VM from before (VM-84)."""
    real = gcp.gce.answer

    def refused(method, path, body, query):
        if "/aggregated/" in path:
            return 403, {"error": {"code": 403, "message": "Required 'compute.instances.list' permission for 'projects/p'",
                                   "errors": [{"reason": "forbidden"}]}}
        return real(method, path, body, query)
    gcp.gce.answer = refused
    with pytest.raises(Die):
        gcp.start()
    assert "Required 'compute.instances.list' permission" in capfd.readouterr().err


def test_VM_116_VM_117_compute_engine_out_of_reach_stops_the_run(gcp, capfd):
    """VM-116: Compute Engine cannot be reached."""
    gcp.gce.unreachable = True
    with pytest.raises(Die):
        gcp.start()
    err = capfd.readouterr().err
    assert "reach" in err.lower() and "Traceback" not in err


def test_VM_117_a_socket_that_has_not_appeared_after_30_s_stops_the_run_with_the_log(gcp, capfd):
    """VM-117: the broker hangs on Compute Engine and makes no socket: 30 s on, the run stops."""
    import threading
    import time
    gcp.gce.hold_listing = threading.Event()
    began = time.monotonic()
    with pytest.raises(Die):
        gcp.start()
    took = time.monotonic() - began
    err = capfd.readouterr().err
    assert 25 < took < 60, took
    assert "socket" in err and "serving" not in err


# --- SEC-69: the VM may not be the broker -------------------------------------------------------

def test_SEC_69_up_refuses_a_vm_carrying_the_brokers_own_account(gcp):
    """SEC-69: vmAuth's serviceAccount is auth's: `vm up` creates nothing and exits 1, saying the VM may
    not carry the broker's identity, before it lists the zones."""
    gcp.start(GCP_VM_VM_AUTH="vms", GCP_VM_SERVICE_ACCOUNT_VM=SA)
    up = gcp.vm("up")
    assert up.returncode == 1, (up.returncode, up.stderr)
    assert b"identity" in up.stderr, up.stderr
    assert gcp.gce.inserts() == [] and gcp.gce.instances == {}
    assert not [p for _, p in gcp.gce.calls if p.endswith("/zones") or "/regions/" in p], gcp.gce.calls


def test_SEC_69_only_when_a_vm_would_be_created(gcp):
    """SEC-69: status, quota and down still work; and a run that has its VM (resumed) gets it from `vm up`."""
    gcp.start(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM=VM_SA)
    assert gcp.vm("up").returncode == 0
    gcp.kill_broker()
    gcp.start(GCP_VM_VM_AUTH="vms", GCP_VM_SERVICE_ACCOUNT_VM=SA)
    assert gcp.until(lambda: gcp.status()["vm"], 10)
    up = gcp.vm("up")
    assert up.returncode == 0, up.stderr
    assert gcp.vm("quota").returncode == 0
    assert gcp.vm("down").returncode == 0
    assert gcp.status() == {"vm": None}


# --- VM-59, VM-101, VM-107: the identities ------------------------------------------------------

STUB_LOG = '''
import json, os
def note(**kw):
    with open(os.environ["GOOGLE_STUB_LOG"], "a") as fh:
        fh.write(json.dumps(kw) + "\\n")
'''


@pytest.mark.parametrize("credential", [False, True])
def test_VM_59_the_broker_acts_as_the_auth_authentication(gcp, sb, tmp_path, credential):
    """SECURITY.md VM-59: its token minted with the entry's credentialFile where set, else as your
    application default credentials impersonating its serviceAccount."""
    auth = sb.tmp / "stub/google/auth"
    (auth / "note.py").write_text(STUB_LOG)
    (auth / "impersonated_credentials.py").write_text(
        "from google.auth import _Creds\nfrom google.auth.note import note\n"
        "def Credentials(**kw):\n    note(impersonated=kw.get('target_principal'))\n    return _Creds()\n")
    (auth / "identity_pool.py").write_text(
        "from google.auth import _Creds\nfrom google.auth.note import note\n"
        "class Credentials:\n    @staticmethod\n    def from_file(path, scopes=None):\n"
        "        note(credential_file=path)\n        return _Creds()\n")
    log = tmp_path / "google.log"
    sb.env["GOOGLE_STUB_LOG"] = str(log)
    env = {}
    if credential:
        file = tmp_path / "wif.json"
        file.write_text("{}")
        env["GCP_VM_CREDENTIAL_FILE"] = str(file)
    gcp.start(**env)
    assert gcp.vm("up").returncode == 0
    said = [json.loads(line) for line in log.read_text().splitlines()]
    if credential:
        assert {"credential_file": str(file)} in said, said
    else:
        assert {"impersonated": SA} in said, said


def test_VM_101_VM_107_the_container_gets_the_brokers_socket_alone_and_no_google_identity(gcp):
    """SECURITY.md VM-101: the broker's socket alone, mounted read-only at /run/gcp-vm/vm.sock;
    VM-107: no Google identity of the agent's own (and the VM has none without vmAuth)."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    mounts = [e.split(":", 3)[1:] for e in stage.spec.entries if e.startswith("mount:")]
    # VM-73 adds the agent's own key, read-only in /run/credentials: the agent's, not the broker's
    creds = [m for m in mounts if m[1] == "/run/credentials"]
    others = [m for m in mounts if m[1] != "/run/credentials"]
    assert len(others) == 1 and len(creds) <= 1, mounts
    mode, target, source = others[0]
    assert mode == "ro" and target == "/run/gcp-vm"
    assert os.listdir(source) == ["vm.sock"] and stat.S_ISSOCK(os.stat(os.path.join(source, "vm.sock")).st_mode)
    key = gcp.vm("key").stdout.decode()
    for mode, _, source in creds:
        assert mode == "ro", creds
        files = [p for p in pathlib.Path(source).rglob("*") if p.is_file()]
        assert all(p.read_text() == key for p in files), "something but the agent's key is in /run/credentials"
    text = "\n".join(e for e in stage.spec.entries if ":/run/credentials:" not in e)
    assert SA not in text and "ed25519" not in text and "credential" not in text.lower()
    assert gcp.gce.bodies[NAME]["serviceAccounts"] == []


# --- SEC-73, VM-106, SEC-82, DATA-10: what the run keeps on the host -------------------------------

def entry_path(sb, run: str, key: str) -> str:
    """The file the plugin data service keeps gcp-vm's entry of the run in (DATA-04), as gcp-vm's
    polling job asks for it (DATA-05)."""
    said = ask(sb.home, "path", {"scope": "run", "key": key, "run": run}, "plugin:gcp-vm")
    assert isinstance(said, dict) and "ok" in said, f"DATA-04: the path of {run}'s {key}: {said}"
    return said["ok"]


def test_SEC_73_DATA_12_the_runs_keys_host_keys_and_log_are_its_entries_only_the_user_reads(gcp, sb, short_tmp):
    """SEC-73, DATA-12: after `vm up`, gcp-vm's entries of the run in the plugin data service hold the
    run's SSH key, the VM's host key and the broker's log `broker.log`, each in a file of mode 0600; the
    run's exit hook removes them all; nothing of gcp-vm's under TMPDIR (no $TMPDIR/gcp-vm-<uid>)."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    key = gcp.vm("key").stdout.decode()
    entries = gcp.entries()
    texts = {k: v if isinstance(v, str) else json.dumps(v) for k, v in entries.items()}
    assert any("PRIVATE KEY" in t and t.strip() == key.strip() for t in texts.values()), \
        f"SEC-73: the run's SSH key is not among its entries of the plugin data service: {sorted(entries)}"
    blob = gcp.gce.hostkeys[0].split()[1]
    assert any(blob in t for t in texts.values()), \
        f"SEC-73: the VM's host key is not among the run's entries of the plugin data service: {sorted(entries)}"
    assert "broker.log" in entries, f"SEC-73: the broker's log is not the run's entry broker.log: {sorted(entries)}"
    run = gcp.service_run()
    for k in entries:
        mode = stat.S_IMODE(os.stat(entry_path(sb, run, k)).st_mode)
        assert mode == 0o600, f"DATA-12: the run's entry {k} is kept in a file of mode {oct(mode)}"
    stage.finish()
    assert gcp.entries() == {}, f"SEC-73: the run's exit hook left its entries {sorted(gcp.entries())}"
    left = sorted(str(p) for p in short_tmp.glob(f"gcp-vm-{os.getuid()}*"))
    assert left == [], f"SEC-73: gcp-vm keeps the run's files under TMPDIR: {left}"


def test_VM_106_the_brokers_log_is_the_runs_entry_broker_log(gcp):
    """VM-106: the broker logs to the run's entry `broker.log` of the plugin data service while it
    runs; the run's exit hook removes it with the run's other entries (SEC-73)."""
    stage = gcp.start()
    try:
        assert gcp.vm("up").returncode == 0
        assert gcp.until(lambda: gcp.entries().get("broker.log"), 10), \
            f"VM-106: no lines of the broker's in the run's entry broker.log: {sorted(gcp.entries())}"
    finally:
        stage.finish()
    assert "broker.log" not in gcp.entries(), "VM-106: the run's entry broker.log outlived the run"


def test_SEC_82_SBX_06_PLG_54_the_brokers_socket_is_the_sandbox_services(gcp, sb):
    """SEC-82, SBX-06, PLG-54: the socket mounted read-only at /run/gcp-vm is one the sandbox service
    made: its directory is the run's own in the sandbox service's directory, holds `vm.sock` alone (a
    socket, mode 0600), and is gone once the run closed."""
    stage = gcp.start()
    mounted = gcp.mount()
    assert mounted is not None, f"VM-101: no mount at /run/gcp-vm: {stage.spec.entries}"
    mode, source = mounted
    sessions = (sb.home / ".local/state/claude-sandbox/sessions").resolve()
    assert source.resolve().is_relative_to(sessions), \
        f"SEC-82: the broker's socket is in {source}, not one the sandbox service made in {sessions}"
    assert mode == "ro", mounted
    assert os.listdir(source) == ["vm.sock"], os.listdir(source)
    st = os.stat(source / "vm.sock")
    assert stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600, f"SBX-06: vm.sock's mode {oct(st.st_mode)}"
    assert gcp.vm("status").returncode == 0, "the broker does not answer on the sandbox service's socket"
    stage.finish()
    assert not source.exists(), f"SBX-06: the run's socket directory {source} outlived the run"


SERVICES = {"plugin-data", "credentials", "sessions", "agent"}  # the services' directories (SVC-10)


def written(sb, short_tmp) -> set:
    """Every path under TMPDIR and HOME but the services' directories in .local/state/claude-sandbox/."""
    found = set(short_tmp.rglob("*"))
    state = sb.home / ".local/state/claude-sandbox"
    for p in sb.home.rglob("*"):
        if p.is_relative_to(state) and p != state and p.relative_to(state).parts[0] in SERVICES:
            continue
        found.add(p)
    return found


def test_DATA_10_gcp_vm_writes_no_file_on_the_host_itself(gcp, sb, short_tmp):
    """DATA-10: through a run's start, `vm up`, `vm down` and its end, gcp-vm writes nothing under
    TMPDIR nor under HOME but in the services' directories (its keys, known hosts, pid file and log
    are entries of the plugin data service, its socket the sandbox service's)."""
    before = written(sb, short_tmp)
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    during = written(sb, short_tmp) - before
    assert gcp.vm("down").returncode == 0
    stage.finish()
    after = written(sb, short_tmp) - before
    new = sorted(str(p) for p in during | after)
    assert new == [], f"DATA-10: gcp-vm wrote on the host itself: {new}"


def test_VM_86_VM_87_the_vm_has_no_service_account_but_vmAuths_with_the_cloud_platform_scope(gcp):
    """VM-86: none by default; VM-87: vmAuth's serviceAccount, with the cloud-platform scope."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.bodies[NAME]["serviceAccounts"] == []
    assert gcp.vm("down").returncode == 0
    gcp.start(GCP_VM_VM_AUTH="reader", GCP_VM_SERVICE_ACCOUNT_VM=VM_SA)
    assert gcp.vm("up").returncode == 0
    assert gcp.gce.bodies[NAME]["serviceAccounts"] == [
        {"email": VM_SA, "scopes": ["https://www.googleapis.com/auth/cloud-platform"]}]
