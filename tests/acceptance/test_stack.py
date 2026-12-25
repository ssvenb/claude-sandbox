"""The services' stack on a real Docker under a real systemd (REQUIREMENTS.md › Services › The services' containers: STK-01 to STK-13, STK-16, STK-17; ›
Service daemons: SVC-01, SVC-04, SVC-07, SVC-08, SVC-10, SVC-12, SVC-38, SVC-71; › The sandbox service: SBX-43; › The runs' networks: NET-09; › Logging: LOG-20; › install-host.sh: INST-10; SECURITY.md:
SEC-28, SEC-96, SEC-107 to SEC-111, SEC-116), for part 4.3a of stage 4: the six services in containers, the sandbox service a systemd user unit still.

On a host of the test's own (stack_host.py), where install-host.sh has run as root and install.sh as the user NAME, once for the module; each test leaves the stack
as it found it: up, of this checkout. A boundary is tried as whoever it is to hold off would: NAME, who owns every file but root's and may ask the broker; and
OTTO, another user of the machine."""
import json
import re
import shlex
import time

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_host import COMPOSE, HOME, NAME, SOCKET, STATE, UID, GID
from acceptance.stack_stub import IN_THE_STACK, template_version

OTTO = "otto"
KEEPING = {"agent": "agent", "credentials": "credentials", "plugin-data": "plugin-data", "credproxy": "credproxy", "delegation": "delegation"}  # SVC-10
UNITS = [f"claude-sandbox-{n}.service" for n in IN_THE_STACK]  # what an earlier version had (STK-12)
SANDBOX_UNIT, EXECUTOR_UNIT = "claude-sandbox-sandbox.service", "claude-sandbox-jobs.service"
AUTHORITY = "stand-in authority of the host"  # a certificate authority that this host trusts, and nobody else (STK-16)

# A client as any driver's process is one: the checkout's client half, in the checkout's Python, with the driver's token.
CLIENT = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client
said = {}
for name in sys.argv[2:]:
    try:
        said[name] = Client(name, wait=float(3)).call("ping")
    except Exception as e:
        said[name] = f"{type(e).__name__}: {e}"
print(json.dumps(said))
"""


def pings(host, *names) -> dict:
    """What each service answers a driver's `ping` with."""
    return json.loads(host.sh(f"{shlex.quote(host.checkout)}/.venv/bin/python - {shlex.quote(host.checkout)} {' '.join(names)}", user=NAME, input=CLIENT))


def answering(host, within: float = 60) -> None:
    said = {}
    assert host.until(lambda: said.update(pings(host, *PORTS)) or all(v == "pong" for v in said.values()), within, 1), f"SVC-71: not every service answers: {said}"


def host_image(host) -> str:
    return host.docker("image", "inspect", "--format", "{{.Id}}", "claude-sandbox-host").strip()


class Up:
    """The host `h`, whose first use in a test says at once where install.sh has brought no stack up on it: in the test, not in each wait of its."""

    def __init__(self, h):
        self.h, self.looked = h, False

    def __getattr__(self, name):
        if not self.looked:
            self.looked = True
            done = self.h.installed
            assert done.status == 0, f"STK-06: install.sh ended with {done.status}:\n{done.said[-3500:]}"
            assert set(self.h.ids()) == set(IN_THE_STACK), f"STK-06, STK-01: install.sh brought up no stack of the six services: {sorted(self.h.ids())} run"
        return getattr(self.h, name)


@pytest.fixture(scope="module")
def bare():
    """The host with nothing of the sandbox's on it but the checkout, a unit of each service's as an earlier version registered them, and an authority of its own."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        h.sh(f"""openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/ca.key -out /usr/local/share/ca-certificates/stand-in.crt -days 3 -subj '/CN={AUTHORITY}' \\
                   -addext keyUsage=critical,keyCertSign,cRLSign 2>/dev/null
                 update-ca-certificates >/dev/null 2>&1""")
        units = f"{HOME}/.config/systemd/user"
        h.sh(f"mkdir -p {units}", user=NAME)
        for unit in UNITS:
            h.sh(f"cat >{units}/{unit}", user=NAME, input="[Unit]\nDescription=of an earlier version\n[Service]\nExecStart=/bin/sleep infinity\n[Install]\nWantedBy=default.target\n")
        h.sh(f"systemctl --user daemon-reload && systemctl --user enable --now {' '.join(UNITS)} 2>&1", user=NAME)
        h.sh(f"mkdir -p {STATE}/credentials && chmod 700 {STATE} {STATE}/credentials && echo of-before >{STATE}/credentials/kept", user=NAME)
        yield h
    finally:
        h.close()


@pytest.fixture(scope="module")
def host(bare):
    """`bare` with both installers run on it: what each said in `.prepared`, `.installed`."""
    bare.prepared = bare.install_host()
    assert bare.prepared.status == 0, bare.prepared.said
    bare.installed = bare.install()
    return bare


@pytest.fixture
def stack(host):
    """The host with its stack up, as install.sh left it; brought up again where a test left it otherwise."""
    up = Up(host)
    yield up
    if up.looked and host.installed.status == 0 and host.ids():
        if set(host.ids()) != set(IN_THE_STACK):
            host.ask("stack.up")
        host.until(lambda: all(v == "pong" for v in pings(host, *PORTS).values()), 60, 1)


# --- STK-02, STK-03, STK-09, INST-10: what root sets up ------------------------------------------------------------------------------------------

def test_INST_10_install_host_for_root_is_refused_and_changes_nothing(bare):
    """INST-10: `install-host.sh --user root`, and for another account whose uid is 0: refused with exit status 1, saying to name an ordinary user; no broker, no
    compose file and no unit are there after it."""
    bare.sh("id toor >/dev/null 2>&1 || useradd -o -u 0 -g 0 -M toor")
    look = "find /etc/systemd/system /etc/claude-sandbox /usr/local/lib/claude-sandbox /etc/docker -printf '%p %m %u %T@ %l\\n' 2>/dev/null | sort; systemctl list-unit-files 'claude-sandbox*' --no-legend"
    before = bare.sh(look + "; true")
    for user in ("root", "toor"):
        done = bare.install_host(user=user)
        assert done.status == 1, f"INST-10: --user {user}: exit status {done.status}\n{done.said}"
        assert re.search(r"❌ install-host\.sh: .*ordinary user", done.said), f"INST-10: it does not say to name an ordinary user: {done.said}"
    assert bare.sh(look + "; true") == before, "INST-10: the refused run changed something"


def test_STK_02_the_compose_file_is_roots_alone_to_write(host):
    """STK-02, SEC-108: /etc/claude-sandbox/compose.yml, a file, root's, 0644, in a directory only root can write: NAME reads it and can neither write nor replace it."""
    said = host.run(f"stat -c '%F %U:%G %a' {COMPOSE} /etc/claude-sandbox")
    assert said.said.splitlines() == ["regular file root:root 644", "directory root:root 755"], f"STK-02: {said.said}"
    for command in (f"echo >>{COMPOSE}", f"mv {COMPOSE} /tmp/x", "touch /etc/claude-sandbox/other.yml"):
        assert host.run(command, user=NAME).status != 0, f"STK-02: NAME may do `{command}`"


