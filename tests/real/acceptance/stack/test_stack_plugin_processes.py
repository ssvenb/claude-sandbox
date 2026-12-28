"""A plugin's process that outlives its hook, in a container of its own, on the services' stack (stack_host.py, stack_runs.py: a real Docker under a real systemd, runs started as every driver starts them), for step 4 of part 4.4 of stage 4: REQUIREMENTS.md › The sandbox service: SBX-14,
SBX-15, SBX-16, SBX-26, SBX-38, SBX-39, SBX-43; › The runs' networks: NET-01, NET-02, NET-04, NET-07, NET-09; › A run's plan: USR-12, USR-13, USR-16; › Service daemons: SVC-38; SBX-60; › The services' containers: STK-11; SECURITY.md: SVC-32, SEC-107, SEC-110, SEC-116, SEC-117. The first
of them, what the others rest on, is ARCHITECTURE.md's row of step 4 in "To be shown first": it needs root's broker and the runs' image, and nothing of step 4. The first such process, gcp-vm's broker: test_stack_gcp_vm.py.

The plugin `keeper` starts the processes that the run's environment asks for (KEEPER). Each is one program (KEEP), which says what becomes of it, a JSON line each time with the clock's time, on its standard output: Docker's own log of the container has it (STK-11), and once that is
gone the sandbox service, which `run.sh --log` asks (SBX-60, INST-163). What the exit hook has to say it says to the processes that are still there, over the run's network (HEARS), not to a service, which may have closed the run by then. All of it is one machine's clock, so what came first is told by the times; no time is measured but the one a requirement sets, and that only from below, which no slow machine makes false.

Pinned from ARCHITECTURE.md (part 4.4): `run.start_process(name, command, files=[…], serves=port)`, its answer the container's name, `claude-sandbox-plugin-<session>-<plugin>-<name>`; `token` and `secret` at /run/claude-sandbox of the process, `plugin-<plugin>` there of the agent."""
import json
import re
import secrets
import shlex
import time

import jwt
import pytest

from support.harness import REPO

from acceptance import google_stub, stack_host
from acceptance.services import ADDRESSES, PORTS, addresses
from acceptance.stack_host import GID, HOME, NAME, SETTINGS, SOCKET, STATE, UID, Up, answering, confined, images, kept
from acceptance.stack_stub import RUNS_IMAGE
from real.acceptance.stack.stack_runs import TOKEN, Runs, asked, container, ended, inside, lay_out, names, networks, project, secret_of, token_of
from real.acceptance.stack.test_stack_runs import GIVEN, REACHES, everywhere, members, outside  # noqa: F401  `outside`: a fixture

PROJECT, PLUGIN, PORT, HEARS = "k", "keeper", 7300, 7400
SANDBOX = "claude-sandbox-sandbox-1"
SECRET = "/run/claude-sandbox"
ACCOUNT, ENTRY = "x@p.iam.gserviceaccount.com", "g"  # the authentication that the plugin has, on the sandbox's own identity (AUTH-38, USR-12): its subject is its name
WORDS = {name: f"{name}-{secrets.token_hex(12)}" for name in ("file", "other")}  # what the files of its two other authentications hold: looked for wherever it must not be
FILE_OF = {"type": "auth", "auth": "keeper-key", "label": "a key", "description": "a key"}
MANIFEST = {"name": PLUGIN, "title": PLUGIN, "scope": "project", "priority": 60,
            "authTypes": {"gcp-service-account": json.loads((REPO / "plugins/token-auth/plugin.json").read_text())["authTypes"]["gcp-service-account"], "keeper-key": {"required": ["keyFile"], "optional": [], "secrets": []}},
            "settings": [{"key": "auth", "env": "KEEPER_AUTH", "type": "auth", "auth": "gcp-service-account", "label": "auth", "description": "auth", "fills": {"credentialFile": "KEEPER_CREDENTIAL"}},
                         {"key": "one", "env": "KEEPER_ONE", "fills": {"keyFile": "KEEPER_FILE"}, **FILE_OF}, {"key": "another", "env": "KEEPER_ANOTHER", "fills": {"keyFile": "KEEPER_OTHER"}, **FILE_OF}]}
