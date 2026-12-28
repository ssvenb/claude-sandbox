"""An agent's sign-in and its sign-in check on the services' stack, on a real Docker (stack_host.py), for step 5.6 of stage 5 (REQUIREMENTS.md › Services › The sandbox service: SBX-57, SBX-58; › The agent service: AGS-11, AGS-16, AGS-17; › The user's own files: USR-23; › The runs' networks: NET-09; › Image build: INST-136; SECURITY.md: SEC-132):
asked as the web UI asks, of the agent service, and seen from the outside, as Docker has the containers, and from the inside of them. The agent is claude as its manifest declares it, its image a small one whose `claude` is a stand-in (CLI): no test signs in anywhere. That the real program does in such a container what the
stand-in does here, up to the account, is tests/e2e/acceptance/test_sign_in_image.py's; with an account, a person's.

What the stand-in's check does the login file says, which is the test's: `hold` has it wait until /tmp/go is there."""
import hashlib
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import DRIVER, HOME, HOME_STATE, KEPT, NAME, Up, as_a_driver
from real.acceptance.stack.stack_runs import PROJECT, Runs, inside, lay_out, names, networks, token_of

FILE = f"{HOME}/.claude/.credentials.json"  # the user's; in the container below that one's home
IN_THERE = "/home/node/.claude/.credentials.json"
LINK = "https://claude.example/oauth/authorize?code=true&state=x1"
NEW = {"claudeAiOauth": {"accessToken": "of-the-new-login", "refreshToken": "r-new", "expiresAt": 4102444800000}}
PROXY = "http://host.docker.internal:3128"
AUTHORITY = "stand-in authority of the host"
CLI = f'''#!/usr/local/bin/python3
import json, os, pathlib, sys, time
file = pathlib.Path(os.environ["HOME"]) / ".claude/.credentials.json"
if sys.argv[1:] == ["auth", "login"]:
    print("Opening browser to sign in…\\nIf the browser didn't open, visit:\\n{LINK}\\nPaste code here if prompted > ", end="", flush=True)
    if sys.stdin.readline().strip() != "the-code":
        sys.exit("That code is not valid")
    file.parent.mkdir(exist_ok=True)
    file.write_text(json.dumps({NEW!r}))
    (file.parent.parent / ".claude.json").write_text('{{"of": "the container"}}')
elif sys.argv[1:] == ["auth", "status"]:
    login = json.loads(file.read_text()) if file.exists() else {{}}
    while login.get("hold") and not os.path.exists("/tmp/go"):
        time.sleep(0.1)
    sys.exit(0 if (login.get("claudeAiOauth") or {{}}).get("accessToken", "").startswith("of-") else 1)
'''
RECIPE = r"""FROM python:3.13-alpine
RUN adduser -D -u 1000 node && echo "the build says $((40 + 2))"
COPY agents/claude/stand-in /usr/local/bin/claude
RUN chmod 755 /usr/local/bin/claude
ENTRYPOINT ["python3", "-u", "-c", "import signal, sys, time; signal.signal(signal.SIGTERM, lambda *_: sys.exit(0)); print('the agent runs'); [time.sleep(3600) for _ in iter(int, 1)]"]
"""
# The agent service, asked as the driver by the checkout's client half: a stream's events, each a line; then {"ok": …} or {"error": …}.
ASKS = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client, Error
op, args = sys.argv[2], json.loads(sys.argv[3])
client = Client("agent", timeout=300.0)
try:
    if op == "sign_in":
        for one in client.stream(op, **args):
            if "event" in one:
                print(json.dumps(one["event"]), flush=True)
            elif "error" in one:
                raise Error(one["error"]["kind"], one["error"]["message"])
        print(json.dumps({"ok": None}))
    else:
        print(json.dumps({"ok": client.call(op, **args)}))
except Error as e:
    print(json.dumps({"error": e.message, "kind": e.kind}))
