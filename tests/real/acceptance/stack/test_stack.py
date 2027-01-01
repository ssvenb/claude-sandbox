"""The services' stack on a real Docker under a real systemd (REQUIREMENTS.md › Services › The services' containers: STK-01, STK-02, STK-04, STK-06 to STK-11, STK-16, STK-28, STK-30, STK-33, STK-38 to STK-40, STK-46, STK-47; ›
Service daemons: SVC-01, SVC-07, SVC-08, SVC-10, SVC-12, SVC-38, SVC-71; › The sandbox service: SBX-43; › The runs' networks: NET-09; › Logging: LOG-20; › install-host.sh: INST-10; SECURITY.md:
SEC-96, SEC-107 to SEC-111, SEC-116, SEC-123), for stage 4, steps 5.3, 5.6, 5.7, 5.11 and 5.12 of stage 5 and step 6.3 of stage 6: the seven services in containers, and what the images have, which install.sh builds here, in a clone (out of the archive: test_stack_archive.py). The keys: test_stack_secrets.py. The runs beside them: test_stack_runs.py; the stack's executor and the options: test_stack_beside.py; the sweep: there too.

On a host of the test's own (stack_host.py), where install-host.sh has run as root and install.sh as the user NAME, once for the module; each test leaves the stack
as it found it: up, of this checkout. A boundary is tried as whoever it is to hold off would: NAME, who owns every file but root's and may ask the broker; and
OTTO, another user of the machine."""
import json
import re
import shlex
import time

import pytest
from support.harness import REPO

from acceptance import stack_host
from acceptance.services import PORTS, where_to_look
from acceptance.stack_host import COMPOSE, DATA, HOME, HOMES, INSIDE, KEPT, NAME, ROOTS, SOCKET, STACKS, STATE, UID, GID, WORKSPACES, Up, all_run, answering, as_a_driver, at_home, confined, images, kept, of_itself, only_the_brokers, pings, places, service_key, token
from acceptance.stack_stub import DRIVERS_IMAGE, EVERY, IN_THE_STACK, OF_DRIVERS, OF_THE_SANDBOX, RUNS_IMAGE, SERVICES_IMAGE, image_of, template_version

OTTO = "otto"
HERE = [n for n in EVERY if n not in OF_DRIVERS["web"]]  # this file's host is installed without the web driver, whose containers are test_stack_web.py's
# What each service has mounted to write to (SVC-10; ARCHITECTURE.md, The stack).
KEEPING = {"agent": [f"{STATE}/agent", HOMES], **{n: [f"{STATE}/{n}"] for n in ("credentials", "plugin-data", "credproxy", "delegation")}, "poll": [],
           "sandbox": [*(f"{STATE}/{d}" for d in ("sessions", "runs", "volumes", "agent/homes")), WORKSPACES, DATA]}
AUTHORITY = "stand-in authority of the host"  # a certificate authority that this host trusts, and nobody else (STK-16)

@pytest.fixture(scope="module")
def bare():
    """The host with nothing of the sandbox's on it but the checkout and an authority of its own."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        h.sh(f"""openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/ca.key -out /usr/local/share/ca-certificates/stand-in.crt -days 3 -subj '/CN={AUTHORITY}' \\
                   -addext keyUsage=critical,keyCertSign,cRLSign 2>/dev/null
                 update-ca-certificates >/dev/null 2>&1""")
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
        if set(host.ids()) != set(host.services):
            host.ask("stack.up")
        host.until(lambda: all(v == "pong" for v in pings(host, *PORTS).values()), 60, 1)


# --- STK-02, STK-09, INST-10: what root sets up ------------------------------------------------------------------------------------------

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


def test_STK_02_the_compose_file_is_roots_alone_to_read_and_to_write(host):
    """STK-02, SEC-108: /etc/claude-sandbox/compose.yml, a file, root's, 0600, since a proxy's address in it may hold a password, in a directory only root can write; it is the one file there, before install.sh and after it: NAME neither reads, writes nor replaces it."""
    said = host.run(f"stat -c '%F %U:%G %a' {COMPOSE} /etc/claude-sandbox")
    assert said.said.splitlines() == ["regular file root:root 600", "directory root:root 755"], f"STK-02: {said.said}"
    assert host.sh("ls -A /etc/claude-sandbox").split() == ["compose.yml"], f"STK-02: beside it there is {host.sh('ls -A /etc/claude-sandbox').split()}"
    for command in (f"cat {COMPOSE}", f"echo >>{COMPOSE}", f"mv {COMPOSE} /tmp/x", "touch /etc/claude-sandbox/other.yml"):
        assert host.run(command, user=NAME).status != 0, f"STK-02: NAME may do `{command}`"


# --- STK-05, STK-06, STK-10, STK-30: what install.sh sets up ---------------------------------------------------------------------------------------

def test_STK_06_STK_01_SVC_01_install_sh_brings_the_stack_up_and_every_service_answers(stack):
    """STK-06, STK-01, STK-30, SVC-01: install.sh ends with exit status 0; each of the seven services, the stack's executor, the sweep and the orchestrator driver run as exactly one container of the project claude-sandbox, each from the image that STK-38 gives it, which are three,
    and no other container is there; each answers the `ping` of a driver's process in its container."""
    listed = [line.split("|") for line in stack.docker("ps", "--all", "--format", '{{.Label "com.docker.compose.project"}}|{{.Label "com.docker.compose.service"}}|{{.State}}').splitlines()]
    assert sorted(listed) == sorted(["claude-sandbox", n, "running"] for n in HERE), f"STK-01, STK-30: {listed}"
    its = images(stack)
    assert len(set(its.values())) == 3, f"STK-38: {its}"
    others = {name: stack.service(name)["Image"] for name in HERE if stack.service(name)["Image"] != its[image_of(name)]}
    assert not others, f"STK-30, STK-38: another image than {({n: image_of(n) for n in others})} run {others}"
    answering(stack)


def test_STK_21_SVC_10_the_directories_the_stack_mounts_are_NAMEs_in_the_volume_and_nothing_of_them_in_the_home(stack):
    """STK-21, SVC-10: each directory of a service's is in the stack's volume, NAME's, 0700: root's program made it (Docker would have made it root's); and in the home nothing of all this was made, no key and no token either (STK-29)."""
    folders = [kept(d) for its in KEEPING.values() for d in its]
    said = stack.run(f"stat -c '%U %a %n' {' '.join(folders)}").said.splitlines()
    assert all(line.startswith(f"{NAME} 700 ") for line in said) and len(said) == len(folders), f"STK-21: {said}"
    assert not stack.sh(f"find {HOME} -user root 2>/dev/null; true"), "STK-21: something in NAME's directories is root's"
    there = set(stack.sh(f"find {at_home(STATE)} {at_home(WORKSPACES)} {at_home(DATA)} -mindepth 1 2>/dev/null; true").splitlines())
    assert not there, f"STK-21: in the home there is {sorted(there)}"


def test_INST_158_there_is_no_unit_of_the_sandboxs_but_the_docker_brokers_two(stack):
    """INST-158, STK-01, STK-30, JOB-03, SVC-63: after both installers on a machine that had no sandbox: of every unit file, drop-in and link that systemd's managers go by, and of every unit that they have, whoever's, those of the sandbox's by name or by what is in them are the Docker broker's service and its socket: no other service, socket, timer or mount."""
    only_the_brokers(stack, "after the installation")


def test_INST_158_install_sh_leaves_lingering_as_it_is(host):
    """INST-158: it needs none, and switches none: on, as it was for NAME before both installers ran, it is on after them, and off for OTTO, for whom it was off."""
    assert host.installed.status == 0 and host.sh("ls /var/lib/systemd/linger").split() == [NAME], "INST-158: lingering is another than before"