HOOKS = r'''
import json, os, socket, time

STARTED = {}  # by the mark of each process: its container

def register(api):
    api.on_start(start)
    api.on_exit(left)

def tell(mark, **what):
    try:
        with socket.create_connection((STARTED[mark], 7400), 10) as s:
            s.sendall(json.dumps(what).encode() + b"\n")
            s.recv(1)
    except OSError:
        pass  # it has ended

def asked(run):
    return json.loads(run.env.get("KEEPER") or "[]")

def inspected(run, name):
    try:
        found = run.runtime("workload.inspect", {"name": name})
        return {"state": found["state"], "exit": found["exit"]}
    except Exception as e:
        return {"kind": getattr(e, "kind", None)}

def start(run):
    said = {"env": dict(run.env), "files": {}, "processes": {}}
    for one in asked(run):
        name = STARTED[one["mark"]] = run.start_process(one["name"], ["./keep.py", one["mark"], one["then"], str(one.get("serves", 0)), str(time.time())], **{k: one[k] for k in ("files", "serves") if k in one})
        its = said["processes"][one["name"]] = {"container": name, "at once": inspected(run, name)}
        if one["then"] == "brief":
            end = time.monotonic() + 60
            while inspected(run, name).get("state") == "running" and time.monotonic() < end:
                time.sleep(0.1)
            its["later"], its["log"] = inspected(run, name), run.runtime("workload.log", {"name": name, "tail": 2})
    for name in ("KEEPER_CREDENTIAL", "KEEPER_FILE", "KEEPER_OTHER"):
        if run.env.get(name) and os.path.isfile(run.env[name]):
            said["files"][name] = open(run.env[name]).read()
    with open("/tmp/keeper.new", "w") as f:
        json.dump(said, f)
    os.replace("/tmp/keeper.new", "/tmp/keeper.json")

def left(run):
    ran, late = time.time(), {}
    for name in ("late", *(one["name"] for one in asked(run))):
        try:
            late[name] = {"started": run.start_process(name, ["./keep.py", asked(run)[0]["mark"] + "-late", "ends", "0", "0"])}
        except Exception as e:
            late[name] = {"kind": getattr(e, "kind", None), "text": str(e)}
    for mark in STARTED:
        tell(mark, ran=ran, late=late)
'''
KEEP = r'''#!/usr/bin/env python3
"""keep.py MARK THEN PORT ASKED: `then` what a SIGTERM does: `ends` it, with status 5; `hook`: it ends, with status 6, once the run's exit hook has spoken to it; `never`: nothing. `brief`: it ends by itself at once, with status 3. PORT: it serves there, 0: nowhere. ASKED: when the hook asked for it."""
import json, os, signal, socket, sys, threading, time

mark, then, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
heard, over = threading.Event(), threading.Event()

def say(what, **more):
    print(json.dumps({"keeper": mark, "what": what, "at": time.time(), **more}), flush=True)

def hears():
    server = socket.create_server(("0.0.0.0", 7400))
    while True:
        conn, _ = server.accept()
        with conn:
            say("the hook", **json.loads(conn.makefile("r").readline()))
            heard.set()

def told(*_):
    say("told")
    over.set()

def serve():
    server = socket.create_server(("0.0.0.0", port))
    secret = open("/run/claude-sandbox/secret").read().strip()
    while True:
        conn, _ = server.accept()
        with conn:
            conn.settimeout(30)
            try:
                if conn.makefile("r").readline().strip() == secret:
                    conn.sendall(b"served\n")
            except OSError:
                pass

signal.signal(signal.SIGTERM, told)
with open("/tmp/env.new", "w") as f:
    json.dump(dict(os.environ), f)
os.replace("/tmp/env.new", "/tmp/env.json")
if port:
    threading.Thread(target=serve, daemon=True).start()
threading.Thread(target=hears, daemon=True).start()
say("began", argv=sys.argv, uid=os.getuid(), networks=sorted(os.listdir("/sys/class/net")))
if then == "brief":
    say("ends by itself")
    sys.exit(3)
while not over.wait(0.5):
    pass
if then == "ends":
    say("ends")
    sys.exit(5)
since = time.monotonic()
while then == "never":
    say("still there", after=time.monotonic() - since, networks=sorted(os.listdir("/sys/class/net")))
    time.sleep(0.5)
heard.wait()
say("ends after the hook")
sys.exit(6)
'''


@pytest.fixture(scope="module")
def host(tmp_path_factory):
    stack_host.needed()
    h, h_google = stack_host.Host(), google_stub.Google(tmp_path_factory.mktemp("google"))
    try:
        h.sh("cat >/usr/local/share/ca-certificates/of-the-test.crt && update-ca-certificates >/dev/null 2>&1", input=h_google.ca.read_text())
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        at = f"{shlex.quote(h.checkout)}/plugins/{PLUGIN}"
        h.sh(f"mkdir -p {at} && cat >{at}/plugin.py", user=NAME, input=HOOKS)
        h.sh(f"cat >{at}/plugin.json", user=NAME, input=json.dumps(MANIFEST))
        h.sh(f"cat >{at}/keep.py && chmod 755 {at}/keep.py", user=NAME, input=KEEP)
        h.committed("the plugin keeper")
        h.sh(f"umask 077 && mkdir -p {SETTINGS}/auth-files/one {SETTINGS}/auth-files/another && printf %s {WORDS['file']} >{SETTINGS}/auth-files/one/key && printf %s {WORDS['other']} >{SETTINGS}/auth-files/another/key", user=NAME)
        h.sh(f"umask 077 && cat >{SETTINGS}/auth.json", user=NAME, input=json.dumps({"tok": {"type": "claude-token", "token": TOKEN}, ENTRY: {"type": "gcp-service-account", "serviceAccount": ACCOUNT},
                                                                                   "one": {"type": "keeper-key"}, "another": {"type": "keeper-key"}}))
        project(h, PROJECT, {PLUGIN: {"enabled": True, "auth": ENTRY, "one": "one", "another": "another"}})
        h.installed = h.install("--env", "HTTPS_PROXY", env={"HTTPS_PROXY": h_google.url, "NO_PROXY": "*"})  # by which install.sh itself is not to go
        h.google = h_google
        h.registered = asked(h, "credentials", "google", provider=google_stub.PROVIDER) if h.installed.status == 0 else None
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()
        h_google.close()