"""


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        h.sh(f"""openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/ca.key -out /usr/local/share/ca-certificates/stand-in.crt -days 3 -subj '/CN={AUTHORITY}' 2>/dev/null && update-ca-certificates >/dev/null 2>&1""")
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        place = shlex.quote(h.checkout)
        h.sh(f"cat >{place}/Dockerfile", user=NAME, input=RECIPE)
        h.sh(f"cat >{place}/agents/claude/stand-in", user=NAME, input=CLI)
        h.committed("an image with the agent's stand-in")
        h.sh(f"umask 077; mkdir -p {HOME}/.claude; echo of-nina >{HOME}/.claude/CLAUDE.md; echo '{{\"of\": \"nina\"}}' >{HOME}/.claude.json", user=NAME)
        h.installed = h.install("--env", "HTTPS_PROXY", "--env", "MY_SECRET", env={"HTTPS_PROXY": PROXY, "NO_PROXY": "*", "MY_SECRET": "of-nina-alone"})  # which install.sh itself is not to go by: nobody listens there
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    """The host with its stack up, no login of the user's and no sign-in under way; so again after the test."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0:
        host.sh(f"rm -f {FILE}", user=NAME)
        for name in sign_ins(host):
            host.run(f"docker rm --force {name}")
        host.ask("stack.up")


def ask(host, op: str, **args) -> dict:
    """The last thing the agent service answered; a sign-in's events in "events"."""
    done = as_a_driver(host, ASKS, op, json.dumps({"agent": "claude", **args}), timeout=600)
    assert done.status == 0, f"a driver's process ended with status {done.status}: {done.said[-3000:]}"
    lines = [json.loads(line) for line in done.said.splitlines()]
    return {**lines[-1], "events": lines[:-1]}


def signing_in(host) -> str:
    """A sign-in under way, waiting for its code: its container's name."""
    before = set(sign_ins(host))
    said = ask(host, "sign_in")
    assert said.get("events") and said["events"][-1] == {"link": LINK}, f"AGS-11, SBX-57: a sign-in gave {said}\n{lines_of(host, 'user-executor')}{lines_of(host, 'sandbox')}"
    [name] = set(sign_ins(host)) - before
    return name


def lines_of(host, name: str) -> str:
    return "\n".join(host.sh(f"journalctl --no-pager -o cat -t claude-sandbox-{name}; true").splitlines()[-15:]) + "\n"


def sign_ins(host) -> list[str]:
    return [n for n in names(host) if n.startswith("claude-sandbox-sign-in-")]


def of_sign_ins(host) -> list[str]:
    """The networks that are there for sign-ins alone: those of the sandbox's that are neither the stack's nor a session's."""
    return [n["Name"] for n in networks(host) if not (n["Labels"] or {}).get("claude-sandbox.session") and "com.docker.compose.project" not in (n["Labels"] or {})]


def signed(host, **login) -> None:
    host.sh(f"umask 077 && cat >{FILE}", user=NAME, input=json.dumps(login))


def files(host) -> str:
    """NAME's own files but the login: each path's owner, mode and content's digest."""
    return host.sh(f"cd {HOME} && find .claude .claude.json .config/claude-sandbox -type f ! -name .credentials.json -exec stat -c '%n %U %a' {{}} + -exec sha256sum {{}} + | sort")


# What the process that is the agent's program finds of itself and round it.
LOOKS = r"""import glob, json, os, socket, subprocess, sys
program, ports = sys.argv[1], json.loads(sys.argv[2])
[pid] = [int(p.split("/")[2]) for p in glob.glob("/proc/[0-9]*/cmdline") if (words := open(p, "rb").read().split(b"\0"))[1:2] == [b"/usr/local/bin/claude"]][:1]
status = dict(l.split(":", 1) for l in open(f"/proc/{pid}/status").read().splitlines())
env = dict(e.split("=", 1) for e in open(f"/proc/{pid}/environ").read().split("\0") if "=" in e)
def reaches(host, port):
    try:
        socket.create_connection((host, port), 4).close()
        return True
    except OSError as e:
        return str(e)
found = {}
for at, _, files in os.walk(env["HOME"]):
    for f in files:
        found[os.path.join(at, f)] = open(os.path.join(at, f), errors="replace").read()
certificates = {k: open(v).read().count("BEGIN CERTIFICATE") for k, v in env.items() if k in ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE") and os.path.exists(v)}
trusted = {k: open(env[k]).read() for k in certificates}
print(json.dumps({"uid": status["Uid"].split(), "caps": {k: status[k].strip() for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")}, "new": status["NoNewPrivs"].strip(), "env": env, "home": found, "certificates": trusted,
                  "terminal": os.path.exists(f"/proc/{pid}/fd/0") and "/dev/pts" in os.readlink(f"/proc/{pid}/fd/0"), "one": open("/proc/1/cmdline").read(), "mounts": open("/proc/self/mounts").read(), "reaches": {f"{h}:{p}": reaches(h, p) for h, p in ports}}))"""