def test_STK_03_roots_unit_is_enabled_and_runs_nothing_NAME_can_write(host):
    """STK-03, SEC-28: claude-sandbox-stack.service is a system unit, enabled; every program its command names, and what lies beside it, is root's own and writable by nobody
    else, on the whole way there."""
    assert host.run("systemctl is-enabled claude-sandbox-stack.service").said.strip() == "enabled", "STK-03: the unit is not enabled"
    command = host.sh("systemctl show -p ExecStart --value claude-sandbox-stack.service")
    paths = [p for p in re.findall(r"/[^\s;]+", command) if p.startswith("/usr/local/")]
    assert paths, f"STK-03: {command}"
    for path in paths:
        parts = path.strip("/").split("/")
        way = ["/" + "/".join(parts[:n]) for n in range(1, len(parts) + 1)]
        beside = host.sh(f"find {shlex.quote(way[-2])} -maxdepth 1 -name '*.py'").split()
        for line in host.sh("stat -L -c '%u %a %n' " + " ".join(map(shlex.quote, way + beside))).splitlines():
            uid, mode, name = line.split(" ", 2)
            assert uid == "0" and not int(mode, 8) & 0o022, f"SEC-28: {name}, which root runs, is {uid}'s, mode {mode}"


# --- STK-05, STK-06, STK-10, STK-12: what install.sh sets up ---------------------------------------------------------------------------------------

def test_STK_06_STK_01_SVC_01_install_sh_brings_the_stack_up_and_every_service_answers(stack):
    """STK-06, STK-01, SVC-01: install.sh ends with exit status 0; each of the six services runs as exactly one container of the project claude-sandbox, from the host image,
    and no other container is there; each of the seven answers a driver's `ping` at 127.0.0.1 and its manifest's port."""
    listed = [line.split("|") for line in stack.docker("ps", "--all", "--format", '{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}|{{.State}}').splitlines()]
    assert sorted(listed) == sorted(["claude-sandbox", n, "running"] for n in IN_THE_STACK), f"STK-01: {listed}"
    image = host_image(stack)
    for name in IN_THE_STACK:
        assert stack.service(name)["Image"] == image, f"STK-05: {name} runs another image than claude-sandbox-host"
    answering(stack)


def test_STK_06_the_directories_the_stack_mounts_are_NAMEs_and_what_was_in_them_is_there(stack):
    """STK-06, SVC-10, STK-12: each directory of a service's that was missing was made as NAME's, 0700 (Docker, which would have made it root's, found it there); one that
    was there has what was in it."""
    said = stack.sh(f"stat -c '%U %a %n' {' '.join(f'{STATE}/{d}' for d in KEEPING.values())}").splitlines()
    assert all(line.startswith(f"{NAME} 700 ") for line in said) and len(said) == len(KEEPING), f"STK-06: {said}"
    assert stack.sh(f"cat {STATE}/credentials/kept", user=NAME) == "of-before\n", "STK-12: what the service had kept is gone"
    assert not stack.sh(f"find {STATE} {HOME}/.config -user root"), "STK-06: something in NAME's directories is root's"


def test_STK_12_the_user_units_of_the_services_that_moved_are_gone_and_the_sandbox_services_runs(stack):
    """STK-12, for 4.3a: the user unit of an earlier version of each of the six services is stopped, disabled and removed, nothing of it left; the sandbox service's, and the user's
    executor's (JOB-03), are there, enabled and running."""
    left = stack.sh("systemctl --user list-units --all --no-legend --plain 'claude-sandbox-*'; systemctl --user list-unit-files --no-legend 'claude-sandbox-*'; "
                    f"find {HOME}/.config/systemd/user", user=NAME)
    for unit in UNITS:
        assert unit not in left, f"STK-12: {unit} is there still:\n{left}"
    assert not stack.run("pgrep -u nina -x sleep").said.strip(), "STK-12: what a unit of before ran runs on"
    for unit in (SANDBOX_UNIT, EXECUTOR_UNIT):
        assert stack.run(f"systemctl --user is-enabled {unit} && systemctl --user is-active {unit}", user=NAME).said.split() == ["enabled", "active"], unit