def asks(then: str, name: str = "p", **more) -> dict:
    return {"name": name, "then": then, "mark": secrets.token_hex(6), **more}


def start(stack, *processes: dict, run=None, resume: bool = False, env=None, up: bool = True):
    """A run whose plugin starts these processes: its session, up, with `.processes`."""
    s = stack.runs.start(run, project=PROJECT, resume=resume, env={**(env or {}), "KEEPER": json.dumps(processes)})
    s.processes = {p["name"]: p for p in processes}
    if up:
        s.up()
    return s


def of(s, name: str = "p") -> str:
    """The name of the container of the session's process `name`."""
    return f"claude-sandbox-plugin-{s.id}-{PLUGIN}-{name}"


def hook(host, s) -> dict:
    """What the plugin's hook found."""
    return inside(host, s.executor, "print(open('/tmp/keeper.json').read())")


def logged(host, s) -> str:
    """The logs of the session's containers, as `run.sh --log` prints them (INST-163), also of those that are gone (SBX-60)."""
    done = host.run(f"cd / && {shlex.quote(host.checkout)}/run.sh --log {s.id}", user=NAME)
    assert done.status == 0, f"INST-163, SBX-60: exit status {done.status}: {done.said[-800:]}"
    return done.said


def told(host, s, name: str = "p", what: str = "") -> list[dict]:
    """What the process printed, in its order: as Docker's own log has it while its container is there, and as the sandbox service kept it once that is gone."""
    mark = s.processes[name]["mark"]
    there = host.run(f"docker logs {of(s, name)} 2>&1")
    return [e for e in entries(there.said if there.status == 0 else logged(host, s), mark) if what in ("", e["what"])]


def entries(log: str, mark: str) -> list[dict]:
    """What the process of that mark says in the text."""
    lines = [line.strip() for line in log.splitlines() if mark in line]
    return [e for e in (json.loads(line) for line in lines if line.startswith("{")) if e.get("keeper") == mark]


def left(host, s, but=()) -> list[str]:
    """What there still is of a session that is over (SBX-33, NET-07), its plugins' processes and their secrets with it."""
    return [*ended(host, s, but), *(n for n in names(host) if n.startswith(f"claude-sandbox-plugin-{s.id}-")), *host.sh(f"find {kept(STATE)}/sessions/secrets -path '*{s.id}*' 2>/dev/null; true").split()]


# --- to be shown first: SIGTERM reaches a plugin's process -----------------------------------------------------------------------------------------------------------------------------------------------------

# The container's program: it says that it runs, and ends with a status of its own, and a last line, once a SIGTERM came.
ENDS_WELL = """import signal, sys, time
def told(signum, frame):
    print("told", signum, flush=True)
    sys.stdout.write("the last line")
    sys.stdout.flush()
    sys.exit(7)
signal.signal(signal.SIGTERM, told)
for i in range(30):
    print("before", i, flush=True)
print("runs", flush=True)
while True:
    time.sleep(60)
"""
# What the sandbox service does, through its own port, on the broker: the container started, and, once it runs its program, one attachment that sends the signal at once and is read to its end.
SIGNALS = """import json, sys, time
sys.path.insert(0, sys.argv[1] + "/src")
from orchestration.host.runtime import Runtime
asked = json.loads(sys.argv[2])
port = Runtime({"HOME": asked["home"], "PATH": "/usr/bin:/bin", "CLAUDE_SANDBOX_BROKER": asked["socket"]})
name = port.ask("workload.run", asked["workload"])
try:
    end = time.monotonic() + 60
    while "runs" not in port.ask("workload.log", {"name": name}).split() and time.monotonic() < end:
        time.sleep(0.1)
    stream = port.ask("workload.attach", {"name": name, "start": {}})
    began = time.monotonic()
    stream.send({"signal": 15})
    said = list(stream)
    took = time.monotonic() - began
    found = port.ask("workload.inspect", {"name": name})
    print(json.dumps({"took": took, "exit": said[-1], "out": b"".join(s["out"] for s in said if "out" in s).decode(), "inspect": {k: found[k] for k in ("state", "exit")},
                      "log": port.ask("workload.log", {"name": name, "tail": 3})}))
finally:
    port.ask("workload.remove", {"name": name})
"""