def looked(host, name: str, *where) -> dict:
    return inside(host, name, LOOKS, "claude", json.dumps(where))


def its_own(host, name: str) -> dict:
    """SEC-132, SBX-57: what holds of a sign-in's container and of a check's alike, as Docker has it; Docker's word on it."""
    c = json.loads(host.docker("inspect", "--type", "container", name))[0]
    how = c["HostConfig"]
    assert c["Config"]["User"] in ("node", "1000", "1000:1000", "node:node") and not how["Privileged"] and how["CapDrop"] == ["ALL"] and not how["CapAdd"] and not how["Devices"], f"SEC-132: {c['Config']['User']}, {how['CapDrop']}, {how['CapAdd']}"
    assert any(o.startswith("no-new-privileges") and not o.endswith("false") for o in how["SecurityOpt"]), f"SEC-132: {how['SecurityOpt']}"
    assert not [m for m in c["Mounts"] if m["Type"] != "tmpfs"] and not how["Binds"] and not c["NetworkSettings"]["Ports"], f"SEC-132: mounted: {c['Mounts']}, published: {c['NetworkSettings']['Ports']}"
    assert how["Init"] is True and any(h.startswith("host.docker.internal:") for h in how["ExtraHosts"] or []), f"SBX-57, NET-09: {how['Init']}, {how['ExtraHosts']}"
    text = json.dumps(c)
    assert not token_of(text) and "of-nina" not in text and "SANDBOX_SERVICE" not in text, f"SEC-132: something of the sandbox's or the user's is in its definition: {c['Config']['Env']}"
    assert c["Config"]["Image"].startswith(("claude-agent:", "sha256:")) or c["Image"], c["Config"]["Image"]
    [network] = c["NetworkSettings"]["Networks"]
    its = json.loads(host.docker("network", "inspect", network))[0]
    assert not its["Internal"] and [m["Name"] for m in its["Containers"].values()] == [name] and network not in ("bridge", "host"), f"SEC-132: on {network}: {its['Containers']}"
    return c