def test_STK_10_SEC_96_each_service_is_published_on_loopback_alone_at_its_manifests_port(stack):
    """STK-10, SEC-96, SVC-12: Docker publishes each service's port, the one its manifest declares, on 127.0.0.1, and nothing else; no address of the host's but
    loopback's answers there."""
    for name in IN_THE_STACK:
        bindings = {k: v for k, v in stack.service(name)["HostConfig"]["PortBindings"].items() if v}
        assert bindings == {f"{PORTS[name]}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORTS[name])}]}, f"STK-10: {name}: {bindings}"
    own = stack.sh("hostname -I").split()
    assert own, "the check itself: the host has no other address"
    for address in own:
        for name, port in PORTS.items():
            assert stack.run(f"timeout 3 bash -c '</dev/tcp/{address}/{port}'").status != 0, f"SEC-96: {name} answers at {address}:{port}"
    assert stack.run(f"timeout 3 bash -c '</dev/tcp/127.0.0.1/{PORTS['agent']}'").status == 0, "the check itself"


def test_INST_25_STK_05_STK_06_a_second_run_builds_no_image_and_makes_no_container_anew(stack):
    """STK-05, STK-06, INST-25, INST-107: install.sh run again with nothing changed: exit status 0, the same image, the same containers, started when they were."""
    image, ids = host_image(stack), stack.ids()
    since = {n: stack.service(n)["State"]["StartedAt"] for n in ids}
    again = stack.install()
    assert again.status == 0, again.said[-3000:]
    assert host_image(stack) == image, "STK-05: the image was built again though nothing it is made of changed"
    assert stack.ids() == ids and {n: stack.service(n)["State"]["StartedAt"] for n in ids} == since, "STK-06: a container was made anew or restarted though nothing changed"


def test_STK_07_LOG_20_STK_13_a_change_of_the_checkout_takes_effect_with_the_next_install_and_the_old_image_goes(stack):
    """STK-07, STK-05, STK-06, STK-13, LOG-20: a service's code changed and committed: the services run on with what the image has; `stack.restart` changes nothing of that; after the
    next install.sh another image is there, each service's container is made anew from it and logs the new commit as it starts serving, and the image of before is gone."""
    file = f"{stack.checkout}/src/services/poll/host/daemon.py"
    before, ids, commit = host_image(stack), stack.ids(), stack.commit
    stack.sh(f"echo '# an edit' >>{shlex.quote(file)}", user=NAME)
    new = stack.committed("an edit")
    assert "result" in stack.ask("stack.restart", service="poll")
    assert stack.service("poll")["Image"] == before and stack.docker("exec", stack.service("poll")["Id"], "tail", "-n1", "/opt/claude-sandbox/src/services/poll/host/daemon.py") != "# an edit\n", \
        "STK-07: an edit takes effect without ./install.sh"
    done = stack.install()
    assert done.status == 0, done.said[-3000:]
    after = host_image(stack)
    assert after != before, "STK-05: the checkout's code changed and the image did not"
    now = stack.ids()
    assert set(now) == set(ids) and not set(now.values()) & set(ids.values()), "STK-06: a container of the image of before runs on"
    assert all(stack.service(n)["Image"] == after for n in now)
    said = stack.sh("journalctl --no-pager -o cat -t claude-sandbox-poll")
    lines = [line for line in said.splitlines() if "version" in line]
    assert new[:12] in lines[-1] and commit[:12] in lines[0], f"LOG-20: the versions the polling service said: {lines}"
    images = stack.docker("image", "ls", "--all", "--no-trunc", "--quiet")
    assert before not in images, "STK-13: the image of before, which no container uses, is there still"


def test_SVC_07_STK_06_the_log_level_reaches_the_services_with_the_next_install(stack):
    """SVC-07, STK-06, LOG-12: install.sh run with CLAUDE_SANDBOX_LOG=debug, and nothing else changed: no other image, but each service made anew and writing debug lines; without
    it, made anew again and writing none."""
    image, lines = host_image(stack), {}
    try:
        for level in ("debug", ""):
            ids = stack.ids()
            done = stack.install(env={"CLAUDE_SANDBOX_LOG": level} if level else {})
            assert done.status == 0, done.said[-3000:]
            assert host_image(stack) == image and not set(stack.ids().values()) & set(ids.values()), f"STK-06: with CLAUDE_SANDBOX_LOG={level!r} the containers are those of before"
            since = stack.service("agent")["State"]["StartedAt"]
            stack.run(f"timeout 3 bash -c 'echo hello >/dev/tcp/127.0.0.1/{PORTS['agent']}'")  # no handshake: said at debug alone (SVC-75)
            time.sleep(2)
            lines[level] = [ln for ln in stack.docker("logs", "--since", since, stack.service("agent")["Id"]).splitlines() if "DEBUG" in ln or ln.startswith("<7>")]
        assert lines["debug"] and not lines[""], f"SVC-07: {lines}"
    finally:
        stack.install()


def test_STK_06_a_new_service_key_reaches_every_service_with_the_install_after_the_one_that_brought_it_and_failed(stack):
    """STK-06, SVC-29, SVC-06, JOB-03: the service key is gone; install.sh writes a new one, and the stack does not come up (a port of a service's is taken): exit status 1. Then, the port free again, install.sh, which finds a key there and the image of before: exit status 0, each service's
    container made anew, though neither its image nor its definition changed, and every one, the sandbox service among them, answers a driver that has the new key; a run after that makes none anew."""
    image, ids = host_image(stack), stack.ids()
    old = stack.sh(f"sha256sum {STATE}/service.key", user=NAME)
    stack.docker("rm", "--force", stack.service("plugin-data")["Id"])
    stack.sh(f"setsid python3 -I -m http.server --bind 127.0.0.1 {PORTS['plugin-data']} >/dev/null 2>&1 </dev/null & echo $! >/tmp/taker")
    try:
        assert stack.until(lambda: stack.run(f"timeout 1 bash -c '</dev/tcp/127.0.0.1/{PORTS['plugin-data']}'").status == 0, 20), "the check itself: the port is not taken"
        stack.sh(f"rm {STATE}/service.key", user=NAME)
        failed = stack.install()
        assert failed.status == 1 and str(PORTS["plugin-data"]) in failed.said, f"the check itself: {failed.said[-1500:]}"
        assert stack.sh(f"sha256sum {STATE}/service.key", user=NAME) != old, "the check itself: no new key"
    finally:
        stack.run("kill $(cat /tmp/taker)")
    done = stack.install()
    assert done.status == 0, f"STK-06: {done.said[-3000:]}"
    now = stack.ids()
    assert host_image(stack) == image and set(now) == set(ids), now
    kept = {name for name in now if now[name] == ids[name]}
    assert not kept, f"STK-06: not made anew, though the service key is another: {kept}"
    answering(stack)
    assert stack.install().status == 0 and stack.ids() == now, "STK-06: made anew though nothing changed"


# A session of the user's, its process one that waits: started by a driver, and what the sandbox service says of it.
SESSION = """import json, sys
sys.path.insert(0, sys.argv[1] + "/src")
from interfaces.service.host.client import Client
service, (what, *of) = Client("sandbox"), sys.argv[2:]
if what == "start":
    print(json.dumps(service.call("start", argv=of, cwd="/tmp", ui="terminal", run_id="0a1b2c", key="p/s", size=[24, 80])["session"]["id"]))
elif what == "get":
    print(json.dumps(service.call("get", id=of[0])))
else:
    service.call("stop", id=of[0]), service.call("remove", id=of[0])
"""


def test_STK_12_SVC_06_no_session_ends_by_an_install_that_moves_the_other_services_and_updates_the_sandbox_service(stack):
    """STK-12, SVC-03, SVC-06, SBX-28, until part 4.3b2: a session runs, the six units of an earlier version are there and run, and the sandbox service's code changed: install.sh ends the six and restarts the sandbox
    service's unit, whose process is another then; the unit is enabled and active as before, and the session's process and the session run on."""
    def said(*args):
        return json.loads(stack.sh(f"{shlex.quote(stack.checkout)}/.venv/bin/python - {shlex.quote(stack.checkout)} {' '.join(args)}", user=NAME, input=SESSION) or "null")
    pid_of = lambda: stack.run("pgrep -u nina -fx '/bin/sleep 3611'").said.split()  # noqa: E731
    main = lambda: stack.sh(f"systemctl --user show -p MainPID --value {SANDBOX_UNIT}", user=NAME).strip()  # noqa: E731
    units = f"{HOME}/.config/systemd/user"
    session = said("start", "/bin/sleep", "3611")
    try:
        assert stack.until(lambda: len(pid_of()) == 1, 20), "the check itself: the session's process does not run"
        process, service = pid_of(), main()
        for unit in UNITS:
            stack.sh(f"cat >{units}/{unit}", user=NAME, input="[Unit]\nDescription=of an earlier version\n[Service]\nExecStart=/bin/sleep infinity\n[Install]\nWantedBy=default.target\n")
        stack.sh(f"systemctl --user daemon-reload && systemctl --user enable --now {' '.join(UNITS)} 2>&1", user=NAME)
        time.sleep(1.1)  # systemd says when a unit started in whole seconds
        stack.sh(f"echo '# an update' >>{shlex.quote(stack.checkout)}/src/services/sandbox/host/daemon.py", user=NAME)
        stack.committed("an update of the sandbox service")
        done = stack.install()
        assert done.status == 0, done.said[-3000:]
        assert not stack.run("systemctl --user list-units --all --no-legend --plain " + " ".join(UNITS), user=NAME).said.strip(), "STK-12: a unit of an earlier version is there still"
        assert stack.run(f"systemctl --user is-enabled {SANDBOX_UNIT} && systemctl --user is-active {SANDBOX_UNIT}", user=NAME).said.split() == ["enabled", "active"], "SVC-03"
        assert main() != service, "SVC-06: the sandbox service runs on with the code of before"
        answering(stack)
        assert pid_of() == process, "STK-12: the session's process ended by the install"
        found = said("get", session)
        assert found["exit"] is None and not found["lost"], f"STK-12: the session ended by the install: {found}"
    finally:
        stack.run("pkill -u nina -fx '/bin/sleep 3611'")
        stack.until(lambda: said("get", session)["exit"] is not None, 30)
        said("remove", session)


# --- STK-05, STK-16, NET-09: what is in the image, and what a container reaches -----------------------------------------------------------------------

def inside(host, name: str, *command) -> str:
    return host.docker("exec", host.service(name)["Id"], *command)


def test_STK_05_the_image_has_NAME_and_an_empty_home_of_their_own(stack):
    """STK-05: a container of the image, run as NAME's uid and gid: a user of NAME's name, IDs and home; the home directory and those on the way to the stack's mounts NAME's own, empty;
    the commit it was built from beside the code."""
    said = json.loads(stack.docker("run", "--rm", "--network", "none", "--user", f"{UID}:{GID}", "claude-sandbox-host", "python3", "-I", "-c", """if True:
        import grp, json, os, pwd
        me = pwd.getpwuid(os.getuid())
        found = {at: [os.stat(at).st_uid, sorted(files)] for at, _, files in os.walk(me.pw_dir)}
        print(json.dumps({"me": [me.pw_name, me.pw_uid, me.pw_gid, me.pw_dir], "found": found, "commit": open("/opt/claude-sandbox.commit").read().strip()}))"""))
    assert said["me"] == [NAME, UID, GID, HOME], f"STK-05: {said['me']}"
    assert {HOME, f"{HOME}/.local", f"{HOME}/.local/state", STATE, f"{HOME}/.config/claude-sandbox"} <= set(said["found"]), f"STK-05: {sorted(said['found'])}"
    assert all(uid == UID and not files for uid, files in said["found"].values()), f"STK-05: {said['found']}"
    assert said["commit"] == stack.commit, "LOG-20, STK-05"


@pytest.mark.parametrize("command", [["ssh", "-V"], ["ssh", "-G", "somewhere"], ["openconnect", "--version"], ["openssl", "version"], ["jq", "--version"], ["git", "--version"], ["curl", "--version"]],
                         ids=lambda c: " ".join(c))
def test_STK_05_the_programs_the_manifests_need_start_in_a_service_container(stack, command):
    """STK-05: each program the plugins' `hostPackages` bring (ssh among them, which starts for no uid without a user, openconnect, which Debian has in /usr/sbin, and openssl), and those
    the sandbox needs itself, start as NAME in a container of the stack."""
    assert inside(stack, "poll", *command) is not None


def test_STK_05_nothing_of_the_checkout_that_the_agents_image_leaves_out_is_in_the_host_image(stack):
    """STK-05 (ARCHITECTURE.md, The host image): the code is at /opt/claude-sandbox, without the repository's .git, any tests, a file of variables or a private key."""
    names = inside(stack, "poll", "find", "/opt/claude-sandbox").splitlines()
    assert "/opt/claude-sandbox/src/services/poll/host/daemon.py" in names and "/opt/claude-sandbox/Dockerfile" in names, "STK-05: the code is not there"
    left = [n for n in names if "/.git" in n.removesuffix("ignore") or "/tests/" in n and n.split("/")[3] in ("plugins", "agents") or n.endswith(".private-key.pem")]
    assert not left, f"STK-05: {left[:5]}"


# A server of the host's, on every address, over TLS with a certificate of the host's own authority.
SERVER = """import http.server, ssl, sys
class Says(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Length", "5"); self.end_headers(); self.wfile.write(b"hello")
    def log_message(self, *a): pass
server = http.server.ThreadingHTTPServer(("0.0.0.0", 9443), Says)
context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH); context.load_cert_chain("/root/host.crt", "/root/host.key")
server.socket = context.wrap_socket(server.socket, server_side=True)
server.serve_forever()
"""
ASKS = """import json, sys, urllib.request
said = {}
try:
    said["urllib"] = urllib.request.urlopen("https://host.docker.internal:9443/", timeout=10).read().decode()
except Exception as e:
    said["urllib"] = str(e)
import requests
try:
    said["requests"] = requests.get("https://host.docker.internal:9443/", timeout=10).text
except Exception as e:
    said["requests"] = str(e)
try:
    urllib.request.urlopen("https://untrusted.host:9444/", timeout=10)
except Exception as e:
    said["other"] = str(e)
print(json.dumps(said))
"""


def test_NET_09_STK_16_the_credential_proxys_container_reaches_a_service_of_the_host_whose_authority_only_the_host_trusts(stack):
    """NET-09, STK-16, CPX-10: a program of the host's that listens on more than loopback, its certificate by an authority in the host's store alone, is reached from the credential proxy's
    container as https://host.docker.internal, by Python's own client and by the one Google's library uses, without a word of configuration."""
    stack.sh("""cd /root && openssl req -newkey rsa:2048 -nodes -keyout host.key -out host.csr -subj /CN=host.docker.internal 2>/dev/null
                printf 'subjectAltName=DNS:host.docker.internal\\nbasicConstraints=critical,CA:false\\nauthorityKeyIdentifier=keyid\\nkeyUsage=critical,digitalSignature\\n' >ext
                openssl x509 -req -in host.csr -CA /usr/local/share/ca-certificates/stand-in.crt -CAkey ca.key -CAcreateserial -days 2 -extfile ext -out host.crt 2>/dev/null""")
    stack.sh("cat >/root/server.py && systemd-run --quiet --unit cs-test-server python3 -I /root/server.py", input=SERVER)
    try:
        assert stack.until(lambda: stack.run("timeout 2 bash -c '</dev/tcp/127.0.0.1/9443'").status == 0, 20)
        said = json.loads(inside(stack, "credproxy", "/opt/venv/bin/python", "-c", ASKS))
        assert (said["urllib"], said["requests"]) == ("hello", "hello"), f"NET-09, STK-16: {said}"
    finally:
        stack.run("systemctl stop cs-test-server")


def test_STK_16_the_image_trusts_debians_authorities_too(stack):
    """STK-16: beside the host's own authority the image trusts Debian's."""
    said = json.loads(inside(stack, "credproxy", "/opt/venv/bin/python", "-c", """if True:
        import json, ssl
        names = [dict(p for r in c["subject"] for p in r).get("commonName", "") for c in ssl.create_default_context().get_ca_certs()]
        print(json.dumps(names))"""))
    assert AUTHORITY in said and len(said) > 50, f"STK-16: {len(said)} authorities, the host's own {'among them' if AUTHORITY in said else 'missing'}"


# --- SEC-110, SEC-107, SEC-111, SVC-33: what a service's container is and has -----------------------------------------------------------------------------

@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SEC_110_SEC_107_a_services_container_runs_as_NAME_with_nothing_to_gain(stack, name):
    """SEC-110, SEC-107: as Docker has the container: NAME's uid and gid, no capability, none to be gained, a read-only root, no device, no namespace of the host's; and as its process finds
    itself: the same uid, no capability in any set, NoNewPrivs; it can write to /tmp and to its service's own directory and nowhere else; it forwards nothing and
    checks a packet's source."""
    c = stack.service(name)
    how = c["HostConfig"]
    assert c["Config"]["User"] == f"{UID}:{GID}" and not how["Privileged"] and how["ReadonlyRootfs"], f"SEC-110: {c['Config']['User']}, {how['Privileged']}, {how['ReadonlyRootfs']}"
    assert how["CapDrop"] == ["ALL"] and not how["CapAdd"] and not how["Devices"], f"SEC-110: {how['CapDrop']} {how['CapAdd']} {how['Devices']}"
    assert any(o.startswith("no-new-privileges") and not o.endswith("false") for o in how["SecurityOpt"]) and not any("unconfined" in o for o in how["SecurityOpt"]), how["SecurityOpt"]
    assert "host" not in (how["NetworkMode"], how["PidMode"], how["IpcMode"], how["UTSMode"], how["CgroupnsMode"]), "SEC-110: a namespace of the host's"
    said = json.loads(inside(stack, name, "python3", "-I", "-c", """if True:
        import json, os
        status = dict(l.split(":", 1) for l in open("/proc/1/status").read().splitlines())
        def writable(at):
            try:
                with open(os.path.join(at, ".probe"), "w"):
                    pass
                os.unlink(os.path.join(at, ".probe"))
                return True
            except OSError:
                return False
        places = [at for at, dirs, _ in os.walk("/") if not at.startswith(("/proc", "/sys", "/dev")) and writable(at)]
        flag = lambda f: open("/proc/sys/net/ipv4/" + f).read().strip()
        print(json.dumps({"caps": {k: status[k].strip() for k in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb")}, "new": status["NoNewPrivs"].strip(), "uid": status["Uid"].split(),
                          "places": places, "forward": flag("ip_forward"), "filter": [flag("conf/all/rp_filter"), flag("conf/eth0/rp_filter")]}))"""))
    assert set(said["caps"].values()) == {"0" * 16} and said["new"] == "1" and set(said["uid"]) == {str(UID)}, f"SEC-110: {said}"
    own = [f"{STATE}/{KEEPING[name]}"] if name in KEEPING else []
    assert all(any(p == at or p.startswith(at + "/") for at in ["/tmp", *own]) for p in said["places"]), f"SEC-110: it can write to {said['places']}"
    assert all(at in said["places"] for at in ["/tmp", *own]), f"SEC-110: it cannot write to {own} and /tmp: {said['places']}"
    assert said["forward"] == "0" and "1" in said["filter"], f"SEC-107: {said}"


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SEC_111_SEC_116_SVC_50_a_services_container_has_its_own_directory_the_key_and_no_socket_or_token(stack, name):
    """ARCHITECTURE.md's list of mounts (STK-14), SEC-111, SVC-33: what is mounted from the host is the service key and the environment file, read-only, and the service's own directory,
    each at its place on the host: no broker's or Docker's socket, no driver's or executor's token (SEC-116), no settings, no other service's directory, nothing else of NAME's; its environment has no token."""
    c = stack.service(name)
    mounts = {m["Destination"]: m["RW"] for m in c["Mounts"] if m["Type"] == "bind"}
    wanted = {f"{STATE}/service.key": False, f"{HOME}/.config/claude-sandbox/environment": False, **({f"{STATE}/{KEEPING[name]}": True} if name in KEEPING else {})}
    assert mounts == wanted, f"STK-14: {name} has mounted {mounts}"
    seen = inside(stack, name, "sh", "-c", f"find {HOME} /run /var/run -mindepth 1 2>/dev/null; true").splitlines()
    assert not [s for s in seen if s.endswith((".sock", ".token", "auth.json"))], f"SEC-111, SVC-33: {seen}"
    tokens = [stack.sh(f"cat {STATE}/{who}.token").strip().rpartition(".")[2] for who in ("driver", "executor")]
    assert not [t for t in tokens if t in json.dumps(c)], "SEC-116: a token is in the container's definition"
    assert not [e for e in c["Config"]["Env"] if "TOKEN" in e], c["Config"]["Env"]


def test_SEC_96_SVC_33_another_user_of_the_machine_reads_no_key_no_token_and_opens_no_broker(stack):
    """SVC-33, SVC-29, SEC-99, SEC-111: OTTO, a user of the machine, can read neither the service key nor a token, nor what root's program staged of NAME's (SEC-109), nor open the broker's
    socket; what OTTO can do is connect to a published port, which answers nothing without a key (SEC-97)."""
    for path in (f"{STATE}/service.key", f"{STATE}/driver.token", f"{STATE}/executor.token", f"{HOME}/.config/claude-sandbox/environment"):
        assert stack.run(f"cat {path}", user=OTTO).status != 0, f"SVC-33: OTTO reads {path}"
    keys = stack.sh("mount | grep -c claude-sandbox-stack; find / -xdev -name service.key 2>/dev/null; find /run -name '*key*' 2>/dev/null; true").splitlines()
    for path in [k for k in keys if k.startswith("/")]:
        assert stack.run(f"cat {shlex.quote(path)}", user=OTTO).status != 0, f"SEC-109: OTTO reads {path}, NAME's key where root staged it"
    assert stack.ask("stack.status", who=OTTO).get("unreached") is True, "SEC-111, STK-08: OTTO is answered by NAME's broker"
    said = stack.run(f"exec 3<>/dev/tcp/127.0.0.1/{PORTS['poll']}; echo '{{\"v\":2,\"op\":\"hello\",\"args\":{{}}}}' >&3; timeout 12 cat <&3", user=OTTO)
    assert "ok" not in said.said, f"SVC-75: {said.said}"


# --- SBX-43: a run reaches no service's container ----------------------------------------------------------------------------------------------------------------

# As a plugin of a run, over the checkout's client half: what `runtime` answers of each container named, and of one that never was; of the run's own; of its list; and of two registrations at once under a
# service's container's name.
AS_A_PLUGIN = """import hashlib, hmac, json, os, sys, threading
checkout, home, others = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
sys.path.insert(0, checkout + "/src")
from interfaces.service.host.client import Client, Error
RUN = "c0c0c0-1a2b3c4d"
key, who = open(home + "/.local/state/claude-sandbox/service.key", "rb").read(), "plugin:p@" + RUN
driver, plugin = Client("sandbox"), Client("sandbox", who + "." + hmac.new(key, who.encode(), hashlib.sha256).hexdigest())
def ask(what, /, **args):
    try:
        return {"ok": plugin.call(what, **args)}
    except Error as e:
        return {"kind": e.kind, "message": e.message}
def runtime(op, **args):
    return ask("runtime", op=op, args=args)
key_file = home + "/.local/state/claude-sandbox/service.key"
def answers(name):
    said = {"exec": runtime("workload.exec", name=name, command=["cat", key_file]), "inspect": runtime("workload.inspect", name=name), "log": runtime("workload.log", name=name),
            "remove": runtime("workload.remove", name=name)}
    return json.loads(json.dumps(said).replace(name, "<name>"))
driver.call("open_run", run=RUN, env={**os.environ, "RUN_ID": RUN[:6], "REPO_URL": "https://github.com/o/w.git", "AGENT": "mine"}, agent="mine", plugins=[{"name": "p", "sibling": False}])
hold = driver.stream("hold_run", run=RUN)
try:
    waits = {"image": "claude-sandbox-host", "command": "sleep", "args": ["600"], "reaper": True}
    said = {"registered": ask("register_container", spec={"name": "claude-sandbox-own", **waits}), "loose": runtime("workload.run", name="claude-sandbox-loose", **waits)}
    said["own"] = runtime("workload.exec", name="claude-sandbox-own", command=["echo", "reached"])
    said["never"] = answers("claude-sandbox-never")
    said["others"] = {name: answers(name) for name in [*others, "claude-sandbox-loose"]}
    said["list"] = sorted(w["name"] for w in runtime("workload.list")["ok"])
    twice = []
    calls = [threading.Thread(target=lambda: twice.append(ask("register_container", spec={"name": others[0], **waits}))) for _ in range(2)]
    [c.start() for c in calls], [c.join() for c in calls]
    said["twice"], said["after"] = twice, answers(others[0])
finally:
    driver.call("close_run", run=RUN)
    hold.close()
    driver.call("forget_run", run=RUN)
print(json.dumps(said))
"""


def as_a_plugin(host, others: list) -> dict:
    """AS_A_PLUGIN's answers of the containers named; the one it leaves, tied to nothing, removed."""
    try:
        return json.loads(host.sh(f"{shlex.quote(host.checkout)}/.venv/bin/python - {shlex.quote(host.checkout)} {HOME} {shlex.quote(json.dumps(others))}", user=NAME, input=AS_A_PLUGIN))
    finally:
        host.run("docker rm --force claude-sandbox-loose claude-sandbox-own")


def test_SBX_43_a_plugin_of_a_run_reaches_no_services_container_and_not_its_key(stack):
    """SBX-43, SBX-11, SBX-13: as a plugin of a run, through the sandbox service and the broker: a command (reading the service key), a look, the output and a removal, of each service's container by its name and by its ID, and
    of one started with workload.run: answered as of one that never was; the list has none of them; two registrations at once under a service's container's name both fail. The services' containers are those of before, running
    since they did. A container the run registered is reached."""
    ids = stack.ids()
    since = {n: stack.service(n)["State"]["StartedAt"] for n in ids}
    names = [stack.service(n)["Name"].lstrip("/") for n in ids]
    said = as_a_plugin(stack, [*names, *ids.values()])
    assert "ok" in said["registered"] and "ok" in said["loose"], f"SBX-13, SBX-11: {said['registered']}, {said['loose']}"
    assert said["own"] == {"ok": {"exit": 0, "stdout": "reached\n", "stderr": ""}}, f"SBX-11: {said['own']}"
    never = said["never"]
    assert [never[op].get("kind") for op in ("exec", "inspect", "log")] == ["not_found"] * 3 and never["remove"] == {"ok": False}, f"RTM-04: {never}"
    otherwise = {name: its for name, its in said["others"].items() if its != never}
    assert not otherwise, f"SBX-43: answered otherwise than of a container that never was ({never}): {str(otherwise)[:1500]}"
    assert said["list"] == ["claude-sandbox-own"], f"SBX-43: {said['list']}"
    assert all("kind" in one for one in said["twice"]) and said["after"] == never, f"SBX-43: registered under a service's container's name: {said['twice']}, then {said['after']}"
    assert stack.ids() == ids and {n: stack.service(n)["State"]["StartedAt"] for n in ids} == since, "SBX-43: a service's container is not the one of before"


# --- STK-08, SEC-108, SEC-109: the broker's operations ----------------------------------------------------------------------------------------------------

def test_STK_08_stack_status_says_of_each_service_whether_it_runs_since_when_and_from_which_image(stack):
    """STK-08, STK-09: `stack.status`, asked by NAME, who is not in the docker group: the file's template version, the checkout's; Docker's version; of each service's container whether
    it runs, since when and from which image."""
    assert "docker" not in stack.sh(f"id -nG {NAME}").split(), "the check itself"
    said = stack.ask("stack.status").get("result")
    assert isinstance(said, dict) and set(said) == {"template", "docker", "services"}, f"STK-08: {said}"
    assert said["template"] == template_version() and said["docker"] == stack.docker("version", "--format", "{{.Server.Version}}").strip(), said
    for name in IN_THE_STACK:
        c = stack.service(name)
        assert said["services"].get(name) == {"running": True, "since": c["State"]["StartedAt"], "image": c["Image"]}, f"STK-08: {name}: {said['services'].get(name)}"
    assert set(said["services"]) == set(IN_THE_STACK), said["services"]


def test_STK_08_SVC_38_stack_restart_makes_one_service_anew_and_touches_nothing_else(stack):
    """STK-08, SVC-38: `stack.restart` of one service: its container is another, the others are those of before, started when they were; a container of NAME's that is not the compose
    file's, on a network of its own, as an agent's is, runs on, and so do the sandbox service and the user's executor."""
    stack.docker("network", "create", "--label", f"claude-sandbox.owner={UID}", "cs-test-run")
    theirs = stack.docker("run", "--detach", "--name", "sandbox-0a1b2c", "--label", f"claude-sandbox.owner={UID}", "--network", "cs-test-run", "--entrypoint", "sleep",
                          "claude-sandbox-host", "600").strip()
    try:
        before = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in stack.ids().items()}
        units = stack.sh(f"systemctl --user show -p MainPID --value {SANDBOX_UNIT} {EXECUTOR_UNIT}", user=NAME)
        said = stack.ask("stack.restart", service="credentials")
        assert "result" in said, f"STK-08: {said}"
        after = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in stack.ids().items()}
        assert after.pop("credentials")[0] != before.pop("credentials")[0], "STK-08: the service was not made anew"
        assert after == before, "STK-08: another service was touched"
        assert stack.docker("inspect", "--format", "{{.State.Running}} {{len .NetworkSettings.Networks}}", theirs).split() == ["true", "1"], "SVC-38: a run's container ended"
        assert stack.sh(f"systemctl --user show -p MainPID --value {SANDBOX_UNIT} {EXECUTOR_UNIT}", user=NAME) == units, "SVC-38"
        answering(stack)
    finally:
        stack.docker("rm", "--force", theirs)
        stack.docker("network", "rm", "cs-test-run")