def test_SBX_38_RTM_16_a_sigterm_over_an_attachment_ends_a_plugins_container_with_its_programs_own_status_and_last_lines(host):
    """SBX-38, RTM-16, RTM-17: a container of the kind `plugin`, made by the broker, to which nobody has attached, gets `{"signal": 15}` on a `workload.attach`: its program, behind the init process, ends with the status of its own (7: not 143, a program's that knows nothing of the signal, nor 137, one's that
    was killed); the attachment says it, and `workload.inspect` and `workload.log` give it and its last lines, the one without a newline among them. How long it took is printed, and no matter here: the table's 1 s was looked at by hand, and a slow machine makes nothing false."""
    for _ in range(3):
        workload = {"name": f"claude-sandbox-plugin-{secrets.token_hex(4)}", "image": "claude-sandbox-runs", "labels": {"claude-sandbox.kind": "plugin", "claude-sandbox.run": "0a1b2c-1a2b3c4d"}, "command": "/opt/venv/bin/python",
                    "args": ["-I", "-c", ENDS_WELL], "user": f"{UID}:{GID}", "unprivileged": True, "reaper": True}
        asked = {"home": HOME, "socket": SOCKET, "workload": workload}
        place = shlex.quote(host.checkout)
        said = json.loads(host.sh(f"{place}/.venv/bin/python - {place} {shlex.quote(json.dumps(asked))}", user=NAME, input=SIGNALS).splitlines()[-1])
        print(f"from the signal to the end of the attachment: {said['took']:.2f} s")
        assert said["exit"] == {"exit": 7} and said["inspect"] == {"state": "ended", "exit": 7}, f"SBX-38: {said}"
        assert said["out"].splitlines()[-3:] == ["runs", "told 15", "the last line"], f"RTM-16: {said['out']!r}"
        assert said["log"].splitlines() == ["runs", "told 15", "the last line"], f"RTM-17, SBX-35: {said['log']!r}"


# --- what such a container is and has: one run is up for these, and none changes it -----------------------------------------------------------------------------------------------------------------

NAMED = ["KEEPER_CREDENTIAL", "KEEPER_FILE"]  # the files that the process `quiet` names; KEEPER_OTHER it does not


@pytest.fixture
def one(host):
    """`one()`: the run of the file, up, with the processes `quiet`, which serves nobody and names NAMED, `server`, which serves the agent and names none, and `brief`, which has ended by itself; its first use brings it up."""
    up = Up(host)

    def go():
        assert up.installed.status == 0
        if host.one is None:
            host.one = start(host, asks("ends", "quiet", files=NAMED), asks("ends", "server", serves=PORT), asks("brief", "brief"), env=GIVEN, up=False)
        s = host.one
        s.up()
        assert s.get()["exit"] is None, f"the file's run is over: {s.said()[-2500:]}"
        return s
    return go


def test_SBX_38_a_plugins_process_runs_in_a_container_of_its_own_once_start_process_answers(host, one):
    """SBX-38, STK-07, SVC-38: `run.start_process` answers the name of a container, `claude-sandbox-plugin-<session>-<plugin>-<name>`, which runs as it answers: from the image `claude-sandbox-runs`, by its ID; labelled as a plugin's, of this run and session; none of the stack's, and none that Docker starts again by itself.
    What runs in it is the program named, a path in the plugin's directory, with its arguments, as the user; its lines are in Docker's own log of it (STK-11)."""
    s = one()
    found = hook(host, s)["processes"]
    assert {name: p["container"] for name, p in found.items()} == {name: of(s, name) for name in ("quiet", "server", "brief")}, f"SBX-38: {found}"
    image = images(host)[RUNS_IMAGE]
    for name in ("quiet", "server"):
        assert found[name]["at once"] == {"state": "running", "exit": None}, f"SBX-38: as start_process answered: {found[name]}"
        c = container(host, of(s, name))
        labels = c["Config"]["Labels"]
        assert c["State"]["Running"] and c["Image"] == image, f"SBX-38: {c['State']['Status']}, of {c['Image']}, not of {image}"
        assert (labels.get("claude-sandbox.kind"), labels.get("claude-sandbox.session")) == ("plugin", s.id) and str(labels.get("claude-sandbox.run", "")).startswith(s.run), f"SBX-38: {labels}"
        assert "com.docker.compose.project" not in labels and c["HostConfig"]["RestartPolicy"]["Name"] in ("", "no"), f"SVC-38: {labels}, {c['HostConfig']['RestartPolicy']}"
        [began] = host.until(lambda: told(host, s, name, "began"), 60)  # noqa: B023
        assert began["argv"] == [f"/opt/claude-sandbox/plugins/{PLUGIN}/keep.py", s.processes[name]["mark"], "ends", str(PORT if name == "server" else 0), began["argv"][4]] and began["uid"] == UID, f"SBX-38: {began}"


def test_SBX_38_SBX_43_the_hook_learns_how_a_process_ended_and_its_last_lines(host, one):
    """SBX-38, SBX-43, RTM-17: of a process that ends by itself while the run goes on `workload.inspect` and `workload.log` through `runtime` tell the plugin its exit status and its last lines; it is not started again."""
    s = one()
    its = hook(host, s)["processes"]["brief"]
    assert its["later"] == {"state": "ended", "exit": 3} and [json.loads(line)["what"] for line in its["log"].splitlines()] == ["began", "ends by itself"], f"SBX-43: {its}"
    assert len(told(host, s, "brief", "began")) == 1, "SBX-38: it was started again"