def finds(host, name: str) -> dict:
    """The same as the program finds it: no way to gain anything, nobody of the sandbox's within reach, the way out, the proxy variable and the authorities it is given."""
    services = [json.loads(host.docker("inspect", f"claude-sandbox-{n}-1"))[0]["NetworkSettings"]["Networks"] for n in ("sandbox", "agent")]
    where = [(n, p) for n, p in PORTS.items()] + [(net["IPAddress"], PORTS[n]) for n, nets in zip(("sandbox", "agent"), services) for net in nets.values()]
    said = looked(host, name, *where, ("host.docker.internal", 9581))
    assert set(said["uid"]) == {"1000"} and set(said["caps"].values()) == {"0" * 16} and said["new"] == "1" and not said["terminal"], f"SEC-132: {said['uid']}, {said['caps']}, {said['new']}"
    open_ = [at for at, how in said["reaches"].items() if how is True]
    assert open_ == ["host.docker.internal:9581"], f"SEC-132, NET-09: it reaches {open_}: {said['reaches']}"
    env = said["env"]
    assert env.get("HTTPS_PROXY") == PROXY and "MY_SECRET" not in env and "SANDBOX_HOST_NAME" not in env and not [k for k in env if "TOKEN" in k or "CLAUDE_SANDBOX" in k], f"SBX-57, SEC-132: {env}"
    assert env["HOME"] == "/home/node", env["HOME"]
    [authority] = re.findall(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", host.sh("cat /usr/local/share/ca-certificates/stand-in.crt"), re.S)
    lacking = [k for k in ("NODE_EXTRA_CA_CERTS",) if authority not in said["certificates"].get(k, "")] + [k for k, text in said["certificates"].items() if authority not in text]
    assert not lacking, f"SBX-57, STK-16: {lacking} name no file with the host's own authority"
    return said


@pytest.fixture
def outside(stack):
    """A program of the host's on every address, at port 9581."""
    stack.sh("systemd-run --quiet --unit cs-outside python3 -I -m http.server --bind 0.0.0.0 -d /srv 9581")
    assert stack.until(lambda: stack.run("timeout 2 bash -c '</dev/tcp/127.0.0.1/9581'").status == 0, 30), "the check itself"
    yield
    stack.run("systemctl stop cs-outside")


# --- SBX-57, SEC-132, USR-23 -----------------------------------------------------------------------------------------------------------------------------------------------

def test_SBX_58_SBX_57_SEC_132_USR_23_a_first_sign_in_from_its_link_to_the_users_file(stack, outside):
    """SBX-58, SBX-57, SEC-132, NET-09, USR-23, AGS-11, AGS-16, AGS-17: a machine without an image of the agent's, and no login: signed out, for which no container is made. The sign-in has the image built, whose output comes with it, and gives the link its program prints in a container of its own: as `node`, without a capability and no way to gain one, no mount,
    no token, on a network of its own with a way out to the host's own services too, no service of the sandbox's within reach; with the proxy variable of the environment file, no other of it, and the host's own certificate authorities; nothing of the user's is in it. Given the code, the login is in the user's file, theirs alone to read, no other file of theirs is another, and the container and
    its network are gone; then the check says signed in. The login is in no log and in no file of the sandbox's."""
    stack.run("docker images --quiet claude-agent | sort -u | xargs -r docker rmi --force")
    began = stack.sh("date +%s.%N").strip()
    assert ask(stack, "signed_in").get("ok") is False, "AGS-17"
    made = stack.docker("events", "--since", began, "--until", stack.sh("date +%s.%N").strip(), "--filter", "event=create", "--format", "{{.Actor.Attributes.name}}")
    assert "sign-in" not in made, f"AGS-17: a container was made to tell that nobody is signed in: {made}"

    before = files(stack)
    name = signing_in(stack)
    assert stack.run(f"docker image inspect {sign_in_tag()}").status == 0, "SBX-58: no image under the sign-in's tag"
    c = its_own(stack, name)
    said = finds(stack, name)
    assert not said["home"] or not re.search(r"of-nina|of-the-agents-login", json.dumps(said["home"])), f"SEC-132: of the user's in the container: {said['home']}"
    assert IN_THERE not in said["home"], "SEC-132: the sign-in was handed a login"
    assert ask(stack, "sign_in_code", code="the-code").get("ok") == "", lines_of(stack, "user-executor")
    assert json.loads(stack.sh(f"cat {FILE}", user=NAME)) == NEW and stack.sh(f"stat -c '%U %a' {FILE}").split() == [NAME, "600"], "USR-23"
    assert files(stack) == before, "USR-23: another file of the user's is another"
    assert stack.until(lambda: not stack.there(c["Id"]) and not of_sign_ins(stack), 60), f"SBX-57: left: {sign_ins(stack)}, {of_sign_ins(stack)}"
    assert ask(stack, "signed_in").get("ok") is True, "AGS-16"
    assert stack.run(f"test -d {KEPT}/state/sessions").status == 0, "the check itself: what the sandbox keeps is elsewhere"
    left = stack.sh(f"grep -rl --exclude-dir='mount-*' of-the-new-login {KEPT} {HOME_STATE} /var/lib/claude-sandbox /run/claude-sandbox /run/claude-sandbox-stack 2>/dev/null; true").split()  # mount-*: the user's own directories, as root's program has them mounted into the user's executor (USR-20)
    logged = "of-the-new-login" in stack.sh("journalctl --no-pager -o cat; true")
    assert not left and not logged, f"SEC-132: the login is in {left or 'the journal'}"


def sign_in_tag(agent: str = "claude") -> str:
    return f"claude-agent:{agent}-sign-in-{hashlib.sha256(f'{agent}:sign-in'.encode()).hexdigest()[:12]}"


def test_SBX_58_what_the_build_prints_comes_with_the_sign_in(stack):
    """SBX-58, WEB-339: with no image there, the sign-in's stream has what the build prints before the link; asked for again, nothing is built and nothing said of a build."""
    stack.run("docker images --quiet claude-agent | sort -u | xargs -r docker rmi --force; docker builder prune --all --force >/dev/null")
    first, second = ask(stack, "sign_in"), ask(stack, "sign_in")
    text = "".join(e.get("building", "") for e in first["events"])
    assert "the build says 42" in text and first["events"][-1] == {"link": LINK}, f"SBX-58: {first}"
    assert second["events"] == [{"link": LINK}], f"SBX-58: built again: {second}"


def test_SBX_57_SEC_132_AGS_16_a_check_has_the_login_file_and_nothing_else_of_the_users(stack, outside):
    """SBX-57, SEC-132, AGS-16: while the check of a login runs: its container is as a sign-in's, and has the login file at its default place below the container's home, `node`'s alone to read, and no other file of the user's; the login is not in what Docker keeps as the container's log, nor in its definition or on a command line. It ends: signed in, the container and its network gone, the
    user's file as it was."""
    signing_in(stack), stack.sh(f"docker rm --force {' '.join(sign_ins(stack))}")  # so that there is an image
    signed(stack, hold=True, claudeAiOauth={"accessToken": "of-the-checked-login"})
    was = stack.sh(f"sha256sum {FILE}; stat -c '%i %Y' {FILE}")
    stack.sh(f"cat >/tmp/asks.py; chmod 644 /tmp/asks.py; systemd-run --quiet --unit cs-check --property StandardInput=file:/tmp/asks.py --property StandardOutput=file:/tmp/checked docker exec -i {DRIVER} /opt/venv/bin/python - /opt/claude-sandbox signed_in '{{\"agent\": \"claude\"}}'", input=ASKS)
    try:
        assert stack.until(lambda: sign_ins(stack), 60), f"SBX-57: no container for the check: {stack.run('cat /tmp/checked').said}"
        [name] = sign_ins(stack)
        assert stack.until(lambda: stack.run(f"docker top {name} -eo pid,args").said.count("auth status"), 60), "the check itself: it does not run"
        its_own(stack, name)
        said = finds(stack, name)
        assert json.loads(said["home"][IN_THERE])["claudeAiOauth"] == {"accessToken": "of-the-checked-login"}, f"SBX-57: {said['home']}"
        assert "of-nina" not in json.dumps(said["home"]), f"SEC-132: {said['home']}"
        assert stack.sh(f"docker exec {name} stat -c '%U %a' {IN_THERE}").split() == ["node", "600"]
        everywhere = stack.docker("inspect", name) + stack.sh(f"docker logs {name} 2>&1; ps -eo args --no-headers")
        assert "of-the-checked-login" not in everywhere, "SEC-132: the login is in the container's log, its definition or on a command line"
        stack.sh(f"docker exec {name} touch /tmp/go")
        assert stack.until(lambda: "ok" in stack.run("cat /tmp/checked").said, 60) and json.loads(stack.sh("cat /tmp/checked")) == {"ok": True}, f"AGS-16: {stack.run('cat /tmp/checked').said}"
    finally:
        stack.run("systemctl stop cs-check; systemctl reset-failed cs-check; rm -f /tmp/checked /tmp/asks.py")
    assert stack.until(lambda: not sign_ins(stack) and not of_sign_ins(stack), 60), f"SBX-57: left: {sign_ins(stack)}, {of_sign_ins(stack)}"
    assert stack.sh(f"sha256sum {FILE}; stat -c '%i %Y' {FILE}") == was, "AGS-16: the check changed the user's file"


def test_AGS_16_a_lapsed_login_is_signed_out_and_a_wrong_code_leaves_the_file(stack):
    """AGS-16, USR-23: a login that the agent's program does not take: signed out. A sign-in with a code that is refused: an error with what the program said; the user's login file is as it was, and no container is left."""
    signed(stack, claudeAiOauth={"accessToken": "lapsed"})
    signing_in(stack)
    assert ask(stack, "signed_in").get("ok") is False
    said = ask(stack, "sign_in_code", code="wrong")
    assert "That code is not valid" in said.get("error", ""), f"AGS-11: {said}"
    assert json.loads(stack.sh(f"cat {FILE}", user=NAME)) == {"claudeAiOauth": {"accessToken": "lapsed"}}
    assert stack.until(lambda: not sign_ins(stack) and not of_sign_ins(stack), 60), f"SBX-57: left: {sign_ins(stack)}"


# --- SBX-57: what ends it ---------------------------------------------------------------------------------------------------------------------------------------------------------

ENDS = {"another sign-in takes its place": lambda h: signing_in(h), "its job's executor goes": lambda h: h.ask("stack.restart", container="user-executor"), "the agent service goes": lambda h: h.ask("stack.restart", container="agent"),
        "the sandbox service is made anew": lambda h: h.ask("stack.restart", container="sandbox"), "the sandbox service is killed": lambda h: h.sh(f"kill -9 {h.service('sandbox')['State']['Pid']}")}


@pytest.mark.parametrize("how", ENDS)
def test_SBX_57_AGS_11_a_sign_ins_container_and_network_go_with_whoever_waits_for_it(stack, how):
    """SBX-57, AGS-11: a sign-in waits for its code when another sign-in of the agent takes its place, the job's connection ends (its executor, or the agent service, goes), or the sandbox service itself is made anew or killed, which clears up as it starts: its container and its network are gone; a sign-in after that goes through."""
    first = signing_in(stack)
    [network] = json.loads(stack.docker("inspect", first))[0]["NetworkSettings"]["Networks"]
    ENDS[how](stack)
    gone = lambda: first not in names(stack) and network not in [n["Name"] for n in networks(stack)]  # noqa: E731
    assert stack.until(gone, 90, 1), f"SBX-57: {how}, and {first} on {network} is there still"
    stack.until(lambda: "ok" in ask(stack, "signed_in"), 60, 1)
    if how != "another sign-in takes its place":
        signing_in(stack)
    assert ask(stack, "sign_in_code", code="the-code").get("ok") == "", f"AGS-11: {how}, and no sign-in goes through"


# --- SBX-57, INST-136: which image -----------------------------------------------------------------------------------------------------------------------------------------------------

def test_INST_136_SBX_57_a_sessions_image_takes_the_place_of_the_sign_ins(stack):
    """INST-136, SBX-57: the image built for a sign-in is there while the agent has no other. Once a run of a project has its own, the sign-in's is an old image, removed as old images are, and a sign-in is made from the session's."""
    stack.run("docker images --quiet claude-agent | sort -u | xargs -r docker rmi --force")
    signing_in(stack)
    assert ask(stack, "sign_in_code", code="the-code").get("ok") == ""
    assert stack.run(f"docker image inspect {sign_in_tag()}").status == 0, "SBX-58: no image under the sign-in's tag"
    runs = Runs(stack)
    try:
        runs.start(project=PROJECT).up()
        assert stack.until(lambda: stack.run(f"docker image inspect {sign_in_tag()}").status != 0, 60), "INST-136: the sign-in's image is there still, though a session of the agent has its own"
        [image] = {json.loads(stack.docker("inspect", s.agent))[0]["Image"] for s in runs.started}
    finally:
        runs.end()
    name = signing_in(stack)
    assert json.loads(stack.docker("inspect", name))[0]["Image"] == image, "SBX-57: not from the session's image"