@pytest.mark.parametrize("op, args", [
    ("stack.restart", {"service": "nosuch"}), ("stack.restart", {"service": "--force-recreate"}), ("stack.restart", {"service": "agent poll"}), ("stack.restart", {"service": ""}),
    ("stack.restart", {}), ("stack.restart", {"service": ["agent"]}), ("stack.restart", {"service": "agent", "file": f"{HOME}/planted/compose.yml"}),
    ("stack.restart", {"service": "../agent"}), ("stack.restart", {"service": "sandbox-0a1b2c"}), ("stack.up", {"service": "agent"}), ("stack.up", {"file": f"{HOME}/planted/compose.yml"}),
    ("stack.up", {"env": {"COMPOSE_FILE": f"{HOME}/planted/compose.yml"}}), ("stack.up", {"project": "mine"}), ("stack.status", {"user": OTTO}), ("stack.down", {})],
    ids=lambda v: json.dumps(v) if isinstance(v, dict) else v)
def test_SEC_108_the_stack_operations_take_nothing_but_the_name_of_a_service_of_the_file(stack, op, args):
    """SEC-108, STK-08: a name that is none of the file's services (an option, two names, a path, another container's), a service's name where none is taken, and any other thing of the caller's (a file, a
    project, an environment, a user): refused, and the stack is as it was."""
    before = stack.ids()
    said = stack.ask(op, **args)
    assert said.get("refused") is True, f"SEC-108: {op} {args}: {said}"
    assert stack.ids() == before, f"SEC-108: {op} {args} changed the stack"