def test_SBX_38_USR_16_it_has_the_environment_of_the_runs_job_and_the_images_own_places(host, one):
    """SBX-38, USR-16, SVC-71: its environment is the job's: a variable of the user's own is in it, the image's own places win over what the run was started with, and CLAUDE_SANDBOX_SERVICES names every service at its name and port on the run's network."""
    s = one()
    job = hook(host, s)["env"]
    for name in ("quiet", "server"):
        its = inside(host, of(s, name), "print(open('/tmp/env.json').read())")
        same = ("OF_THE_RUN", "PATH", "HOME", "AGENT_DIR", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "RUN_ID", "SANDBOX_HOST_NAME", "KEEPER", "KEEPER_CREDENTIAL", "KEEPER_FILE")
        other = {n: (its.get(n), job.get(n)) for n in same if its.get(n) != job.get(n) or job.get(n) is None}
        assert not other, f"SBX-38, USR-16: of {name}, not as the job has it (the process's, the job's): {other}"
        assert its["OF_THE_RUN"] == GIVEN["OF_THE_RUN"] and its["SSL_CERT_FILE"] != GIVEN["SSL_CERT_FILE"], "USR-16: the check itself"
        assert addresses(its[ADDRESSES]) == {n: (n, p) for n, p in PORTS.items()}, f"SVC-71: {its[ADDRESSES]}"


def test_SEC_116_SVC_32_the_only_token_it_has_is_the_plugins(host, one):
    """SEC-116, SBX-38, SVC-32: in all of its files, environments and command lines there is one token, that of `plugin:<plugin>@<run>`, at /run/claude-sandbox, read-only; none is in its definition, which whoever may ask Docker reads, nor in its environment; the agent's container has none of it."""
    s = one()
    run = container(host, s.own)["Config"]["Labels"]["claude-sandbox.run"]
    for name in ("quiet", "server"):
        c = container(host, of(s, name))
        assert token_of(secret_of(host, of(s, name))["token"]) == [f"plugin:{PLUGIN}@{run}"], "SBX-38: `token` is not the plugin's"
        assert set(token_of(everywhere(host, of(s, name)))) == {f"plugin:{PLUGIN}@{run}"}, f"SEC-116: {name} has the tokens of {set(token_of(everywhere(host, of(s, name))))}"
        assert not token_of(json.dumps(c)), f"SVC-32: a token is in the definition of {name}"
        mounts = {m["Destination"]: m["RW"] for m in c["Mounts"] if m["Type"] != "tmpfs" and not stack_host.of_itself(m["Destination"])}
        assert mounts == {SECRET: False}, f"SBX-38, SEC-111: {name} has mounted {mounts}"
    assert set(token_of(everywhere(host, s.agent))) == {f"container@{run}"}, "SEC-116: the agent's container has another token"


PATHS = """import json, os, sys
env = json.load(open("/tmp/env.json"))
said = {}
for name in sys.argv[1:]:
    path = env.get(name)
    said[name] = [path, open(path).read() if path and os.path.isfile(path) else None]
found = said["KEEPER_CREDENTIAL"][1]
said["subject"] = None
if found:
    path = json.loads(found)["credential_source"]["file"]
    said["subject"] = [path, open(path).read() if os.path.isfile(path) else None]
print(json.dumps(said))"""


def signed(host) -> None:
    assert "ok" in (host.registered or {}), f"AUTH-38, USR-12: the sandbox's own identity cannot be had: the name of the registered provider is not saved: {host.registered}"


def test_SBX_38_USR_12_SEC_117_SEC_141_it_has_the_files_of_the_plan_that_it_names_at_their_places_and_no_other(host, one):
    """SBX-38, USR-12, SEC-117, SEC-141: a process has each file it names by the variable that names its path, at the path the run's job has it at, with the signed token that the credential names; a file it does not name, the agent's login among them, is nowhere in its container; a process that names none has none; nor has the run's own container or the agent's any."""
    s = one()
    signed(host)
    job = hook(host, s)
    its = inside(host, of(s, "quiet"), PATHS, *NAMED, "KEEPER_OTHER")
    for name in NAMED:
        assert job["files"].get(name), f"the check itself: the job has no file {name}: {job['files']}"
        assert its[name] == [job["env"][name], job["files"][name]], f"SBX-38: {name}: {its[name]}, the job's {job['env'][name]}"
    credential = json.loads(its["KEEPER_CREDENTIAL"][1])
    assert (credential["type"], credential["audience"]) == ("external_account", f"//iam.googleapis.com/{google_stub.PROVIDER}"), f"USR-12: {credential}"
    at, token = its["subject"] or [None, None]
    assert token and at.startswith("/tmp/plan/") and jwt.decode(token, options={"verify_signature": False})["sub"] == ENTRY, f"USR-12: the credential leads to {at}: {token}"
    assert its["KEEPER_FILE"][1] == WORDS["file"] and WORDS["other"] in job["files"].get("KEEPER_OTHER", "") and its["KEEPER_OTHER"][1] is None, f"SBX-38: a file it did not name: {its['KEEPER_OTHER']}"
    holds = {at: [what for what, w in {**WORDS, "token": token.strip(), "login": TOKEN}.items() if w in everywhere(host, at)] for at in (of(s, "quiet"), of(s, "server"), s.own, s.agent)}
    assert holds == {of(s, "quiet"): ["file", "token"], of(s, "server"): [], s.own: [], s.agent: []}, f"SEC-117, SEC-141: {holds}"