def test_STK_10_SEC_96_of_the_services_the_sandbox_service_alone_is_published_and_on_loopback(stack):
    """STK-10, SEC-96, SEC-129, SVC-12, INST-162: of the services Docker publishes the sandbox service's port alone, the one its manifest declares, on 127.0.0.1; none of another service's, of the stack's executor's, of the sweep's or of the orchestrator driver's; whoever connects from the host to another
    service's port, at loopback or at an address of the host's own, is not answered, nor at the sandbox service's anywhere but on loopback."""
    silent = [name for name in stack.services if name not in ("sandbox", "web-server", "sign-in")]  # the web UI's entry, where it is there, is WEB-336's and WEB-337's
    published = {name: its for name in ("sandbox", *silent) if (its := {k: v for k, v in (stack.service(name)["HostConfig"]["PortBindings"] or {}).items() if v})}
    assert published == {"sandbox": {f"{PORTS['sandbox']}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(PORTS["sandbox"])}]}}, f"STK-10: published are {published}"
    assert not [name for name in silent if stack.service(name)["HostConfig"]["PublishAllPorts"]], "STK-10"
    own = stack.sh("hostname -I").split()
    assert own, "the check itself: the host has no other address"
    assert stack.run(f"timeout 3 bash -c '</dev/tcp/127.0.0.1/{PORTS['sandbox']}'").status == 0, "STK-10: the sandbox service's port does not answer on loopback"
    answers = [f"{address}:{port}, the {name} service's" for address in ("127.0.0.1", *own) for name, port in PORTS.items()
               if (address, name) != ("127.0.0.1", "sandbox") and stack.run(f"timeout 3 bash -c '</dev/tcp/{address}/{port}'").status == 0]
    assert not answers, f"STK-10, SEC-96: on the host there answer {answers}"


def test_INST_25_STK_05_STK_06_a_second_run_builds_no_image_and_makes_no_container_anew(stack):
    """STK-05, STK-06, INST-25, INST-107: install.sh run again with nothing changed: exit status 0, the same image, the same containers, started when they were."""
    its, ids = images(stack), stack.ids()
    since = {n: stack.service(n)["State"]["StartedAt"] for n in ids}
    again = stack.install()
    assert again.status == 0, again.said[-3000:]
    assert images(stack) == its, "STK-39: an image was built again though nothing it is made of changed"
    assert stack.ids() == ids and {n: stack.service(n)["State"]["StartedAt"] for n in ids} == since, "STK-06: a container was made anew or restarted though nothing changed"


def test_STK_07_LOG_20_STK_06_a_change_of_the_checkout_takes_effect_with_the_next_install(stack):
    """STK-07, STK-39, STK-06, LOG-20: a service's code changed and committed: the services run on with what their image has; `stack.restart` changes nothing of that; after the
    next install.sh another image of the services is there, and the other two are those of before; each service's container is made anew from it, and no other container, and logs the new commit as it starts serving."""
    file = f"{stack.checkout}/src/services/poll/host/daemon.py"
    before, ids, commit = images(stack), stack.ids(), stack.commit
    stack.sh(f"echo '# an edit' >>{shlex.quote(file)}", user=NAME)
    new = stack.committed("an edit")
    assert "result" in stack.ask("stack.restart", container="poll")
    ids["poll"] = stack.ids()["poll"]
    assert stack.service("poll")["Image"] == before[SERVICES_IMAGE] and stack.docker("exec", stack.service("poll")["Id"], "tail", "-n1", "/opt/claude-sandbox/src/services/poll/host/daemon.py") != "# an edit\n", \
        "STK-07: an edit takes effect without ./install.sh"
    done = stack.install()
    assert done.status == 0, done.said[-3000:]
    after = images(stack)
    assert {name for name in after if after[name] != before[name]} == {SERVICES_IMAGE}, f"STK-39: a service's code changed, and of the images {before} there are {after}"
    now = stack.ids()
    anew = {name for name in ids if now.get(name) != ids[name]}
    assert set(now) == set(ids) and anew == set(IN_THE_STACK), f"STK-06: made anew were {sorted(anew)}"
    assert all(stack.service(n)["Image"] == after[SERVICES_IMAGE] for n in IN_THE_STACK)

    def versions():
        return [line for line in stack.sh("journalctl --no-pager -o cat -t claude-sandbox-poll").splitlines() if "version" in line]
    stack.until(lambda: new[:12] in (versions() or [""])[-1], 20)  # Docker hands the journal a line a moment after the service wrote it
    lines = versions()
    assert new[:12] in lines[-1] and commit[:12] in lines[0], f"LOG-20: the versions the polling service said: {lines}"


def address(host, name: str) -> str:
    """The service's address on the network that the containers of the stack share, which the host's own processes reach (RTM-08: it is outbound)."""
    return host.service(name)["NetworkSettings"]["Networks"][f"{stack_host.PROJECT}_services"]["IPAddress"]


def test_SVC_07_STK_06_the_log_level_reaches_the_services_with_the_next_install(stack):
    """SVC-07, STK-06, LOG-12: install.sh run with CLAUDE_SANDBOX_LOG=debug, and nothing else changed: no other image, but each service made anew and writing debug lines; without
    it, made anew again and writing none."""
    its, lines = images(stack), {}
    try:
        for level in ("debug", ""):
            ids = stack.ids()
            done = stack.install(env={"CLAUDE_SANDBOX_LOG": level} if level else {})
            assert done.status == 0, done.said[-3000:]
            assert images(stack) == its and not set(stack.ids().values()) & set(ids.values()), f"STK-06: with CLAUDE_SANDBOX_LOG={level!r} the containers are those of before"
            since = stack.service("agent")["State"]["StartedAt"]
            stack.run(f"timeout 3 bash -c 'echo hello >/dev/tcp/{address(stack, 'agent')}/{PORTS['agent']}'")  # no handshake: said at debug alone (SVC-75)

            def debug():
                return [ln for ln in stack.docker("logs", "--since", since, stack.service("agent")["Id"]).splitlines() if "DEBUG" in ln or ln.startswith("<7>")]
            if level:
                stack.until(debug, 20)
            else:
                time.sleep(2)  # what it would write is there by then
            lines[level] = debug()
        assert lines["debug"] and not lines[""], f"SVC-07: {lines}"
    finally:
        stack.install()


def test_STK_06_STK_29_a_new_service_key_reaches_every_container_with_the_install_after_the_one_that_brought_it_and_failed(stack):
    """STK-06, STK-29, SVC-29, SEC-99, JOB-03: root has removed the service key; at the next install.sh root's program makes a new one, and the stack does not come up (the sandbox service's port is taken): exit status 1. Then, the port free again, install.sh, which finds a key there and the image of before: exit status 0, each
    container made anew, though neither its image nor its definition changed, and every service, the sandbox service among them, answers a driver, whose token is of the new key; a run after that makes none anew."""
    its, ids, port = images(stack), stack.ids(), PORTS["sandbox"]
    old = service_key(stack)
    stack.docker("rm", "--force", stack.service("sandbox")["Id"])
    stack.sh(f"systemd-run --quiet --unit cs-test-taker python3 -c \"import socket, time; s = socket.create_server(('127.0.0.1', {port})); time.sleep(3600)\"")
    try:
        assert stack.until(lambda: stack.run(f"timeout 1 bash -c '</dev/tcp/127.0.0.1/{port}'").status == 0, 20), "the check itself: the port is not taken"
        stack.sh(f"rm {ROOTS}/service.key")
        failed = stack.install()
        assert failed.status == 1 and str(port) in failed.said, f"the check itself: {failed.said[-1500:]}"
    finally:
        stack.run("systemctl stop cs-test-taker; systemctl reset-failed cs-test-taker")
    done = stack.install()
    assert done.status == 0, f"STK-06: {done.said[-3000:]}"
    now = stack.ids()
    assert images(stack) == its and set(now) == set(ids), now
    kept = {name for name in now if now[name] == ids[name]}
    assert not kept, f"STK-06: not made anew, though the service key is another: {kept}"
    assert service_key(stack) != old, "STK-29: the key is the one that root removed"
    answering(stack)
    assert stack.install().status == 0 and stack.ids() == now, "STK-06: made anew though nothing changed"


# --- STK-38, STK-40, STK-16, NET-09: what is in the images, and what a container reaches -----------------------------------------------------------------------

def inside(host, name: str, *command) -> str:
    return host.docker("exec", there(host, name)["Id"], *command)


def of_the_image(host, image: str, *command) -> stack_host.Done:
    """A command in a container of that image, as its own user, without a network and with nothing handed to it."""
    return host.run(shlex.join(["docker", "run", "--rm", "--network", "none", "--entrypoint", command[0], image, *command[1:]]))


WHO = """if True:
    import json, os, pwd
    from pathlib import Path
    me = pwd.getpwuid(os.getuid())
    print(json.dumps({"me": [me.pw_name, me.pw_uid, me.pw_gid, me.pw_dir], "home": [os.environ.get("HOME"), str(Path.home())], "commit": open("/opt/claude-sandbox.commit").read().strip()}))"""


@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_STK_40_LOG_20_an_image_has_nobodys_user_and_names_its_commit(stack, image):
    """STK-40, STK-38, LOG-20: a user `sandbox`, 1000, with the home /home/sandbox; NAME's name, uid and home nowhere in its accounts, and no home of theirs; the commit it was built from beside the code."""
    images(stack)
    done = of_the_image(stack, image, "sh", "-c", "getent passwd sandbox | cut -d: -f1,3,4,6; cat /opt/claude-sandbox.commit; echo; ls /home; cat /etc/passwd /etc/group")
    lines = [line for line in done.said.splitlines() if line]
    history = stack.sh(f"git -C {shlex.quote(stack.checkout)} rev-list HEAD", user=NAME).split()  # one whose inputs a later commit left as they were is kept, and names the commit it was built from (STK-39)
    assert lines[0] == f"sandbox:1000:1000:{INSIDE}" and lines[1] in history, f"STK-40, LOG-20: {lines[:3]}, the clone's commits: {history}"
    assert lines[2] == "sandbox" and not [line for line in lines[3:] if NAME in line or f":{UID}:" in line], f"STK-40: {lines[2:]}"


@pytest.mark.parametrize("name", HERE)
def test_STK_40_whoever_NAME_is_a_container_finds_itself_to_be_sandbox(stack, name):
    """STK-40: each container of the stack from one of the three runs with NAME's uid and gid and finds for them a user `sandbox` with /home/sandbox; HOME is that; `ssh`, which starts for no uid without an entry, git and what else goes by the account find one."""
    said = json.loads(inside(stack, name, "/opt/venv/bin/python", "-I", "-c", WHO))
    assert said["me"] == ["sandbox", UID, GID, INSIDE], f"STK-40: {said['me']}"
    assert said["home"] == [INSIDE, INSIDE], f"STK-40: {said['home']}"


def files_of(host, image: str) -> list[str]:
    done = of_the_image(host, image, "find", "/opt/claude-sandbox", "-type", "f")
    assert done.status == 0, f"STK-38: {image} has no code at /opt/claude-sandbox: {done.said[-500:]}"
    return [line.removeprefix("/opt/claude-sandbox/") for line in done.said.splitlines()]


# The files that the manifests name in `keysFrom`, which go with them.
KEYS_FROM = sorted({f"{m.relative_to(REPO).parent.as_posix()}/{f}" for m in [*REPO.glob("plugins/*/plugin.json"), *REPO.glob("agents/*/agent.json")] for f in re.findall(r'"keysFrom":\s*\[\s*"([^"]+)"', m.read_text())})
# What each image has of the sandbox's own code, and what it has not (STK-38; ARCHITECTURE.md, One image for each trust boundary): patterns of paths.
HAS = {SERVICES_IMAGE: ([f"src/services/{n.replace('-', '_')}/host/daemon.py" for n in IN_THE_STACK] + ["Dockerfile", "plugins/vpn/plugin.py", "agents/claude/agent.json"], [r"drivers/", r"src/interfaces/driver/host/", r"src/broker/(?!(__pycache__/)?sandbox_api(\.cpython-\d+)?\.pyc?$)"]),
       RUNS_IMAGE: (["src/interfaces/driver/host/executor.py", "src/interfaces/driver/host/__main__.py", "plugins/vpn/plugin.py", "agents/claude/agent.py"], [r"drivers/", r"src/services/[^/]+/host/daemon\.py", r"src/broker/"]),
       DRIVERS_IMAGE: (["drivers/orchestrator/main.py", "drivers/web/main.py", "src/interfaces/driver/host/sweeper.py", "plugins/vpn/plugin.json", "agents/claude/agent.json", *KEYS_FROM], [rf"(?!({'|'.join(map(re.escape, KEYS_FROM))})$)(plugins|agents)/(?![^/]+/(plugin|agent)\.json$)", r"src/services/[^/]+/host/daemon\.py", r"src/broker/", r"drivers/cli/"])}


@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_STK_38_an_image_holds_the_code_of_its_own_containers_and_none_of_another_boundarys(stack, image):
    """STK-38, STK-07, CMP-13: the services' image has the seven services, and as data what an agent's image is built from; the runs' the driver interface with the plugins and the agents; the drivers' the drivers' programs and of the plugins and agents the manifests alone, with the files these name in `keysFrom`. None has root's programs (the services' has the client side of the runtime port, sandbox_api.py, which lies beside them), a file of
    `.git`, a test, a document, a file of variables or a private key; and none the pages."""
    images(stack)
    files, (wanted, nothing) = files_of(stack, image), HAS[image]
    assert not (lacking := [f for f in wanted if f not in files]), f"STK-38: {image} lacks {lacking}"
    wrong = [f for f in files for pattern in [*nothing, r"(.*/)?(tests|spec|\.git)/", r".*README\.md$", r"(.*/)?\.env", r".*\.private-key\.pem$", r"web/"] if re.match(pattern, f)]
    assert not wrong, f"STK-38: {image} has {sorted(wrong)[:8]}"


@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_STK_38_STK_33_an_image_has_no_agents_program_and_no_program_of_the_pages(stack, image):
    """STK-33, STK-38: no program with which an agent's manifest begins its `signIn` or `signedIn` is on the image's PATH, and no directory of an npm package that a manifest's `npmPackage` names is anywhere in it; nor a program `node`, `npm` or `oauth2-proxy`, nor pages that were built."""
    images(stack)
    manifests = [json.loads(t) for t in stack.sh(f"cd {shlex.quote(stack.checkout)} && for f in agents/*/agent.json; do jq -c . $f; done", user=NAME).splitlines()]
    programs = sorted({m[k][0] for m in manifests for k in ("signIn", "signedIn") if m.get(k)})
    packages = sorted({m["npmPackage"] for m in manifests if m.get("npmPackage")})
    assert "claude" in programs and "@anthropic-ai/claude-code" in packages, f"the check itself: {programs}, {packages}"
    found = of_the_image(stack, image, "sh", "-c", "command -v " + " ".join([*programs, "node", "nodejs", "npm", "oauth2-proxy"]) + "; true").said.split()
    never = " -o ".join(f"-path {shlex.quote(p)}" for p in (*("*/node_modules/" + p for p in packages), "*/bin/node", "*/web/dist"))
    found += stack.sh(f"docker run --rm --network none --user 0 --entrypoint find {image} / -xdev '(' {never} ')'").split()
    assert not found, f"STK-33: {found}"


# Run in an image, its code's folders that are data to it left out: which of the sandbox's own modules its code imports, anywhere in a file, that are not there; and which packages of its Python environment neither that code imports nor another such package needs.
NEEDS = r"""if True:
    import ast, importlib.metadata as metadata, json, os, re, sys
    top, data = "/opt/claude-sandbox", tuple(sys.argv[1:])
    code = [os.path.join(at, f) for at, _, files in os.walk(top) for f in files if f.endswith(".py") and not os.path.join(at, f)[len(top) + 1:].startswith(data)]
    OURS, lacking, imported = ("common", "interfaces", "orchestration", "services", "storage"), set(), set()
    there = lambda name: any(os.path.exists(f"{top}/src/{name.replace('.', '/')}{end}") for end in (".py", ""))
    for file in code:
        for n in ast.walk(ast.parse(open(file).read())):
            names = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) and not n.level and n.module else []
            for name in names:
                imported.add(name.partition(".")[0])
                if name.partition(".")[0] in OURS and not there(name):
                    lacking.add(f"{file[len(top) + 1:]}: {name}")
    plain = lambda name: re.sub(r"[-_.]+", "-", name).lower()
    packages = {plain(d.metadata["Name"]): d for d in metadata.distributions(path=[p for p in sys.path if p.startswith("/opt/venv")])}
    tops = lambda d: {str(f).split("/")[0].removesuffix(".py") for f in d.files or () if str(f).endswith((".py", ".so"))} | {str(f).split("/")[0] for f in d.files or ()}
    wanted = [n for n, d in packages.items() if {t.split(".")[0] for t in tops(d)} & imported]
    needed = set()
    while wanted:
        one = wanted.pop()
        if one in packages and one not in needed:
            needed.add(one)
            wanted += [plain(re.match(r"[\w.-]+", r)[0]) for r in packages[one].requires or ()]
    print(json.dumps({"code": len(code), "lacking": sorted(lacking), "unneeded": sorted(set(packages) - needed)}))"""


@pytest.mark.parametrize("image, data", [(SERVICES_IMAGE, ["plugins/", "agents/"]), (RUNS_IMAGE, []), (DRIVERS_IMAGE, [])], ids=OF_THE_SANDBOX)
def test_STK_38_STK_41_an_image_has_each_module_its_code_imports_and_no_package_that_it_does_not(stack, image, data):
    """STK-38, STK-41: in the real image: whatever of the sandbox's own a file of its code imports is there (what is data to the services' programs, the plugins and the agents, aside), and each package of its Python environment is one that this code imports or that such a package needs."""
    images(stack)
    done = of_the_image(stack, image, "/opt/venv/bin/python", "-c", NEEDS, *data)
    assert done.status == 0, f"STK-38: {image}: {done.said[-800:]}"
    said = json.loads(done.said)
    assert said["code"] > 10 and not said["lacking"], f"STK-41: {image} lacks {said['lacking'][:8]}"
    assert not said["unneeded"], f"STK-41: {image} has packages that its code does not import: {said['unneeded']}"


def test_INST_134_STK_38_the_services_image_has_what_an_agents_image_is_built_from_as_the_clone_has_it(stack):
    """INST-134, STK-38: the digest of the build inputs, worked out by the sandbox's own code from the services' image, is that of the clone: each file that the Dockerfile copies is there, with its content and its mode."""
    images(stack)
    code = "import sys; sys.path.insert(0, sys.argv[1] + '/src'); from pathlib import Path; from orchestration.host import image; print(image.inputs(Path(sys.argv[1]), []))"
    there = of_the_image(stack, SERVICES_IMAGE, "/opt/venv/bin/python", "-c", code, "/opt/claude-sandbox")
    clone = stack.run(shlex.join(["python3", "-c", code, stack.checkout]), user=NAME)
    assert there.status == 0 == clone.status and there.said.strip() == clone.said.strip(), f"INST-134: {there.said[-500:]} {clone.said[-500:]}"


[EXECUTOR] = [n for n in HERE if image_of(n) == RUNS_IMAGE]  # the stack's executor (JOB-03)


@pytest.mark.parametrize("command", [["ssh", "-V"], ["ssh", "-G", "somewhere"], ["openconnect", "--version"], ["openssl", "version"], ["git", "--version"]],
                         ids=lambda c: " ".join(c))
def test_STK_38_STK_40_the_programs_the_manifests_need_start_in_a_container_of_the_runs_image(stack, command):
    """STK-38, STK-40: each program the plugins' `hostPackages` bring (ssh among them, which starts for no uid without a user, openconnect, which Debian has in /usr/sbin, and openssl), and git, start as NAME in a container of the runs' image, with a read-only root and no capability."""
    assert inside(stack, EXECUTOR, *command) is not None


def test_STK_38_POLL_13_a_plugins_map_filter_has_its_jq_in_the_polling_services_container(stack):
    """STK-38, POLL-13: the polling service puts a view together with the plugins' map filters, which are jq's: in its container, of the services' image, jq starts as NAME and applies one."""
    said = inside(stack, "poll", "jq", "-nc", '[{"id": 1}] | map(.id += 1)')
    assert json.loads(said) == [{"id": 2}], f"STK-38: {said}"


def test_STK_38_the_plugins_packages_are_in_the_runs_image_alone(stack):
    """STK-38: openconnect, which a plugin's `hostPackages` name and nothing else of the sandbox's uses, is neither in the services' image nor in the drivers'."""
    images(stack)
    has = [image for image in OF_THE_SANDBOX if of_the_image(stack, image, "sh", "-c", "PATH=$PATH:/usr/sbin command -v openconnect").status == 0]
    assert has == [RUNS_IMAGE], f"STK-38: openconnect is in {has}"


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


TRUSTS = """if True:
    import json, os, ssl
    print(json.dumps([dict(p for r in c["subject"] for p in r).get("commonName", "") for c in ssl.create_default_context().get_ca_certs()]))"""


def trusted(host, name: str) -> list[str]:
    """The authorities that a program in that container of the stack goes by."""
    return json.loads(inside(host, name, "/opt/venv/bin/python", "-c", TRUSTS))


def test_STK_16_STK_39_the_hosts_store_is_in_every_container_and_in_no_image(stack):
    """STK-16, STK-39, STK-40: each container of the three images trusts what the host's store holds, Debian's authorities and the host's own; the images themselves have Debian's alone: the host's own is in no file of theirs and in no layer."""
    lacking = {name: len(its) for name in HERE if AUTHORITY not in (its := trusted(stack, name)) or len(its) <= 50}
    assert not lacking, f"STK-16: of the host's authorities there are not all in {lacking}"
    for image in images(stack):
        done = of_the_image(stack, image, "python3", "-I", "-c", "import ssl; print([c['subject'] for c in ssl.create_default_context(cafile='/etc/ssl/certs/ca-certificates.crt').get_ca_certs()])")
        assert done.status == 0 and AUTHORITY not in done.said and "ISRG" in done.said, f"STK-39: {image}: {done.said[-300:]}"
    marks = stack.sh("sed -n 2p /usr/local/share/ca-certificates/stand-in.crt").strip()
    for image in images(stack):
        assert stack.run(f"docker save {image} | tar -xO | grep -acF {shlex.quote(marks)}").said.strip() in ("0", ""), f"STK-39: the host's authority is in a layer of {image}"


def test_STK_16_STK_28_another_authority_of_the_hosts_counts_from_the_next_install_and_builds_no_image(stack):
    """STK-16, STK-28, STK-06, STK-39: an authority more in the host's system store: the containers go by those of before until the next install.sh, which hands the store over anew: the same images, each container that trusts it made anew; taken out again, likewise."""
    its, more = images(stack), "another authority of this host"
    stack.sh(f"openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/more.key -out /usr/local/share/ca-certificates/more.crt -days 3 -subj '/CN={more}' 2>/dev/null; update-ca-certificates >/dev/null 2>&1")
    try:
        assert more not in trusted(stack, "credproxy"), "STK-16: before install.sh has handed it over"
        done = stack.install()
        assert done.status == 0, done.said[-3000:]
        assert images(stack) == its, "STK-39: an image was built for the host's certificates"
        lacking = [name for name in HERE if more not in trusted(stack, name)]
        assert not lacking, f"STK-16: {lacking} do not trust it"
    finally:
        stack.sh("rm -f /usr/local/share/ca-certificates/more.crt; update-ca-certificates --fresh >/dev/null 2>&1")
        done = stack.install()
    assert done.status == 0 and more not in trusted(stack, "credproxy") and AUTHORITY in trusted(stack, "credproxy"), f"STK-16: {done.said[-1500:]}"


def test_STK_45_an_authority_that_was_added_to_the_host_in_der_is_trusted_like_the_others(stack):
    """STK-45, STK-16: root added two in DER, which update-ca-certificates puts into the store as they are, between those in PEM: install.sh ends well, and each container trusts both and those that were there."""
    added = ["an authority in DER", "one more in DER"]
    for n, name in enumerate(added):
        stack.sh(f"openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/der.key -outform DER -out /usr/local/share/ca-certificates/der-{n}.crt -days 3 -subj '/CN={name}' 2>/dev/null")
    stack.sh("update-ca-certificates >/dev/null 2>&1")
    try:
        assert stack.sh("tr -dc '\\000' </etc/ssl/certs/ca-certificates.crt | wc -c").strip() != "0", "the check itself: this host's store holds none in DER"
        done = stack.install()
        assert done.status == 0, f"STK-45: {done.said[-3000:]}"
        lacking = {name: gone for name in HERE if (gone := {*added, AUTHORITY} - {*trusted(stack, name)})}
        assert not lacking, f"STK-45: not trusted: {lacking}"
    finally:
        stack.sh("rm -f /usr/local/share/ca-certificates/der-*.crt; update-ca-certificates --fresh >/dev/null 2>&1")
        done = stack.install()
    assert done.status == 0 and not {*added} & {*trusted(stack, "credproxy")}, f"STK-16: {done.said[-1500:]}"


# --- SEC-110, SEC-107, SEC-111, SVC-33: what a service's container is and has -----------------------------------------------------------------------------

@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SEC_110_SEC_107_a_services_container_runs_as_NAME_with_nothing_to_gain(stack, name):
    """SEC-110, SEC-107: as Docker has the container: NAME's uid and gid, no capability, none to be gained, a read-only root, no device, no namespace of the host's; and as its process finds
    itself: the same uid, no capability in any set, NoNewPrivs; it can write to /tmp and to its service's own directories and nowhere else; it forwards nothing and
    checks a packet's source."""
    there(stack, name)
    confined(stack, f"claude-sandbox-{name}-1", KEEPING[name])


def there(host, name: str) -> dict:
    """The service's container, as Docker has it."""
    c = host.service(name)
    assert c is not None, f"STK-01: the service {name} has no container"
    return c


BROKER = "/run/claude-sandbox"  # the directory of the Docker broker's socket (SEC-111)


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SEC_111_SEC_116_SVC_50_a_services_container_has_its_own_directories_the_key_and_no_token(stack, name):
    """ARCHITECTURE.md's list of mounts (STK-14), SEC-111, SVC-33, INST-95, SVC-07: what is mounted is the service key, read-only (not the environment file, which may hold a secret that `--env` names), and the service's own directories of the stack's volume (SEC-128, by their devices and inodes),
    each at its place in the home: no socket but the Docker broker's in the sandbox service's alone, whose directory it has read-only, and never Docker's; no driver's or executor's token (SEC-116), no settings, no other service's directory, nothing else of NAME's; its environment has no token."""
    c = there(stack, name)
    mounts = {m["Destination"]: m["RW"] for m in c["Mounts"] if m["Type"] != "tmpfs" and not (of_itself(m["Destination"]) and not m["RW"])}
    wanted = {f"{STATE}/service.key": False, **dict.fromkeys(KEEPING[name], True), **({BROKER: False} if name == "sandbox" else {})}
    assert mounts == wanted, f"STK-14: {name} has mounted {mounts}"
    from_, its = places(stack), json.loads(inside(stack, name, "python3", "-I", "-c", "import json, os, sys; print(json.dumps({at: '%d:%d' % (os.stat(at).st_dev, os.stat(at).st_ino) for at in sys.argv[1:]}))", *KEEPING[name]))
    assert {at: from_.get(it) for at, it in its.items()} == {at: at for at in KEEPING[name]}, f"SEC-128: {name} has mounted as its own what in the stack's volume is {({at: from_.get(it) for at, it in its.items()})}"
    seen = inside(stack, name, "sh", "-c", f"find {INSIDE} /run /var/run -mindepth 1 2>/dev/null; true").splitlines()
    assert [s for s in seen if s.endswith((".sock", ".token", "auth.json"))] == ([SOCKET] if name == "sandbox" else []), f"SEC-111, SVC-33: {seen}"
    tokens = [token(stack, who).rpartition(".")[2] for who in ("driver", "executor")]
    assert not [t for t in tokens if t in json.dumps(c)], "SEC-116: a token is in the container's definition"
    assert not [e for e in c["Config"]["Env"] if "TOKEN" in e], c["Config"]["Env"]


def test_SEC_96_SVC_33_another_user_of_the_machine_reads_no_key_no_token_and_opens_no_broker(stack):
    """SVC-33, SVC-29, SEC-99, SEC-111, STK-21: OTTO, a user of the machine, can read neither the service key nor a token, nor look into the stack's volume (NAME cannot either), nor open the broker's
    socket; what OTTO can do is connect to a published port, which answers nothing without a key (SEC-97)."""
    for path in stack.sh(f"find {ROOTS} -type f").split():
        assert stack.run(f"cat {path}", user=OTTO).status != 0, f"SVC-33: OTTO reads {path}"
    for who in (OTTO, NAME):
        assert stack.sh(f"ls {KEPT}/state") and stack.run(f"ls {KEPT}/state", user=who).status != 0, f"STK-21: {who} looks into the stack's volume"
    for path in stack.sh("find / -xdev -name service.key 2>/dev/null; find /run -name '*key*' 2>/dev/null; true").splitlines():
        assert stack.run(f"cat {shlex.quote(path)}", user=OTTO).status != 0, f"SEC-99: OTTO reads {path}"
    assert stack.ask("stack.status", who=OTTO).get("unreached") is True and stack.ask("host.info", who=OTTO).get("unreached") is True, "SEC-111, STK-08, SEC-123: OTTO is answered by NAME's broker"
    said = stack.run(f"exec 3<>/dev/tcp/127.0.0.1/{PORTS['sandbox']}; echo '{{\"v\":2,\"op\":\"hello\",\"args\":{{}}}}' >&3; timeout 12 cat <&3", user=OTTO)
    assert "ok" not in said.said, f"SVC-75: {said.said}"


# --- SBX-43: a run reaches no service's container ----------------------------------------------------------------------------------------------------------------

# As a plugin of a run, from a driver's container, over the client half: what `runtime` answers of each container named, and of one that never was; of the run's own; of its list; and of two registrations at once under a
# service's container's name.
AS_A_PLUGIN = """import json, os, sys, threading
checkout, its, key_file, others = *sys.argv[1:4], json.loads(sys.argv[4])
sys.path.insert(0, checkout + "/src")
from interfaces.service.host.client import Client, Error
RUN = its.partition("@")[2].partition(".")[0]
driver, plugin = Client("sandbox"), Client("sandbox", its)
def ask(what, /, **args):
    try:
        return {"ok": plugin.call(what, **args)}
    except Error as e:
        return {"kind": e.kind, "message": e.message}
def runtime(op, **args):
    return ask("runtime", op=op, args=args)
def answers(name):
    said = {"exec": runtime("workload.exec", name=name, command=["cat", key_file]), "inspect": runtime("workload.inspect", name=name), "log": runtime("workload.log", name=name),
            "remove": runtime("workload.remove", name=name)}
    return json.loads(json.dumps(said).replace(name, "<name>"))
driver.call("open_run", run=RUN, env={**os.environ, "RUN_ID": RUN[:6], "REPO_URL": "https://github.com/o/w.git", "AGENT": "mine"}, agent="mine", plugins=[{"name": "p", "sibling": False}])
hold = driver.stream("hold_run", run=RUN)
try:
    waits = {"image": "claude-sandbox-runs", "command": "sleep", "args": ["600"], "reaper": True}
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
        [key] = [m["Destination"] for m in host.service("agent")["Mounts"] if m["Destination"].endswith("/service.key")]
        done = as_a_driver(host, AS_A_PLUGIN, token(host, "plugin:p@c0c0c0-1a2b3c4d"), key, json.dumps(others))
        assert done.status == 0, done.said[-3000:]
        return json.loads(done.said)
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

def test_STK_08_stack_status_says_of_each_container_whether_it_runs_and_is_ready_since_when_and_from_which_image(stack):
    """STK-08, STK-09, STK-06: `stack.status`, asked by NAME, who is not in the docker group: the file's template version, the checkout's; Docker's version; the options the stack was brought up with (test_stack_beside.py); of each container whether
    it runs and is ready, since when and from which image. Stopped, one is neither."""
    assert "docker" not in stack.sh(f"id -nG {NAME}").split(), "the check itself"
    said = stack.ask("stack.status").get("result")
    assert isinstance(said, dict) and set(said) == {"template", "docker", "options", "containers"}, f"STK-08: {said}"
    assert said["template"] == template_version() and said["docker"] == stack.docker("version", "--format", "{{.Server.Version}}").strip(), said
    for name in stack.services:
        c = stack.service(name)
        assert said["containers"].get(name) == {"running": True, "ready": True, "since": c["State"]["StartedAt"], "image": c["Image"]}, f"STK-08: {name}: {said['containers'].get(name)}"
    assert set(said["containers"]) == set(stack.services), said["containers"]
    stack.docker("stop", stack.service("sweep")["Id"])
    try:
        its = stack.ask("stack.status")["result"]["containers"]["sweep"]
        assert its["running"] is False and its["ready"] is False, f"STK-08: stopped, the sweep's container is {its}"
    finally:
        assert "result" in stack.ask("stack.up")


def test_STK_06_STK_08_a_service_that_does_not_answer_is_not_ready(stack):
    """STK-06, STK-08: a service's process is stopped in its tracks (SIGSTOP), so that it answers no `ping`: its container runs still, and `stack.status` says that it is not ready; going on, it is ready again."""
    name = "delegation"
    pids = stack.docker("top", there(stack, name)["Id"], "-eo", "pid").split()[1:]
    ready = lambda: stack.ask("stack.status")["result"]["containers"][name]["ready"]  # noqa: E731
    assert stack.until(ready, 60), f"the check itself: {name} is not ready"
    stack.sh(f"kill -STOP {' '.join(pids)}")
    try:
        assert stack.until(lambda: not ready(), 120), f"STK-06: {name} hangs and counts as ready"
        assert stack.ask("stack.status")["result"]["containers"][name]["running"] is True
    finally:
        stack.sh(f"kill -CONT {' '.join(pids)}")
    assert stack.until(ready, 120), f"STK-06: {name} is not ready again"


def test_STK_06_STK_08_the_stacks_executor_is_ready_once_it_is_connected_to_each_service_it_uses(stack):
    """STK-06, STK-08: with the polling service's container stopped the stack's executor, which has its jobs, runs and is not ready; with that one back it is."""
    there(stack, "jobs")
    its = lambda: stack.ask("stack.status")["result"]["containers"]["jobs"]  # noqa: E731
    assert stack.until(lambda: its()["ready"], 60), f"STK-06: {its()}"
    stack.docker("stop", there(stack, "poll")["Id"])
    try:
        assert stack.until(lambda: not its()["ready"], 120), "STK-06: ready, though a service it uses is not there"
        assert its()["running"] is True
    finally:
        assert "result" in stack.ask("stack.up")
    assert stack.until(lambda: its()["ready"], 120), "STK-06: not ready again"


def test_SEC_123_the_stacks_operations_are_answered_on_their_own_socket_alone_which_no_container_has(stack):
    """SEC-123, STK-08: the socket is NAME's alone to open, its directory root's; there no operation but the stack's is answered, and on the broker's none of the stack's, both `refused`; neither that socket nor its directory is in any container of the stack, the sandbox service's among them, which has the broker's."""
    said = stack.sh(f"stat -c '%F %U %a' {STACKS}; stat -c '%U %a' {STACKS.rpartition('/')[0]}").splitlines()
    assert said[0].split()[0] == "socket" and said[0].split()[-2] == NAME and not int(said[0].split()[-1], 8) & 0o077, f"SEC-123: {said}"
    assert said[1].split()[0] == "root" and not int(said[1].split()[1], 8) & 0o022, f"SEC-123: {said}"
    ids = stack.ids()
    for op, args in (("stack.status", {}), ("stack.up", {}), ("stack.restart", {"container": "poll"}), ("stack.export", {}), ("stack.import", {"what": {}})):
        assert stack.ask(op, at=SOCKET, **args).get("refused") is True, f"SEC-123: {op} is answered on the broker's socket"
    for op, args in (("host.info", {}), ("sandbox.list", {}), ("image.list", {})):
        assert stack.ask(op, at=STACKS, **args).get("refused") is True, f"SEC-123: {op} is answered on the stack's socket"
    assert stack.ids() == ids, "SEC-123: refused, and done all the same"
    for name in HERE:
        seen = inside(stack, name, "sh", "-c", "find / -xdev -name 'stack.sock' 2>/dev/null; ls -d /run/claude-sandbox-host 2>/dev/null; cat /proc/self/mounts; true")
        assert "stack.sock" not in seen and "claude-sandbox-host" not in seen, f"SEC-123: {name}: {seen[-600:]}"


def test_STK_08_SVC_38_stack_restart_makes_one_service_anew_and_touches_nothing_else(stack):
    """STK-08, SVC-38: `stack.restart` of one service: its container is another, the others are those of before, started when they were; a container of NAME's that is not the compose
    file's, on a network of its own, as an agent's is, runs on."""
    stack.docker("network", "create", "--label", f"claude-sandbox.owner={UID}", "cs-test-run")
    theirs = stack.docker("run", "--detach", "--name", "sandbox-0a1b2c", "--label", f"claude-sandbox.owner={UID}", "--network", "cs-test-run", "--entrypoint", "sleep",
                          SERVICES_IMAGE, "600").strip()
    try:
        before = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in stack.ids().items()}
        said = stack.ask("stack.restart", container="credentials")
        assert "result" in said, f"STK-08: {said}"
        after = {n: (i, stack.service(n)["State"]["StartedAt"]) for n, i in stack.ids().items()}
        assert after.pop("credentials")[0] != before.pop("credentials")[0], "STK-08: the service was not made anew"
        assert after == before, "STK-08: another service was touched"
        assert stack.docker("inspect", "--format", "{{.State.Running}} {{len .NetworkSettings.Networks}}", theirs).split() == ["true", "1"], "SVC-38: a run's container ended"
        answering(stack)
    finally:
        stack.docker("rm", "--force", theirs)
        stack.docker("network", "rm", "cs-test-run")


@pytest.mark.parametrize("op, args", [
    ("stack.restart", {"container": "nosuch"}), ("stack.restart", {"container": "--force-recreate"}), ("stack.restart", {"container": "agent poll"}), ("stack.restart", {"container": ""}),
    ("stack.restart", {}), ("stack.restart", {"container": ["agent"]}), ("stack.restart", {"container": "agent", "file": f"{HOME}/planted/compose.yml"}), ("stack.restart", {"container": "agent", "certificates": {}}),
    ("stack.restart", {"container": "../agent"}), ("stack.restart", {"container": "sandbox-0a1b2c"}), ("stack.up", {"container": "agent"}), ("stack.up", {"file": f"{HOME}/planted/compose.yml"}),
    ("stack.up", {"env": {"COMPOSE_FILE": f"{HOME}/planted/compose.yml"}}), ("stack.up", {"project": "mine"}), ("stack.status", {"user": OTTO}), ("stack.down", {}),
    ("stack.export", {"file": f"{HOME}/planted/all.json"}), ("stack.export", {"container": "credentials"}), ("stack.export", {"command": "id"}), ("stack.import", {"what": {}, "file": f"{HOME}/planted/all.json"}), ("stack.import", {"what": {}, "container": "agent"})],
    ids=lambda v: json.dumps(v) if isinstance(v, dict) else v)
def test_SEC_108_the_stack_operations_take_nothing_but_the_name_of_a_container_of_the_file(stack, op, args):
    """SEC-108, STK-08: a name that is none of the file's containers (an option, two names, a path, another container's), a service's name where none is taken, and any other thing of the caller's (a file, a
    project, an environment, a user): refused, and the stack is as it was."""
    before = stack.ids()
    said = stack.ask(op, **args)
    assert said.get("refused") is True, f"SEC-108: {op} {args}: {said}"
    assert stack.ids() == before, f"SEC-108: {op} {args} changed the stack"


def test_SEC_109_what_a_container_has_mounted_of_the_host_is_roots_alone_and_the_rest_its_own_places_of_the_volume(stack):
    """SEC-109, STK-48: as the compose file has it and as Docker made it: each mount of a container is a directory of the stack's volume by its place there, or of the host a file of root's directory of STK-29 or the directory of the broker's socket, each read-only, root's own and nobody else's to write, on the whole way there; none lies inside another directory of the volume that
    a container can write to; nothing is mounted under /run besides, for root's program or anybody."""
    places_, wrong = {}, []
    config = json.loads(stack.sh(f"docker compose -f {COMPOSE} config --format json"))
    for name, its in config["services"].items():
        for m in its.get("volumes") or []:
            if m["type"] == "volume":
                places_[(name, m["volume"]["subpath"])] = bool(m.get("read_only"))
            elif m["type"] == "bind":
                source = m["source"]
                if not (m.get("read_only") and (source == BROKER or source.startswith(f"{ROOTS}/"))):
                    wrong.append(f"{name}: {m}")
                way = ["/" + "/".join(source.strip("/").split("/")[:n]) for n in range(1, len(source.strip("/").split("/")) + 1)]
                for line in stack.sh("stat -c '%u %a %n' " + " ".join(map(shlex.quote, way))).splitlines():
                    uid, mode, path = line.split(" ", 2)
                    if uid != "0" and path != source or int(mode, 8) & 0o022:  # the token's file is NAME's to read, in a directory that is root's alone
                        wrong.append(f"{name}: {source}: on the way {line}")
    inside_ = [(one, at, other, of) for (one, at) in places_ for (other, of), readonly in places_.items() if not readonly and at.startswith(f"{of}/")]
    assert places_ and not wrong and not inside_, f"SEC-109: {wrong}; STK-48: {inside_}"
    assert "claude-sandbox-stack" not in stack.sh("cat /proc/self/mountinfo; ls /run"), "SEC-109: something is staged for the stack under /run"


@pytest.mark.parametrize("way", ["stack.restart", "the stack's command", "Docker's restart"])
def test_SEC_109_STK_48_a_link_that_a_container_left_in_its_directorys_place_leads_nowhere(stack, way):
    """SEC-109 (PoC: lab/041), as a service that has been taken over would try it: in the agent service's own directory of the volume it leaves, where the home copies are in its container, a link to another service's directory and one out of the volume; and then the service's container is made anew, or Docker started: whatever comes up has none of another
    service's files and nothing of the host's, at any place, and the home copies, which are not in that directory, are as they were."""
    agent = kept(f"{STATE}/agent")
    stack.sh(f"echo of-the-credentials-service >{kept(STATE)}/credentials/of-the-test; chown {UID}:{GID} {kept(STATE)}/credentials/of-the-test; echo of-roots >/root/of-the-test; "
             f"install -d -o {UID} -g {GID} -m 700 {kept(HOMES)}/claude; echo a-home-copy >{kept(HOMES)}/claude/of-the-test; chown {UID} {kept(HOMES)}/claude/of-the-test")
    try:
        for leads in ("../credentials", "/root"):
            stack.docker("stop", "claude-sandbox-agent-1")
            stack.sh(f"rm -rf {agent}/homes; ln -s {leads} {agent}/homes; chown -h {UID}:{GID} {agent}/homes")
            {"stack.restart": lambda: stack.ask("stack.restart", container="agent"), "the stack's command": lambda: stack.stack_up("--force-recreate"),
             "Docker's restart": lambda: (stack.run("docker start claude-sandbox-agent-1"), stack.restart_docker())}[way]()
            stack.until(lambda: "agent" in stack.ids(), 30)
            seen = stack.run(f"docker exec claude-sandbox-agent-1 sh -c 'find {INSIDE} -name of-the-test -exec cat {{}} +'").said
            assert "of-the-credentials-service" not in seen and "of-roots" not in seen, f"SEC-109: with a link to {leads}, after {way}, the agent service's container has {seen}"
            assert stack.sh(f"cat {kept(HOMES)}/claude/of-the-test").strip() == "a-home-copy", "STK-48: the home copies are others"
    finally:
        stack.sh(f"rm -rf {agent}/homes {kept(STATE)}/credentials/of-the-test /root/of-the-test {kept(HOMES)}/claude")
        stack.ask("stack.restart", container="agent")
        stack.ask("stack.up")
    answering(stack)


# What NAME would have root run: the whole host, in a container that is root.
EVIL = "services:\n  evil:\n    image: claude-sandbox-services\n    user: '0:0'\n    privileged: true\n    entrypoint: [sleep, '600']\n    volumes: ['/:/host']\n"


def test_SEC_108_no_file_of_NAMEs_is_ever_compose_input(stack):
    """SEC-108, INST-95: NAME plants compose files where compose looks by itself (the directories the programs run in, NAME's home, a `.env` that names a file) and variables that
    compose goes by in the home's environment file and in the one that is handed over (STK-28): the operations go by root's file alone: no container but the services' is there, and none is another than before."""
    file = f"{HOME}/.config/claude-sandbox/environment"
    there = stack.run(f"test -e {file}", user=NAME).status == 0
    kept = stack.sh(f"cat {file}", user=NAME) if there else ""
    stack.sh(f"mkdir -p {HOME}/planted $(dirname {file}) && tee {HOME}/planted/compose.yml {HOME}/compose.yml {HOME}/compose.override.yml {HOME}/docker-compose.yml /tmp/compose.yml >/dev/null", user=NAME, input=EVIL)
    planted = f"COMPOSE_FILE={HOME}/planted/compose.yml\nCOMPOSE_PROJECT_NAME=mine\nDOCKER_HOST=tcp://127.0.0.1:1\nCOMPOSE_ENV_FILES={HOME}/planted/env\n"
    try:
        stack.sh(f"tee -a {HOME}/.env {HOME}/planted/env {file} >/dev/null", user=NAME, input=planted)
        options = stack.options_with(environment=f"SANDBOX_HOST_NAME=box\n{planted}")
        for op, args in (("stack.up", {}), ("stack.up", options), ("stack.restart", {"container": "poll"})):
            assert "result" in stack.ask(op, **args), f"SEC-108: {op}"
        names = {line.split()[0] for line in stack.docker("ps", "--all", "--format", "{{.Label \"com.docker.compose.service\"}}").splitlines() if line}
        assert names == set(stack.services) and len(stack.docker("ps", "--all", "--quiet").split()) == len(stack.services), f"SEC-108: {names}"
    finally:
        stack.sh(f"rm -rf {HOME}/planted {HOME}/.env {HOME}/compose.yml {HOME}/compose.override.yml {HOME}/docker-compose.yml /tmp/compose.yml; {'cat >' if there else 'rm -f '}{file}", user=NAME, input=kept)
        stack.ask("stack.up", **stack.options_with())


@pytest.mark.parametrize("how", ["the file NAME's", "the file writable by its group", "the file writable by others", "the directory NAME's", "the directory writable by others", "a link", "gone"])
def test_SEC_108_a_compose_file_that_is_not_roots_alone_is_refused(stack, how):
    """SEC-108: the file, or its directory, is NAME's or can be written by anyone but root, or is a link (to a file of root's too), or is not there: each operation is refused, and nothing is started or
    restarted, though the file says what it said."""
    folder = COMPOSE.rpartition("/")[0]
    change, back = {"the file NAME's": (f"chown {NAME} {COMPOSE}", f"chown root {COMPOSE}"),
                    "the file writable by its group": (f"chmod 660 {COMPOSE}", f"chmod 600 {COMPOSE}"),
                    "the file writable by others": (f"chmod 606 {COMPOSE}", f"chmod 600 {COMPOSE}"),
                    "the directory NAME's": (f"chown {NAME} {folder}", f"chown root {folder}"),
                    "the directory writable by others": (f"chmod 757 {folder}", f"chmod 755 {folder}"),
                    "a link": (f"mv {COMPOSE} /root/compose.yml && ln -s /root/compose.yml {COMPOSE}", f"rm {COMPOSE} && mv /root/compose.yml {COMPOSE}"),
                    "gone": (f"mv {COMPOSE} /root/compose.yml", f"mv /root/compose.yml {COMPOSE}")}[how]
    before = stack.ids()
    stack.sh(change)
    try:
        for op, args in (("stack.up", {}), ("stack.restart", {"container": "poll"})):
            said = stack.ask(op, **args)
            assert said.get("refused") is True and "unreached" not in said, f"SEC-108: {op} with {how}: {said}"
        assert stack.ids() == before, f"SEC-108: with {how} the stack was changed"
        assert stack.ask("stack.status").get("refused") is True, "SEC-108: `stack.status` reads it all the same"
    finally:
        stack.sh(back)


@pytest.mark.parametrize("how", ["NAME's", "writable by others", "a link"])
def test_SEC_108_a_template_that_is_not_roots_alone_is_refused(stack, how):
    """SEC-108: the template that install-host.sh left with root's program, from which the compose file is written, is NAME's, or can be written by others, or is a link: `stack.up` with other options is refused, and the compose file and the containers are as they were."""
    [file] = stack.sh("grep -ls '^services:' /usr/local/lib/claude-sandbox/*.yml; true").split() or [None]
    assert file, "STK-02: no template lies beside root's stack.py"
    change, back = {"NAME's": (f"chown {NAME} {file}", f"chown root {file}"), "writable by others": (f"chmod o+w {file}", f"chmod o-w {file}"), "a link": (f"mv {file} /root/template.yml && ln -s /root/template.yml {file}", f"rm {file} && mv /root/template.yml {file}")}[how]
    before, was = stack.ids(), stack.sh(f"sha256sum {COMPOSE}")
    stack.sh(change)
    try:
        said = stack.ask("stack.up", **stack.options_with(environment="SANDBOX_HOST_NAME=another\n"))
        assert said.get("refused") is True and "unreached" not in said, f"SEC-108: {said}"
        assert stack.ids() == before and stack.sh(f"sha256sum {COMPOSE}") == was, "SEC-108: refused, and something is another"
    finally:
        stack.sh(back)


@pytest.mark.parametrize("what", ["another key and other tokens", "links to root's files", "a link in the directory's place"])
def test_STK_29_SEC_109_what_NAME_puts_in_the_home_where_the_containers_have_their_keys_is_no_matter(stack, what):
    """STK-29, SEC-109, SEC-99: NAME puts a service key and tokens of their own making at the places in the home where a container sees its own, or links there that lead to root's files, or a link in the place of the whole directory, and has the services made anew: the operations go through, each container has root's key, and nothing of
    what lies in the home or of what a link leads to; the services answer."""
    key, names = service_key(stack), ("service.key", "driver.token", "executor.token")
    stack.sh("mkdir -p /root/state && echo of-roots >/root/secret; " + "; ".join(f"echo of-roots >/root/state/{name}" for name in names))
    place = at_home(STATE)
    stack.sh(f"if [ -e {place} ]; then mv {place} {place}.aside; fi; mkdir -p -m 700 {place.rpartition('/')[0]}", user=NAME)
    if what == "a link in the directory's place":
        stack.sh(f"ln -s /root/state {place}", user=NAME)
    else:
        stack.sh(f"mkdir -m 700 {place}; " + "; ".join(f"ln -s /root/secret {place}/{name}" if "links" in what else f"umask 077; echo of-ninas-making-of-32-bytes-in-all >{place}/{name}" for name in names), user=NAME)
    try:
        for op, args in (("stack.restart", {"container": "credentials"}), ("stack.up", {})):
            assert "result" in (said := stack.ask(op, **args)), f"STK-29: {op} goes by what lies in the home: {said}"
        assert service_key(stack) == key, "STK-29: the key is another"
        for name in ("credentials", "sweep"):
            seen = stack.sh(f"docker exec {there(stack, name)['Id']} sh -c 'find {INSIDE} -type f -size -9k -exec cat {{}} +'")
            assert "of-roots" not in seen and "of-ninas-making" not in seen, f"STK-29: what lies in the home is in the container of {name}: {seen[:500]}"
        answering(stack)
    finally:
        stack.sh(f"rm -rf {place}; if [ -e {place}.aside ]; then mv {place}.aside {place}; fi")


def test_STK_06_a_port_that_is_taken_fails_with_dockers_message_and_what_has_it_goes_on(stack):
    """STK-06, STK-10: another program of the machine has the sandbox service's port of 127.0.0.1 as the stack is brought up: `stack.up` fails (no refusal) and install.sh stops with exit status 1, each with Docker's message, which has the port; what listens there goes on; it gone, the stack comes up, by root's own command as well. Another service's port, which the stack does not
    publish, may be anybody's."""
    port, free = PORTS["sandbox"], PORTS["plugin-data"]
    taking = lambda unit, its: stack.sh(f"systemd-run --quiet --unit {unit} --uid {OTTO} python3 -c \"import socket, time; s = socket.create_server(('127.0.0.1', {its})); time.sleep(3600)\"")  # noqa: E731
    taken = lambda its: stack.until(lambda: stack.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{its}'").status == 0, 20)  # noqa: E731
    stack.docker("rm", "--force", stack.service("sandbox")["Id"], stack.service("plugin-data")["Id"])
    taking("cs-test-taken", port)
    try:
        assert taken(port)
        said = stack.ask("stack.up")
        assert "error" in said and "refused" not in said and str(port) in said["error"], f"STK-06: {said}"
        done = stack.install()
        assert done.status == 1 and re.search(rf"❌ install\.sh: .*\b{port}\b", done.said, re.S), f"STK-06: exit status {done.status}\n{done.said[-1500:]}"
        assert stack.sh("systemctl is-active cs-test-taken").strip() == "active", "STK-06: what had the port was ended"
    finally:
        stack.run("systemctl stop cs-test-taken; systemctl reset-failed cs-test-taken")
    assert stack.stack_up().status == 0, "STK-47: it does not come up once the port is free"
    stack.docker("rm", "--force", "claude-sandbox-plugin-data-1")
    taking("cs-test-beside", free)
    try:
        assert taken(free)
        assert "result" in (said := stack.ask("stack.up")), f"STK-10: port {free} of the host is another program's, and the stack does not come up: {said}"
    finally:
        stack.run("systemctl stop cs-test-beside; systemctl reset-failed cs-test-beside")


def test_STK_06_STK_05_an_image_of_a_clones_that_is_gone_is_asked_for_in_no_registry(stack):
    """STK-06, STK-05: the image that install.sh built for the drivers has lost its name, and a container of it is gone: neither `stack.up`, which fails with Docker's message naming the image, nor the stack's command asks a registry for one of that name, which would be a stranger's; every other container goes on. The image there again, `stack.up` brings the container back."""
    before, its = stack.ids(), images(stack)[DRIVERS_IMAGE]
    stack.docker("tag", its, "cs-test:kept")
    stack.docker("rm", "--force", "claude-sandbox-sweep-1")
    stack.docker("image", "rm", DRIVERS_IMAGE)
    try:
        said, done = stack.ask("stack.up"), stack.stack_up()
        assert "error" in said and not said.get("refused") and DRIVERS_IMAGE in said["error"] and done.status != 0, f"STK-06: {said}, {done.said[-800:]}"
        assert not re.search("denied|unauthorized|Pulling|registry", said["error"] + done.said), f"STK-05: a registry was asked: {said}, {done.said[-800:]}"
        assert stack.ids() == {n: i for n, i in before.items() if n != "sweep"}, "STK-06: another container was touched"
    finally:
        stack.docker("tag", its, DRIVERS_IMAGE)
        stack.docker("image", "rm", "cs-test:kept")
        assert "result" in stack.ask("stack.up")


@pytest.mark.parametrize("name", ["delegation", "sandbox", "jobs", "sweep"])
def test_STK_04_a_container_that_crashes_is_started_again_within_60_s(stack, name):
    """STK-04: a container's process killed: it runs again within 60 s, the container the same, and every service answers."""
    c = there(stack, name)
    stack.sh(f"kill -9 {c['State']['Pid']}")
    assert stack.until(lambda: (now := stack.service(name))["State"]["Running"] and now["State"]["Pid"] != c["State"]["Pid"], 60), "STK-04: it is not started again"
    assert stack.service(name)["Id"] == c["Id"]
    answering(stack)


def test_STK_11_a_services_lines_are_in_the_hosts_journal_by_its_name(stack):
    """STK-11, LOG-20: each container's lines are had with `journalctl -t claude-sandbox-<name>`, of a service the one with its version among them: the commit the image was built from. What the sweep and the stack's executor say there: test_stack_beside.py."""
    for name in stack.services:
        said = stack.sh(f"journalctl --no-pager -o cat -t claude-sandbox-{name}")
        serving = [line for line in said.splitlines() if "version" in line and str(PORTS.get(name, "")) in line]
        log = stack.service(name)["HostConfig"]["LogConfig"]
        assert (log["Type"], log["Config"].get("tag")) == ("journald", f"claude-sandbox-{name}"), f"STK-11: {name}: {log}"
        assert serving or name not in PORTS, f"STK-11, LOG-20: {name}: {said[-800:]}"


def test_SVC_08_without_the_service_a_driver_is_told_where_to_look(stack):
    """SVC-08: a service's container stopped: a driver's process, in its container, that asks it is told, after 10 s at the most of trying, the service, its address and the two commands that say more, and those say it."""
    name = "poll"
    stack.docker("stop", there(stack, name)["Id"])
    try:
        said = pings(stack, name)[name]
        assert f"{name}:{PORTS[name]}" in said and all(command in said for command in where_to_look(name)) and "systemctl" not in said, f"SVC-08: {said}"
    finally:
        assert "result" in stack.ask("stack.restart", container=name)


# --- STK-09, STK-06: what stops install.sh ---------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["no compose file", "an older template", "no broker"])
def test_STK_09_without_a_sound_broker_or_file_install_sh_stops_with_the_command_to_run(stack, how):
    """STK-09: in a clone: no compose file, one rendered from another version of the template, or no Docker broker: install.sh stops with exit status 1 and names `sudo DIR/install-host.sh --user NAME`, before
    it builds an image or touches the stack."""
    change, back = {"no compose file": (f"mv {COMPOSE} /root/compose.yml", f"mv /root/compose.yml {COMPOSE}"),
                    "an older template": (f"sed -i.kept 's/^x-claude-sandbox-version:.*/x-claude-sandbox-version: 0/' {COMPOSE}", f"mv {COMPOSE}.kept {COMPOSE}"),
                    "no broker": ("systemctl stop claude-sandbox-broker.socket claude-sandbox-broker.service; rm -f " + SOCKET, "systemctl start claude-sandbox-broker.socket")}[how]
    before, its = stack.ids(), images(stack)
    stack.sh(change)
    try:
        done = stack.install()
        assert done.status == 1, f"STK-09: with {how}: exit status {done.status}\n{done.said[-2500:]}"
        assert f"sudo {stack.checkout}/install-host.sh --user {NAME}" in done.said.replace("'", "").replace("\\ ", " "), f"STK-09: {done.said[-1500:]}"
        assert stack.ids() == before and images(stack) == its, "STK-09: the stack was changed"
    finally:
        stack.sh(back)


def test_STK_06_a_service_that_does_not_answer_within_60_s_is_named_with_where_to_look(stack):
    """STK-06: a service that comes up and does not answer (its directory in the stack's volume is open to others, which SVC-11 refuses) has install.sh stop with exit status 1, naming it and the commands that say more."""
    stack.sh(f"chmod 755 {kept(STATE)}/agent")
    try:
        stack.ask("stack.restart", container="agent")
        done = stack.install()
        assert done.status == 1 and all(command in done.said for command in where_to_look("agent")), \
            f"STK-06: exit status {done.status}\n{done.said[-2500:]}"
    finally:
        stack.sh(f"chmod 700 {kept(STATE)}/agent")
        stack.ask("stack.up")


# --- STK-46: a boot, and a restart of Docker ---------------------------------------------------------------------------------------------------------------------------------------------------------

def by_docker_alone(stack, before: dict, when: str) -> None:
    """STK-46: the very containers of before run again, started by Docker, and are ready within 120 s."""
    all_run(stack, 120)
    assert stack.ids() == before, f"STK-46: {when} there are other containers than before: {[n for n, i in stack.ids().items() if before.get(n) != i]}"
    answering(stack)
    only_the_brokers(stack, when)


def test_STK_46_INST_158_after_a_restart_of_docker_each_container_runs_again_as_it_was_made(stack):
    """STK-46, INST-158: Docker's service is started anew: each container of the stack is the one of before and runs, ready within 120 s of it, but for one that somebody had stopped, which stays so until the stack's command (STK-47), which starts it and touches no other."""
    stack.docker("stop", "claude-sandbox-sweep-1")  # which no other container asks, so that each is ready without it
    before, stopped = stack.ids(), json.loads(stack.docker("inspect", "claude-sandbox-sweep-1"))[0]["Id"]
    stack.restart_docker()
    all_run(stack, 120, but=("sweep",))
    assert stack.ids() == before, "STK-46: other containers than before, or one that somebody had stopped"
    since = {n: stack.service(n)["State"]["StartedAt"] for n in before}
    assert (done := stack.stack_up()).status == 0, f"STK-47: {done.said[-1500:]}"
    by_docker_alone(stack, {**before, "sweep": stopped}, "after a restart of Docker")
    assert {n: stack.service(n)["State"]["StartedAt"] for n in before} == since, "STK-47: the command touched a container that ran"


def test_STK_46_INST_158_after_a_boot_the_services_run_without_a_login_of_NAME(stack):
    """STK-46, STK-29, INST-158: the machine boots anew, lingering off, and NAME logs in nowhere (their user manager does not run): each container of the stack is the one of before and runs, ready within 120 s of Docker's start, with NAME's directories mounted in it and the key of before; run.sh works without a login; there is no unit but the Docker broker's two."""
    stack.sh(f"echo of-now >{kept(STATE)}/plugin-data/kept; chown {UID}:{GID} {kept(STATE)}/plugin-data/kept")
    stack.sh(f"rm -f /var/lib/systemd/linger/{NAME}")
    before, booted, key = stack.ids(), stack.sh("stat -c %Y /proc/1").strip(), service_key(stack)
    try:
        stack_host.docker("restart", "--time", "60", stack.id, timeout=180)
        assert stack.until(lambda: stack.run("docker version").status == 0, 120), "the check itself: Docker does not run"
        assert stack.sh("stat -c %Y /proc/1").strip() != booted, "the check itself: it did not boot"
        assert "nina" not in stack.run("loginctl list-users --no-legend").said, "the check itself: NAME is logged in"
        by_docker_alone(stack, before, "after a boot")
        assert inside(stack, "plugin-data", "cat", f"{STATE}/plugin-data/kept") == "of-now\n", "STK-46: the service has not its directory"
        assert service_key(stack) == key, "SVC-29: the key is another after a boot"
        listed = lambda: stack.run(f"cd / && {shlex.quote(stack.checkout)}/run.sh --list", user=NAME)  # noqa: E731
        assert stack.until(lambda: listed().status == 0, 60), f"INST-158: without a user session of NAME's run.sh says: {listed().said[-1500:]}"
    finally:
        stack.sh(f"touch /var/lib/systemd/linger/{NAME} && systemctl start user@{UID}.service")
        stack.until(lambda: stack.run(f"systemctl is-active user@{UID}.service").said.strip() == "active", 60)