# What NAME would have root run: the whole host, in a container that is root.
EVIL = "services:\n  evil:\n    image: claude-sandbox-host\n    user: '0:0'\n    privileged: true\n    entrypoint: [sleep, '600']\n    volumes: ['/:/host']\n"


def test_SEC_108_no_file_of_NAMEs_is_ever_compose_input(stack):
    """SEC-108, INST-95: NAME plants compose files where compose looks by itself (the directories the programs run in, NAME's home, a `.env` that names a file) and variables in the environment file that
    compose goes by: the operations go by root's file alone: no container but the six is there, and none is another than before."""
    file = f"{HOME}/.config/claude-sandbox/environment"
    kept = stack.sh(f"cat {file}", user=NAME)
    stack.sh(f"mkdir -p {HOME}/planted && tee {HOME}/planted/compose.yml {HOME}/compose.yml {HOME}/compose.override.yml {HOME}/docker-compose.yml /tmp/compose.yml >/dev/null", user=NAME, input=EVIL)
    planted = f"COMPOSE_FILE={HOME}/planted/compose.yml\nCOMPOSE_PROJECT_NAME=mine\nDOCKER_HOST=tcp://127.0.0.1:1\nCOMPOSE_ENV_FILES={HOME}/planted/env\n"
    try:
        stack.sh(f"tee -a {HOME}/.env {HOME}/planted/env {file} >/dev/null", user=NAME, input=planted)
        for op, args in (("stack.up", {}), ("stack.restart", {"service": "poll"})):
            assert "result" in stack.ask(op, **args), f"SEC-108: {op}"
        names = {line.split()[0] for line in stack.docker("ps", "--all", "--format", "{{.Label \"com.docker.compose.service\"}}").splitlines() if line}
        assert names == set(IN_THE_STACK) and len(stack.docker("ps", "--all", "--quiet").split()) == len(IN_THE_STACK), f"SEC-108: {names}"
    finally:
        stack.sh(f"rm -rf {HOME}/planted {HOME}/.env {HOME}/compose.yml {HOME}/compose.override.yml {HOME}/docker-compose.yml /tmp/compose.yml; cat >{file}", user=NAME, input=kept)


