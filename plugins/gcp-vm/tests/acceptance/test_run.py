"""gcp-vm in a run's start (REQUIREMENTS.md › Plugins › gcp-vm › Broker's VM-58, VM-111..VM-117,
› VM and agent tools' VM-51; SECURITY.md › Plugins › gcp-vm): the settings the VM is made from, what
stops a run before its broker starts, the broker's identity, what the broker's container and the agent's
get (SBX-38, SBX-39, SEC-82, SEC-115), and what the run keeps on the host (SEC-73, VM-106, DATA-10)."""
import json
import shutil
import time
import os
import re
import socket
import threading

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from common.host import Die
from interfaces.driver.host import auth as host_auth
from acceptance.google_stub import IAM, PROVIDER, Google, external, principal
from acceptance.services import run_credentials, settings_of
from support.harness import REPO, load

fake = load("plugins/gcp-vm/tests/fake_gce.py")
NAME = "sandbox-vm-abc123"
SA = "vms@p.iam.gserviceaccount.com"
VM_SA = "reader@p.iam.gserviceaccount.com"
MANIFEST = json.loads((REPO / "plugins/gcp-vm/plugin.json").read_text())


def configured(gcp, sb, auth: dict, group: dict, project: dict) -> dict:
    """The project's settings (gcp-vm on) and auth.json, the authentications' fields filled in as run.sh does."""
    path = settings_of(sb) / "auth.json"
    path.write_text(json.dumps(auth))
    path.chmod(0o600)
    for entry in auth:  # each with an uploaded credential, which Google's library, stood in for, reads nothing of
        place = settings_of(sb) / "auth-files" / entry / "credential"
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(json.dumps({"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}))
    sb.config({"plugins": {"gcp-vm": {"enabled": True, **group, **project}}})
    env = {"SANDBOX_SETTINGS_DIR": str(settings_of(sb)), "GCP_VM_AUTH": group.get("auth", ""), "GCP_VM_VM_AUTH": group.get("vmAuth", "")}
    host_auth.apply_auth(env, [("gcp-vm", MANIFEST["settings"])])
    return {k: v for k, v in env.items() if v}


# --- VM-51: the settings --------------------------------------------------------------------------

def test_VM_51_the_defaults(gcp, sb):
    """VM-51: machineType n2-standard-4, diskSizeGb 50, Debian 12 (VM-95), network default; the project
    from the service account's address."""
    env = configured(gcp, sb, {"vms": {"type": "gcp-service-account", "serviceAccount": SA}},
                     {"auth": "vms", "region": fake.REGION}, {})
    gcp.start(**env)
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
    group = json.loads((settings_of(sb) / "groups" / "test.json").read_text())["plugins"]["gcp-vm"]
    assert {"auth", "region", "project", "subnetwork", "vmAuth"} <= set(group)
    assert not {"machineType", "diskSizeGb", "image", "briefing"} & set(group)
    gcp.start(**env)
    assert gcp.vm("up").returncode == 0
    body = gcp.gce.bodies[NAME]
    assert body["machineType"].endswith("/machineTypes/n2-standard-8")
    params = body["disks"][0]["initializeParams"]
    assert str(params["diskSizeGb"]) == "100" and params["sourceImage"] == "projects/p/global/images/win"
    assert body["networkInterfaces"][0]["subnetwork"].endswith(f"regions/{fake.REGION}/subnetworks/vms")
    assert [a["email"] for a in body["serviceAccounts"]] == [VM_SA]
    assert all(p.startswith("/projects/p") for _, p in gcp.gce.calls)
    tools = mcp().send("tools/list")["tools"]
    assert all("The image is gs://b/win.qcow2." in t["description"] for t in tools)


def test_VM_51_the_project_from_the_authentications_project(gcp, sb):
    """VM-51: no `project`: the `auth` authentication's `project`, before its service account's address."""
    env = configured(gcp, sb, {"vms": {"type": "gcp-service-account", "project": "p",
                                       "serviceAccount": "vms@other-one.iam.gserviceaccount.com"}},
                     {"auth": "vms", "region": fake.REGION, "network": "vpc"}, {})
    gcp.start(**env)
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


# --- VM-116, VM-117: a broker that cannot start -----------------------------------------------

def test_VM_116_VM_117_a_broker_without_its_google_token_stops_the_run_with_its_log(gcp, sb, tmp_path, google, capfd):
    """VM-116: no access token, the cause named; VM-117: the run stops with the broker's log."""
    file = tmp_path / "credential"
    file.write_text(json.dumps({**google.login_file(), "refresh_token": "1//ended"}))
    with pytest.raises(Die):
        gcp.start(GCP_VM_CREDENTIAL_FILE=str(file))
    assert "Token has been expired or revoked." in capfd.readouterr().err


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


def stopped(capfd) -> str:
    """The error message a run was stopped with, all of it: what was said before that is no matter."""
    said = capfd.readouterr().err
    assert "❌ Plugin 'gcp-vm'" in said, said
    return said[said.index("❌ Plugin 'gcp-vm'"):]


def test_VM_117_a_broker_that_does_not_answer_on_its_port_after_30_s_stops_the_run_with_its_log(gcp, capfd):
    """VM-117: the broker hangs on Compute Engine and never answers on its port: 30 s on, not before, the run stops with a message that says so and holds the broker's log."""
    gcp.gce.hold_listing = threading.Event()
    began = time.monotonic()
    with pytest.raises(Die):
        gcp.start()
    took = time.monotonic() - began
    err = stopped(capfd)
    assert took > 25, f"VM-117: stopped after {took:.0f} s"
    assert "broker" in err and "port" in err and "30 s" in err and "Traceback" not in err, err


def test_VM_117_a_broker_that_ends_during_its_start_stops_the_run_at_once(gcp, capfd):
    """VM-117: the broker's container ends while the run waits for it (killed): the run stops with a message that says that it exited, and waits no 30 s for it: Compute Engine, on which it hangs, is never let go."""
    gcp.gce.hold_listing = threading.Event()

    def kill():
        # Killed once it asks Compute Engine for the run's VM, with its program well up.
        gcp.until(lambda: any("/aggregated/" in path for _, _, path, _ in gcp.gce.timed), 60)
        gcp.broker().kill()
    killing = threading.Thread(target=kill, daemon=True)
    killing.start()
    with pytest.raises(Die):
        gcp.start()
    killing.join(10)
    err = stopped(capfd)
    assert "exited" in err and "30 s" not in err, f"VM-117: {err}"


# --- SEC-69: the VM may not be the broker -------------------------------------------------------

def test_SEC_69_up_refuses_a_vm_carrying_the_brokers_own_account(gcp):
    """SEC-69: vmAuth's serviceAccount is auth's: `gcp up` creates nothing and exits 1, saying the VM may
    not carry the broker's identity, before it lists the zones."""
    gcp.start(GCP_VM_VM_AUTH="vms", GCP_VM_SERVICE_ACCOUNT_VM=SA)
    up = gcp.vm("up")
    assert up.returncode == 1, (up.returncode, up.stderr)
    assert b"identity" in up.stderr, up.stderr
    assert gcp.gce.inserts() == [] and gcp.gce.instances == {}
    assert not [p for _, p in gcp.gce.calls if p.endswith("/zones") or "/regions/" in p], gcp.gce.calls


def test_SEC_69_only_when_a_vm_would_be_created(gcp):
    """SEC-69: status, quota and down still work; and a run that has its VM (resumed) gets it from `gcp up`."""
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

class SaysOneToken(Google):
    """The stand-in for Google, whose service accounts' tokens are all the one that the stand-in for Compute Engine takes."""

    def _given(self, account, by):
        super()._given(account, by)
        self.access[-1]["token"] = "fake-token"
        self.principals["fake-token"] = account
        return "fake-token"


@pytest.fixture
def google(gcp, sb, credentials_service):
    """Google's own library in the broker, and the stand-in for Google behind it."""
    shutil.rmtree(sb.tmp / "stub/google")
    made = SaysOneToken(sb.tmp / "google-itself")
    sb.env.update(made.env)
    yield made
    made.close()


@pytest.mark.parametrize("kind", ["the account's own key", "another account's key", "a login", "the sandbox's own identity"])
def test_VM_59_the_broker_acts_as_the_auth_authentication(gcp, sb, tmp_path, google, kind):
    """SECURITY.md VM-59: the broker's token is of the service account that the authentication names, minted with the credential at its credentialFile variable, of whichever type (AUTH-43, USR-12), by having
    it act as that account, or directly where it is the account's own."""
    if kind == "the account's own key":
        by, credential = SA, google.key_file(SA)
    elif kind == "another account's key":
        by, credential = "minter@p.iam.gserviceaccount.com", google.key_file("minter@p.iam.gserviceaccount.com")
    elif kind == "a login":
        by, credential = "a.user@example.com", google.login_file()
    else:
        by, credential = principal("vms"), external({"file": str(tmp_path / "signed-token")})
        key, issuer = rsa.generate_private_key(public_exponent=65537, key_size=2048), f"https://{'a' * 32}.claude-sandbox.invalid"
        google.register(issuer, {"keys": [{**json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())), "kid": "1"}]})
        google.grant(SA, "vms")
        now = int(time.time())
        (tmp_path / "signed-token").write_text(jwt.encode({"iss": issuer, "sub": "vms", "aud": f"https://iam.googleapis.com/{PROVIDER}", "iat": now - 60, "exp": now + 3600}, key, "RS256", {"kid": "1"}))
    google.creators[by] = {SA}
    file = tmp_path / "credential"
    file.write_text(json.dumps(credential))
    gcp.start(GCP_VM_CREDENTIAL_FILE=str(file))
    assert gcp.vm("up").returncode == 0
    assert {(a["account"], a["by"]) for a in google.access if a["account"] == SA} == {(SA, by)}, f"VM-59: {google.access}"
    assert kind != "the account's own key" or not google.requests(IAM), "VM-59: the account was made to act as itself"


def test_VM_128_AUTH_16_a_google_authentication_names_its_service_account():
    """VM-128, AUTH-16: the type gcp-service-account requires `serviceAccount`; `project` and `credentialFile` are optional."""
    declared = MANIFEST["authTypes"]["gcp-service-account"]
    assert declared["required"] == ["serviceAccount"] and set(declared["optional"]) == {"project", "credentialFile"} and declared["secrets"] == [], f"VM-128: {declared}"


def test_VM_101_VM_107_the_container_gets_the_brokers_address_and_secret_alone_and_no_google_identity(gcp):
    """SECURITY.md VM-101: of the broker the hook hands the agent's container nothing mounted, no socket and no file, and no secret in its environment (that is the sandbox service's to hand, SBX-39);
    VM-107: no Google identity of the agent's own (and the VM has none without vmAuth)."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    assert not [e for e in stage.spec.entries if e.startswith(("mount:", "volume:"))], f"VM-101: {stage.spec.entries}"
    key = gcp.vm("key").stdout.decode()
    # VM-73 adds the agent's own key, in /run/credentials: the agent's, not the broker's
    files = {p.name: p.read_text() for p in run_credentials(stage).rglob("*") if p.is_file()}
    assert "PRIVATE KEY" in key and list(files.values()) == [key], f"not the agent's key alone is in /run/credentials: {sorted(files)}"
    others = [e for e in stage.spec.entries if not e.startswith("secret:/run/credentials:")]
    assert not [e for e in others if e.startswith("secret:")], f"VM-101: more than the agent's key: {others}"
    text = "\n".join(others)
    assert SA not in text and "ed25519" not in text and "credential" not in text.lower()
    held = gcp.broker().secret()
    assert not [name for name, value in held.items() if len(value) >= 32 and value.strip() in text], "VM-101: a secret of the broker's container is in the agent's environment"
    assert gcp.gce.bodies[NAME]["serviceAccounts"] == []


# --- SBX-38, SBX-39, SEC-82, SEC-115: the broker's container ---------------------------------------

def test_SBX_39_SEC_82_the_broker_listens_in_its_own_container_and_has_no_port_or_directory_of_the_hosts(gcp):
    """SEC-82, SBX-39, SVC-32: the broker's container is one of the plugin's process of this run, publishes no port and has mounted its secret alone; in that lie its token and a secret of 32 bytes; neither is on its command line or in its definition, which whoever may ask Docker reads.
    The agent's network, on which it answers under the plugin's name, is asked for with that name."""
    gcp.start()
    broker = gcp.broker()
    assert broker.of.startswith("gcp-vm-") and broker.run.startswith("abc123-"), broker.name
    host = broker.body["HostConfig"]
    assert not host.get("PortBindings") and not broker.body.get("ExposedPorts"), f"SEC-82: it publishes {host.get('PortBindings')}, {broker.body.get('ExposedPorts')}"
    assert [b.rsplit(":", 2)[1:] for b in host["Binds"]] == [["/run/claude-sandbox", "ro"]], f"SEC-82: it has mounted {host['Binds']}"
    held = broker.secret()
    assert re.fullmatch(r"[0-9a-f]{64}", held.get("secret", "").strip()), f"SBX-39: the secret in the broker's container: {sorted(held)}"
    assert held.get("token", "").startswith(f"plugin:gcp-vm@{broker.run}."), "SBX-38: the broker's container has not the plugin's token"
    definition = json.dumps(broker.body)
    assert held["secret"].strip() not in definition and held["token"].strip().rpartition(".")[2] not in definition, "SVC-32: a secret is in the container's definition"
    assert gcp.vm("status").returncode == 0, "the broker does not answer at its container's address"


WRONG = {"none": None, "an empty one": "", "another": "0" * 64, "its first half": 32, "one digit more": -1}


@pytest.mark.parametrize("what", WRONG)
def test_SEC_115_the_broker_carries_nothing_out_for_whoever_does_not_bring_the_secret(gcp, sb, what):
    """SEC-115: `gcp` with the broker's address and no secret, an empty one, another one, half of it, or it and one digit more: every command exits 1, no VM is made, a VM there is not deleted, its key is not given and nothing is relayed; with the right one all of it is."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    right = gcp.broker().secret()["secret"].strip()
    wrong = {32: right[:32], -1: right + "0"}.get(WRONG[what], WRONG[what])
    folder = sb.tmp / "someone-elses"
    folder.mkdir()
    if wrong is not None:
        (folder / "plugin-gcp-vm").write_text(wrong)
        (folder / "plugin-gcp-vm").chmod(0o600)
    calls = len(gcp.gce.calls)
    for op in ("status", "key", "hostkeys", "quota", "down", "proxy", "up"):
        done = gcp.vm(op, stdin=b"SSH-2.0-x\r\n", SANDBOX_HANDED=str(folder))
        assert done.returncode == 1, f"SEC-115: vm {op} with {what}: {done.returncode}, {done.stdout!r}"
        assert b"PRIVATE" not in done.stdout and b"ssh-ed25519" not in done.stdout and b"SSH-2.0-x" not in done.stdout and b"sandbox-vm" not in done.stdout, f"SEC-115: vm {op} with {what}: {done.stdout!r}"
    assert gcp.gce.calls[calls:] == [] and list(gcp.gce.instances) == [NAME], f"SEC-115: with {what} Compute Engine was asked {gcp.gce.calls[calls:]}"
    assert gcp.status()["vm"]["name"] == NAME, "the check itself: with the right secret it answers"


@pytest.mark.parametrize("first", [b'{"op": "down"}\n', b'{"op": "status", "secret": null}\n', b"[]\n", b"no JSON at all\n", b"\x16\x03\x01\x02\x00\n", b"A" * 200_000],
                         ids=["no secret in it", "null for one", "no object", "no JSON", "a TLS hello", "200 000 bytes without an end"])
def test_SEC_115_a_first_request_without_the_secret_ends_the_connection(gcp, first):
    """SEC-115: whoever reaches the broker's port and sends a first request that does not bring the secret, or is none at all: the connection is ended, nothing of the run's is said on it, and what `gcp down` would send, the secret with it, does nothing on it after that; the broker goes on."""
    gcp.start()
    assert gcp.vm("up").returncode == 0
    broker, port, ours = gcp.broker(), gcp.port_named(), gcp.sent("down")
    with socket.create_connection((broker.address, port), 30) as s:
        said = b""
        try:
            s.sendall(first)
            s.sendall(json.dumps(ours).encode() + b"\n")
        except OSError:  # it hung up by then
            pass
        try:
            while data := s.recv(65536):  # to its end: one that is held open fails with a time-out
                said += data
        except ConnectionError:
            pass
        except TimeoutError:
            pytest.fail("SEC-115: the connection is left open")
    assert NAME.encode() not in said and b"PRIVATE" not in said, f"SEC-115: {said[:300]!r}"
    assert list(gcp.gce.instances) == [NAME] and gcp.status()["vm"]["name"] == NAME


# --- SEC-73, VM-106, SEC-82, DATA-10: what the run keeps on the host -------------------------------

def test_SEC_73_DATA_12_VM_106_the_runs_keys_host_keys_and_log_are_its_entries_only_the_user_reads(gcp, sb, short_tmp):
    """SEC-73, DATA-12: after `gcp up`, gcp-vm's entries of the run in the plugin data service hold the
    run's SSH key, the VM's host key and the broker's log `broker.log`, which the service keeps for the user alone (test_plugin_data.py); the
    run's exit hook removes them all; nothing of gcp-vm's under TMPDIR (no $TMPDIR/gcp-vm-<uid>).
    VM-106: the broker logs to the run's entry `broker.log` while it runs, removed with the run's other
    entries."""
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    assert gcp.until(lambda: gcp.entries().get("broker.log"), 10), \
        f"VM-106: no lines of the broker's in the run's entry broker.log: {sorted(gcp.entries())}"
    key = gcp.vm("key").stdout.decode()
    entries = gcp.entries()
    texts = {k: v if isinstance(v, str) else json.dumps(v) for k, v in entries.items()}
    assert any("PRIVATE KEY" in t and t.strip() == key.strip() for t in texts.values()), \
        f"SEC-73: the run's SSH key is not among its entries of the plugin data service: {sorted(entries)}"
    blob = gcp.gce.hostkeys[0].split()[1]
    assert any(blob in t for t in texts.values()), \
        f"SEC-73: the VM's host key is not among the run's entries of the plugin data service: {sorted(entries)}"
    assert "broker.log" in entries, f"SEC-73: the broker's log is not the run's entry broker.log: {sorted(entries)}"
    gcp.finish(stage)
    assert gcp.entries() == {}, f"SEC-73: the run's exit hook left its entries {sorted(gcp.entries())}"
    left = sorted(str(p) for p in short_tmp.glob(f"gcp-vm-{os.getuid()}*"))
    assert left == [], f"SEC-73: gcp-vm keeps the run's files under TMPDIR: {left}"


SERVICES = {"plugin-data", "credentials", "sessions", "agent"}  # the services' directories (SVC-10)


def written(sb) -> set:
    """Every path under HOME but the services' directories in .local/state/claude-sandbox/."""
    found = set()
    state = sb.home / ".local/state/claude-sandbox"
    for p in sb.home.rglob("*"):
        if p.is_relative_to(state) and p != state and p.relative_to(state).parts[0] in SERVICES:
            continue
        found.add(p)
    return found


def test_DATA_10_gcp_vm_writes_no_file_on_the_host_itself(gcp, sb):
    """DATA-10: through a run's start, `gcp up`, `gcp down` and its end, gcp-vm writes nothing under
    HOME but in the services' directories (its keys, known hosts, pid file and log
    are entries of the plugin data service). What ssh reads from a file it has under the /tmp of the container it runs in (SVC-50), which goes with that."""
    before = written(sb)
    stage = gcp.start()
    assert gcp.vm("up").returncode == 0
    during = written(sb) - before
    assert gcp.vm("down").returncode == 0
    gcp.finish(stage)
    after = written(sb) - before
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