def test_SEC_110_SEC_107_it_is_NAMEs_with_nothing_to_gain(host, one):
    """SEC-110, SEC-107, STK-11: its container runs as NAME, with no capability and none to be had, a read-only root, nothing to write to but /tmp, forwards nothing and checks a packet's source on each of its networks; its log is Docker's own."""
    s = one()
    for name in ("quiet", "server"):
        c = confined(host, of(s, name), [])
        assert c["HostConfig"]["LogConfig"]["Type"] in ("local", "json-file"), f"STK-11: {c['HostConfig']['LogConfig']}"
        assert not any(c["NetworkSettings"]["Ports"].values()) and not c["HostConfig"]["PortBindings"], f"SEC-82: it publishes {c['NetworkSettings']['Ports']}"


def nets(host, name: str) -> dict:
    """{each network the container is on: its members}."""
    return {n: members(host, n) for n in container(host, name)["NetworkSettings"]["Networks"]}


def test_NET_01_NET_04_NET_09_it_is_on_the_runs_network_and_shares_the_executors_way_out(host, one, outside):  # noqa: F811
    """NET-01, NET-04, NET-09: a process that serves nobody is on two networks: the run's own, with the run's container, its executor's, every other plugin's process and every service, each of which it reaches under its name, and no other container; and the executor's way out, with nobody but the executor and
    the other processes, over which it reaches the host's address there, and the host as `host.docker.internal`. The run's own container still has no way out."""
    s = one()
    services, processes = {f"claude-sandbox-{n}-1" for n in PORTS}, {of(s, "quiet"), of(s, "server")}
    [own] = container(host, s.own)["NetworkSettings"]["Networks"]
    on = nets(host, of(s, "quiet"))
    assert on.pop(own, None) == {s.own, s.executor, *processes, *services}, f"NET-01: on the run's network are {members(host, own)}"
    assert list(on.values()) == [{s.executor, *processes}], f"NET-04: besides the run's network it is on {on}"
    asked = (*(f"{n}:{p}" for n, p in PORTS.items()), outside, "host.docker.internal:9555")
    for name in ("quiet", "server"):
        assert inside(host, of(s, name), REACHES, *asked) == dict.fromkeys(asked, True), f"NET-01, NET-04, NET-09: {name}"
    said = inside(host, s.own, REACHES, outside, "host.docker.internal:9555")
    assert all(v is not True for v in said.values()), f"NET-04: the run's container has a way out: {said}"


SAYS = """import json, socket, sys
said = []
for secret in json.loads(sys.argv[2]):
    with socket.create_connection((sys.argv[1], int(sys.argv[3])), 30) as s:
        s.sendall(secret.encode() + b"\\n")
        said.append(s.makefile().read())
print(json.dumps(said))"""


def test_SBX_39_NET_02_the_agent_reaches_the_one_that_serves_it_by_the_plugins_name_with_their_secret_and_no_other(host, one):
    """SBX-39, NET-02, NET-05: the container of the process that serves the agent is on the agent's own network too, under the plugin's name, beside the credential proxy, and nobody else is; the other processes are not, and the agent reaches neither them nor any more services. The two have a secret of 32 bytes, 64 hexadecimal digits: `secret` at /run/claude-sandbox
    of the process, `plugin-<plugin>` of the agent, read-only, beside its token and nothing else, and in no definition; a process that serves nobody has none. From the agent's container, with what is there, the process answers."""
    s = one()
    agents = [n for n, on in nets(host, s.agent).items() if on != {s.agent}]
    assert [members(host, n) for n in agents] == [{s.agent, "claude-sandbox-credproxy-1", of(s, "server")}], f"NET-02: on the agent's network are {[members(host, n) for n in agents]}"
    server, quiet, agent = (secret_of(host, n) for n in (of(s, "server"), of(s, "quiet"), s.agent))
    assert re.fullmatch(r"[0-9a-f]{64}\n?", server.get("secret", "")) and "secret" not in quiet, f"SBX-39: {sorted(server)}, {sorted(quiet)}"
    assert set(agent) == {"token", f"plugin-{PLUGIN}"} and agent[f"plugin-{PLUGIN}"] == server["secret"], f"SBX-39: the agent's container has {sorted(agent)}"
    [mount] = [m for m in container(host, s.agent)["Mounts"] if m["Destination"] == SECRET]
    assert not mount["RW"], f"SBX-39: {mount}"
    secret = server["secret"].strip()
    assert not [n for n in names(host) if secret in json.dumps(container(host, n))], "SBX-39: the secret is in a container's definition"
    assert not [n for n in names(host) if n not in (s.agent, of(s, "server")) and host.run(f"docker exec {n} true").status == 0 and secret in everywhere(host, n)], "SBX-39: another container has the secret"
    assert inside(host, s.agent, SAYS, PLUGIN, json.dumps([secret, "0" * 64]), PORT) == ["served\n", ""], "SBX-39: the agent does not reach it by the plugin's name"
    said = inside(host, s.agent, REACHES, *(f"{n}:{p}" for n, p in PORTS.items()), f"{of(s, 'quiet')}:1")
    assert {n.partition(":")[0] for n, v in said.items() if v is True} == {"credproxy"}, f"NET-02: from the agent's container: {said}"