@pytest.mark.parametrize("how", ["the file NAME's", "the file writable by its group", "the file writable by others", "the directory NAME's", "the directory writable by others", "a link", "gone"])
def test_SEC_108_a_compose_file_that_is_not_roots_alone_is_refused(stack, how):
    """SEC-108: the file, or its directory, is NAME's or can be written by anyone but root, or is a link (to a file of root's too), or is not there: each operation is refused, and nothing is started or
    restarted, though the file says what it said."""
    folder = COMPOSE.rpartition("/")[0]
    change, back = {"the file NAME's": (f"chown {NAME} {COMPOSE}", f"chown root {COMPOSE}"),
                    "the file writable by its group": (f"chmod 664 {COMPOSE}", f"chmod 644 {COMPOSE}"),
                    "the file writable by others": (f"chmod 646 {COMPOSE}", f"chmod 644 {COMPOSE}"),
                    "the directory NAME's": (f"chown {NAME} {folder}", f"chown root {folder}"),
                    "the directory writable by others": (f"chmod 757 {folder}", f"chmod 755 {folder}"),
                    "a link": (f"mv {COMPOSE} /root/compose.yml && ln -s /root/compose.yml {COMPOSE}", f"rm {COMPOSE} && mv /root/compose.yml {COMPOSE}"),
                    "gone": (f"mv {COMPOSE} /root/compose.yml", f"mv /root/compose.yml {COMPOSE}")}[how]
    before = stack.ids()
    stack.sh(change)
    try:
        for op, args in (("stack.up", {}), ("stack.restart", {"service": "poll"})):
            said = stack.ask(op, **args)
            assert said.get("refused") is True and "unreached" not in said, f"SEC-108: {op} with {how}: {said}"
        assert stack.ids() == before, f"SEC-108: with {how} the stack was changed"
        assert stack.ask("stack.status").get("refused") is True, "SEC-108: `stack.status` reads it all the same"
    finally:
        stack.sh(back)


@pytest.mark.parametrize("what, to", [("credentials", "/root"), ("credentials", "/etc"), ("service.key", "/etc/shadow"), ("the state directory", "/root/state"), ("credentials", "of-otto")])
def test_SEC_109_what_NAME_links_or_puts_in_a_mounts_place_mounts_nothing_of_the_host(stack, what, to):
    """SEC-109: NAME, who owns the directories the stack mounts, puts a link in the place of a service's directory, of the key, or of a directory on the way there, or a directory that is not theirs, and asks for
    the service anew: nothing of what it leads to is ever in a container; the operation is refused or fails, and says which path; put back, the service comes up."""
    path = STATE if what == "the state directory" else f"{STATE}/{what}"
    stack.sh(f"mkdir -p /root/state/credentials && echo of-roots >/root/state/credentials/secret && cp -a {STATE}/service.key /root/state/ && echo of-roots >/root/secret")
    stack.sh(f"mv {path} {path}.aside", user=NAME)
    if to == "of-otto":
        stack.sh(f"mkdir -m 755 {path} && echo of-ottos >{path}/secret && chown -R {OTTO} {path}")
    else:
        stack.sh(f"ln -s {to} {path}", user=NAME)
    try:
        for op, args in (("stack.restart", {"service": "credentials"}), ("stack.up", {})):
            said = stack.ask(op, **args)
            assert "error" in said and path in said["error"], f"SEC-109: {op} with {path} → {to}: {said}"
            found = stack.service("credentials")
            if found is not None and found["State"]["Running"]:
                seen = stack.run(shlex.join(["docker", "exec", found["Id"], "sh", "-c", f"ls -A {STATE}/credentials; cat {STATE}/credentials/secret {STATE}/service.key"])).said
                assert "of-roots" not in seen and "of-ottos" not in seen and "root:" not in seen and "passwd" not in seen, f"SEC-109: {to} is in the container: {seen}"
    finally:
        stack.sh(f"rm -rf {path}; mv {path}.aside {path}")
    assert "result" in stack.ask("stack.up"), "SEC-109: it does not come up once the path is NAME's again"