def test_USR_13_AUTH_46_another_signed_token_is_there_and_every_other_file_stays(host, one):
    """USR-13, SBX-38, AUTH-45, AUTH-46: while the run is open the user has the sandbox go over to another signing key, once Google (stood in for) takes it: in the container of the process that was handed it, at the place the credential names, is a token signed with the new key; the plugin's other file, whose authentication is saved anew with another content, stays as it was at the run's start. (Within 12 s, says the
    requirement; waited for longer here.)"""
    s = one()
    signed(host)
    kid = lambda: jwt.get_unverified_header(inside(host, of(s, "quiet"), PATHS, *NAMED)["subject"][1])["kid"]  # noqa: E731
    first = kid()
    assert "ok" in (said := asked(host, "credentials", "settings", file=["one", "keyFile"], data=google_stub.b64("changed-since"))), f"AUTH-20: {said}"
    said = asked(host, "credentials", "google", new_key=True)
    assert "ok" in said and len(said["ok"]["key_sets"]) == 2, f"AUTH-45: {said}"
    host.google.register(said["ok"]["issuer"], said["ok"]["key_sets"][0])
    host.google.grant(ACCOUNT, ENTRY)
    said = asked(host, "credentials", "google", go_over=ENTRY)
    assert said.get("ok") == {"ok": True}, f"AUTH-46: {said}: Google was presented {[(e['claims'], e['why']) for e in host.google.exchanges]}"
    assert host.until(lambda: kid() != first, 60), "USR-13: 60 s later it has the token of the first key"
    assert inside(host, of(s, "quiet"), PATHS, *NAMED)["KEEPER_FILE"][1] == WORDS["file"], "USR-13: another file of the plan was put anew"


# --- how it ends ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture
def stack(host):
    """The host with its stack up; after the test no session of its is left, but the file's own, and every service answers."""
    up = Up(host)
    before = list(host.runs.started)
    yield up
    if up.looked and host.installed.status == 0:
        host.ask("stack.up")
        answering(host)
        kept, host.runs.started = before, [s for s in host.runs.started if s not in before]
        host.runs.end()
        host.runs.started = kept


def over(stack, s) -> None:
    s.over(120)
    assert stack.until(lambda: not left(stack, s), 120), f"SBX-38, SBX-33, NET-07: of the session that is over there is left {left(stack, s)}"


ENDS = {"stopped": lambda stack, s: s.stop(), "its agent ended": lambda stack, s: stack.docker("kill", s.agent), "its process killed": lambda stack, s: stack.docker("kill", s.own)}


@pytest.mark.parametrize("how", [*ENDS, "stopped after the sandbox service was made anew"])
def test_SBX_14_SBX_38_SBX_16_a_sessions_end_tells_each_process_to_end_and_the_exit_hooks_do_not_wait_for_its_end(stack, how):
    """SBX-14, SBX-38, SBX-16, NET-07, SVC-38: a session ends, by whatever way: each process gets SIGTERM, once; the one that ends by it has ended by itself, its last line said; the exit hook runs while the other, which waits to hear from it, still ends: neither is killed before it is done. A process started by the exit hook is refused with the kind `refused`, whether its name is new, that of one that has ended or that of the one that still ends, and none is there. Then nothing of
    the session is left. The sandbox service made anew in between ends no process (they are those of before), and knows them still."""
    s = start(stack, asks("ends", "quick"), asks("hook", "slow"))
    at = {n: container(stack, of(s, n))["State"]["StartedAt"] for n in ("quick", "slow")}
    if how not in ENDS:
        assert "result" in stack.ask("stack.restart", container="sandbox")
        answering(stack)
        assert s.get()["exit"] is None and {n: container(stack, of(s, n))["State"]["StartedAt"] for n in at} == at, f"SVC-38: a process is not the one of before: {names(stack)}"
    assert not told(stack, s, "quick", "told") and not told(stack, s, "slow", "told"), "the check itself: told before the session's end"
    ENDS.get(how, ENDS["stopped"])(stack, s)
    over(stack, s)
    assert stack.until(lambda: told(stack, s, "slow", "ends after the hook"), 30), f"SBX-14, SBX-38: the process that waited for the exit hook was ended before: {told(stack, s, 'slow')}"
    quick, slow = ([e["what"] for e in told(stack, s, n)] for n in ("quick", "slow"))
    assert quick == ["began", "told", "ends"] and slow == ["began", "told", "the hook", "ends after the hook"], f"SBX-38: {quick}, {slow}"
    [said] = told(stack, s, "slow", "the hook")
    for name in ("quick", "slow"):
        assert told(stack, s, name, "told")[0]["at"] <= said["ran"], "SBX-14: the exit hook ran before the process was told"
    assert {name: late.get("kind") for name, late in said["late"].items()} == dict.fromkeys(("late", "quick", "slow"), "refused"), f"SBX-16: a process started as the session ends: {said['late']}"
    assert f"{s.processes['quick']['mark']}-late" not in logged(stack, s), "SBX-16: it ran all the same"