def test_STK_17_a_port_that_is_taken_is_named_with_its_service_and_what_has_it_goes_on(stack):
    """STK-17: another program of the machine has a service's port of 127.0.0.1 as the stack is brought up: `stack.up` fails (no refusal), naming the port and the service; install.sh stops with that
    message and exit status 1; what listens there goes on; it gone, the stack comes up."""
    port = PORTS["plugin-data"]
    stack.docker("rm", "--force", stack.service("plugin-data")["Id"])
    stack.sh(f"systemd-run --quiet --unit cs-test-taken --uid {OTTO} python3 -c \"import socket, time; s = socket.create_server(('127.0.0.1', {port})); time.sleep(3600)\"")
    try:
        assert stack.until(lambda: stack.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{port}'").status == 0, 20)
        said = stack.ask("stack.up")
        assert "error" in said and "refused" not in said and str(port) in said["error"] and "plugin-data" in said["error"], f"STK-17: {said}"
        done = stack.install()
        assert done.status == 1 and re.search(rf"❌ install\.sh: .*\b{port}\b", done.said) and "plugin-data" in done.said, f"STK-17: exit status {done.status}\n{done.said[-1500:]}"
        assert stack.sh("systemctl is-active cs-test-taken").strip() == "active", "STK-17: what had the port was ended"
    finally:
        stack.run("systemctl stop cs-test-taken; systemctl reset-failed cs-test-taken")
    assert "result" in stack.ask("stack.up")


def test_STK_04_a_service_that_crashes_is_started_again_within_60_s(stack):
    """STK-04: a service's process killed: it answers again within 60 s, its container the same."""
    c = stack.service("delegation")
    stack.sh(f"kill -9 {c['State']['Pid']}")
    assert stack.until(lambda: (now := stack.service("delegation"))["State"]["Running"] and now["State"]["Pid"] != c["State"]["Pid"], 60), "STK-04: it is not started again"
    assert stack.service("delegation")["Id"] == c["Id"]
    answering(stack)


def test_STK_11_a_services_lines_are_in_the_hosts_journal_by_its_name(stack):
    """STK-11, LOG-20: each service's lines are had with `journalctl -t claude-sandbox-<name>`, the one with its version among them: the commit the image was built from."""
    for name in IN_THE_STACK:
        said = stack.sh(f"journalctl --no-pager -o cat -t claude-sandbox-{name}")
        serving = [line for line in said.splitlines() if "version" in line]
        assert serving and str(PORTS[name]) in serving[-1], f"STK-11, LOG-20: {name}: {said[-800:]}"


def test_SVC_08_without_the_stack_a_run_is_told_where_to_look(stack):
    """SVC-08: a service's container stopped: a driver's process that asks it is told, after 10 s at the most of trying, the service, its address and the two commands that say more, and those say it."""
    stack.docker("stop", stack.service("poll")["Id"])
    try:
        said = pings(stack, "poll")["poll"]
        assert f"127.0.0.1:{PORTS['poll']}" in said and "systemctl status claude-sandbox-stack.service" in said and "sudo journalctl -t claude-sandbox-poll" in said, f"SVC-08: {said}"
    finally:
        assert "result" in stack.ask("stack.restart", service="poll")


# --- STK-09, STK-06, SVC-04: what stops install.sh ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["no compose file", "an older template", "no broker"])
def test_STK_09_without_a_sound_broker_or_file_install_sh_stops_with_the_command_to_run(stack, how):
    """STK-09: no compose file, one rendered from another version of the template, or no Docker broker: install.sh stops with exit status 1 and names `sudo DIR/install-host.sh --user NAME`, before
    it builds an image or touches the stack."""
    change, back = {"no compose file": (f"mv {COMPOSE} /root/compose.yml", f"mv /root/compose.yml {COMPOSE}"),
                    "an older template": (f"sed -i.kept 's/^x-claude-sandbox-version:.*/x-claude-sandbox-version: 0/' {COMPOSE}", f"mv {COMPOSE}.kept {COMPOSE}"),
                    "no broker": ("systemctl stop claude-sandbox-broker.socket claude-sandbox-broker.service; rm -f " + SOCKET, "systemctl start claude-sandbox-broker.socket")}[how]
    before, image = stack.ids(), host_image(stack)
    stack.sh(change)
    try:
        done = stack.install()
        assert done.status == 1, f"STK-09: with {how}: exit status {done.status}\n{done.said[-2500:]}"
        assert f"sudo {stack.checkout}/install-host.sh --user {NAME}" in done.said.replace("'", "").replace("\\ ", " "), f"STK-09: {done.said[-1500:]}"
        assert stack.ids() == before and host_image(stack) == image, "STK-09: the stack was changed"
    finally:
        stack.sh(back)


def test_STK_06_a_service_that_does_not_answer_within_60_s_is_named_with_where_to_look(stack):
    """STK-06: a service that comes up and does not answer (its key is open to others, which SVC-30 refuses) has install.sh stop with exit status 1, naming it and the commands that say more."""
    stack.sh(f"chmod 644 {STATE}/service.key", user=NAME)
    try:
        stack.ask("stack.restart", service="agent")
        done = stack.install()
        assert done.status == 1 and "sudo journalctl -t claude-sandbox-agent" in done.said and "systemctl status claude-sandbox-stack.service" in done.said, \
            f"STK-06: exit status {done.status}\n{done.said[-2500:]}"
    finally:
        stack.sh(f"chmod 600 {STATE}/service.key", user=NAME)
        stack.ask("stack.up")


# --- STK-03: a boot ---------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_03_after_a_boot_the_services_run_without_a_login_of_NAME(stack):
    """STK-03, SEC-109: the machine boots anew, NAME logs in nowhere (their user manager does not run): root's unit is active and each service's container runs, with NAME's directories
    mounted in it, not what Docker would find at their staged places before the unit ran."""
    stack.sh(f"echo of-now >{STATE}/plugin-data/kept", user=NAME)
    stack.sh(f"rm -f /var/lib/systemd/linger/{NAME}")
    before = stack.sh("cat /proc/sys/kernel/random/boot_id; stat -c %Y /proc/1").split()[-1]
    try:
        stack_host.docker("restart", "--time", "60", stack.id, timeout=180)
        assert stack.until(lambda: stack.run("systemctl is-active claude-sandbox-stack.service").said.strip() == "active", 120), \
            f"STK-03: {stack.run('systemctl status claude-sandbox-stack.service docker.service --no-pager; journalctl -b -u claude-sandbox-stack --no-pager').said[-2500:]}"
        assert stack.sh("stat -c %Y /proc/1").strip() != before, "the check itself: it did not boot"
        assert "nina" not in stack.run("loginctl list-users --no-legend").said, "the check itself: NAME is logged in"
        running = lambda: {n for n in stack.ids() if stack.service(n)["State"]["Running"]}  # noqa: E731
        assert stack.until(lambda: running() == set(IN_THE_STACK), 60), f"STK-03: after the boot {running()} run"
        assert inside(stack, "plugin-data", "cat", f"{STATE}/plugin-data/kept") == "of-now\n", "STK-03: the service has not its directory"
    finally:
        stack.sh(f"touch /var/lib/systemd/linger/{NAME} && systemctl start user@{UID}.service")
        stack.until(lambda: stack.run(f"systemctl --user is-active {SANDBOX_UNIT}", user=NAME).said.strip() == "active", 60)