def test_SBX_38_SBX_26_NET_07_one_that_does_not_end_has_30_s_and_the_runs_networks_and_a_resumed_run_wait_for_it(stack):
    """SBX-38, SBX-14, SBX-26, NET-07: a process ignores its SIGTERM: the exit hook runs all the same; once the run's job is over the process is still there, and so are, to its last moment, the run's own network and its way out, with the process on them; it is removed after 30 s, not before; and the run resumed as soon as it can be has its hooks run only once it is gone: its own process, of the same name,
    was asked for after the last that is heard of the one before. Then nothing of the first session is left, and the resumed run goes on, its networks with it."""
    s = start(stack, asks("never"))
    # What it says to its last moment, followed from here on: the run resumed takes the place of this session, and what the sandbox service kept of its logs goes with it (SBX-60).
    heard = f"/root/heard-{s.id}"
    stack.sh(f"nohup docker logs --follow {of(s)} </dev/null >{heard} 2>&1 &")
    on = set(nets(stack, of(s)))
    s.stop()
    running = lambda n: stack.run(f"docker inspect --format '{{{{.State.Running}}}}' {n}").said.strip() == "true"  # noqa: E731
    assert stack.until(lambda: told(stack, s, what="the hook") and not running(s.executor), 60, 0.2), "SBX-14: the exit hook did not run, or its job goes on, for the process's sake"
    there = {n["Name"] for n in networks(stack, f"claude-sandbox.session={s.id}")}
    assert running(of(s)), f"SBX-38: the process did not have 30 s: {told(stack, s)[-1]}"  # looked at after the networks: they were there while it was
    assert on <= there, f"NET-07: the process is still there, and of its networks {on - there} are gone"
    s.over(120)
    again = start(stack, asks("ends"), run=s.run, resume=True)
    assert stack.until(lambda: not left(stack, s, but=(again.agent,)), 120), f"SBX-38, NET-07: of the first session there is left {left(stack, s, but=(again.agent,))}"
    all_ = entries(stack.sh(f"cat {heard}"), s.processes["p"]["mark"])
    last = all_[-1]
    assert last["what"] == "still there" and last["after"] >= 25, f"SBX-38: it was removed after {last}, not after 30 s"
    [began] = [e for e in all_ if e["what"] == "began"]
    assert len(began["networks"]) == 3 and last["networks"] == began["networks"], f"NET-07: as it began it had {began['networks']}, and at the last, still there, {last['networks']}"
    asked_for = float(stack.until(lambda: told(stack, again, what="began"), 60)[0]["argv"][4])
    assert asked_for >= last["at"], f"SBX-26: the resumed run's hook ran {last['at'] - asked_for:.1f} s before the end of the process of the session before"
    assert running(of(again)) and nets(stack, of(again)) and again.get()["exit"] is None, "SBX-26: the resumed run's process is gone with the one before"
    again.stop()
    over(stack, again)


@pytest.mark.parametrize("how", ["killed while the service was away", "the machine booted"])
def test_SBX_15_a_session_that_ended_while_the_service_was_away_has_its_process_ended_as_it_is_back(stack, how):
    """SBX-15, SBX-14, NET-07: a run's container ends while the sandbox service is stopped, or the machine is booted anew: once the service is back it ends the run's process as at any session's end (one that still runs is told so, and ends by itself), and nothing of the session is left."""
    s = start(stack, asks("ends"))
    if how == "the machine booted":
        stack.reboot()
    else:
        stack.docker("stop", SANDBOX)
        stack.docker("kill", s.own)
        time.sleep(2)  # nothing is waited for: nobody is there to end the process, which the next line looks at
        assert not told(stack, s, what="told"), "the check itself: the process was told though the service was away"
        assert "result" in stack.ask("stack.up")
    answering(stack, 120)
    over(stack, s)
    if how != "the machine booted":
        assert [e["what"] for e in told(stack, s)] == ["began", "told", "ends"], f"SBX-15, SBX-38: {told(stack, s)}"
