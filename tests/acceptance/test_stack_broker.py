"""What root's Docker broker makes of the runs' own containers from step 2 of part 4.3b2 of stage 4 on, on a host of the test's own with a journal and a real Docker (stack_host.py): the journal as their log (REQUIREMENTS.md › The services'
containers: STK-11; › The sandbox service: SBX-35), what each of them has to be (SECURITY.md: SEC-107, SEC-110) and where a mount may come from (SEC-118).

**The journal, to be shown first** (ARCHITECTURE.md, the table "To be shown first", its open row): nothing is to be built on it before these tests say that it holds. What they found on Docker Engine 29.10.2 with the driver set by hand: a container's last lines
are there at once, also of one that ended at once and of a last line without a newline, and stay after it was removed. A burst of 100 000 lines has journald leave out lines, a quiet container's among them, while `workload.log` still has every one, since Docker
keeps a copy of its own beside this driver for as long as the container is there. So by the table's last column the journal stays, and the README names the limit.

Asked as the sandbox service asks, or whoever took it over: on the broker's socket, as NAME."""
import json
import re
import secrets

import pytest

from acceptance import stack_host
from acceptance.stack_host import DATA, HOME, KEPT, NAME, STATE, UID, GID, WORKSPACES, confined, kept
from support.harness import REPO

RUN = "claude-sandbox-run"  # STK-11: the identifier of every container of the runs' own
# How a request may ask for the read-only root that ARCHITECTURE.md has these containers have, whose field it does not name; {}: the broker gives it by itself.
READ_ONLY = ({}, {"read_only": True}, {"read_only_root": True}, {"readonly_root": True}, {"readonly": True})
KINDS = ("run", "executor", "plugin")


@pytest.fixture(scope="module")
def host():
    """No stack is needed, but root's broker and the host image: install.sh's part of it is told from `installed`."""
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.installed = h.install()
        assert h.run("docker image inspect claude-sandbox-host").status == 0, f"STK-05: there is no host image: {h.installed.said[-2000:]}"
        yield h
    finally:
        h.close()


@pytest.fixture
def broker(host):
    """The host; the containers a test had the broker make are gone after it."""
    host.names = []
    yield host
    for name in host.names:
        host.run(f"docker rm --force {name}")


def asked(host, name: str, kind: str, command: list, **more) -> dict:
    """The request for one of the runs' own containers, as ARCHITECTURE.md's table of the broker's operations has it."""
    return {"name": name, "image": "claude-sandbox-host", "labels": {"claude-sandbox.kind": kind, "claude-sandbox.run": "0a1b2c"}, "user": f"{UID}:{GID}", "drop_capabilities": True, "init": True,
            "entrypoint": command[0], "command": command[1:], **more}


def made(host, command: list, kind: str = "run", start: bool = True, **more) -> str:
    """Such a container, made by the broker and started: its name."""
    host.names.append(name := f"claude-sandbox-{kind}-{secrets.token_hex(4)}")
    said = [host.ask("sandbox.create", **asked(host, name, kind, command, **more, **field)) for field in READ_ONLY]
    assert [s for s in said if "result" in s], f"SEC-110: the broker makes no container of the kind {kind}, however it is asked for a read-only root: {said}"
    if start:
        answer = host.ask("sandbox.start", id=name)
        assert "error" not in answer, answer
    return name


def printing(host, script: str) -> str:
    """A run's container that runs that shell script: its name. Its log is the journal, or nothing of what follows is about it."""
    name = made(host, ["sh", "-c", script])
    log = json.loads(host.docker("inspect", "--format", "{{json .HostConfig.LogConfig}}", name))
    assert log["Type"] == "journald" and log["Config"].get("tag") == RUN, f"STK-11: a container of the kind `run` has not the journal for its log, under {RUN}: {log}"
    return name


def ended(host, name: str) -> None:
    host.sh(f"docker wait {name}", timeout=120)


def last(host, name: str, lines: int = 20) -> list[str]:
    """What `workload.log` asks the broker for: the container's last lines, both outputs."""
    said = host.python(LOGS, stack_host.SOCKET, name, lines)
    return json.loads(said)


LOGS = r"""
import base64, json, socket, sys
with socket.socket(socket.AF_UNIX) as s:
    s.settimeout(60)
    s.connect(sys.argv[1])
    s.sendall(json.dumps({"v": 1, "op": "sandbox.logs", "args": {"id": sys.argv[2], "tail": int(sys.argv[3])}}).encode() + b"\n")
    said = [json.loads(line) for line in s.makefile("rb")]
print(json.dumps(b"".join(base64.b64decode(m.get("out") or m.get("err") or "") for m in said if "out" in m or "err" in m).decode(errors="replace").splitlines()))
"""


def journal(host, mark: str) -> list[str]:
    """The lines with `mark` under the runs' identifier."""
    return [line for line in host.sh(f"journalctl --no-pager -o cat -t {RUN}; true").splitlines() if mark in line]


# --- the journal as the log of a run's own containers: to be shown first -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("ends", ["at once", "after a while"])
def test_STK_11_SBX_35_the_last_20_lines_are_there_as_the_container_has_ended(broker, ends):
    """SBX-35, STK-11: a run's container prints 50 lines and one without a newline, and ends, at once or some time after its first line: once it has ended `workload.log` gives its last 20 lines, that last one among them."""
    for _ in range(3):
        mark = secrets.token_hex(4)
        name = printing(broker, f"i=1; while [ $i -le 50 ]; do echo {mark} $i; {'[ $i != 10 ] || sleep 1; ' if ends != 'at once' else ''}i=$((i + 1)); done; printf '{mark} the end'")
        ended(broker, name)
        wanted = [*(f"{mark} {i}" for i in range(32, 51)), f"{mark} the end"]
        broker.until(lambda: last(broker, name) == wanted, 30, 0.2)  # noqa: B023
        assert last(broker, name) == wanted, f"SBX-35: the last 20 lines of a container that ended {ends}: {last(broker, name)}"


def test_STK_11_the_lines_are_in_the_journal_after_the_container_was_removed(broker):
    """STK-11, SBX-33: a run's container prints on both outputs, ends and is removed by the broker: each of its lines is under `journalctl -t claude-sandbox-run`."""
    mark = secrets.token_hex(4)
    name = printing(broker, f"echo {mark} out; echo {mark} err >&2; printf '{mark} the end'")
    ended(broker, name)
    assert "result" in broker.ask("sandbox.remove", id=name) and broker.run(f"docker inspect {name}").status != 0, "the check itself: it is there still"
    wanted = {f"{mark} out", f"{mark} err", f"{mark} the end"}
    broker.until(lambda: set(journal(broker, mark)) == wanted, 30)
    assert set(journal(broker, mark)) == wanted, f"STK-11: in the journal of {RUN}: {journal(broker, mark)}"


def test_SBX_35_the_last_lines_are_there_though_another_container_prints_100000_at_once_and_the_readme_names_the_limit(broker):
    """SBX-35, STK-11: while another of the runs' containers prints 100 000 lines at once, more than journald takes of Docker as a whole, one prints 30: `workload.log` gives its last 20 all the same. The journal itself may lack some of both by then
    (the table's fallback, "if the burst alone fails, the journal stays"), so the README says so, beside the identifier: it names journald's `RateLimitBurst`."""
    mark = secrets.token_hex(4)
    burst = printing(broker, "python3 -c 'for i in range(100000): print(\"burst\", i)'")
    quiet = printing(broker, f"i=1; while [ $i -le 30 ]; do echo {mark} $i; i=$((i + 1)); done")
    ended(broker, burst), ended(broker, quiet)
    wanted = [f"{mark} {i}" for i in range(11, 31)]
    broker.until(lambda: last(broker, quiet) == wanted, 30)
    assert last(broker, quiet) == wanted, f"SBX-35: beside a burst: {last(broker, quiet)}"
    assert last(broker, burst, 1) == ["burst 99999"], f"SBX-35: of the burst itself: {last(broker, burst, 1)}"
    text = (REPO / "README.md").read_text()
    assert RUN in text and "RateLimitBurst" in text, f"ARCHITECTURE.md, To be shown first: the README does not say that the journal may lack lines of {RUN}, and what sets the limit (RateLimitBurst)"


# --- SEC-107, SEC-110: what the broker has a run's own container be ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", KINDS)
def test_SEC_110_SEC_107_a_container_of_the_runs_own_kinds_is_NAMEs_with_nothing_to_gain(broker, kind):
    """SEC-110, SEC-107, STK-11 (ARCHITECTURE.md, `sandbox.create`): one of the kind `run`, `executor` or `plugin` that is asked for as it has to be: it runs as NAME, without a capability or a way to gain one, writes to /tmp alone, forwards nothing, checks a packet's
    source on each of its networks, and has the journal for its log."""
    nets = [f"cs-t-{secrets.token_hex(3)}" for _ in range(2)]
    try:
        for net in nets:
            assert "result" in broker.ask("network.create", name=net)
        c = confined(broker, made(broker, ["sleep", "600"], kind, networks=[{"name": n, "aliases": []} for n in nets]), [])
        log = c["HostConfig"]["LogConfig"]
        assert log["Type"] == "journald" and log["Config"].get("tag") == RUN, f"STK-11: {kind}: {log}"
    finally:
        for name in broker.names:
            broker.run(f"docker rm --force {name}")
        for net in nets:
            broker.ask("network.remove", network=net)


WRONG = {"another image": {"image": "claude-sandbox-other"}, "root": {"user": "0:0"}, "another user": {"user": "1777:1777"}, "no user": {"user": None}, "its capabilities kept": {"drop_capabilities": False},
         "a way to its networks": {"features": ["net_admin"]}, "a tunnel device": {"features": ["tun"]}, "a Docker of its own": {"features": ["sysbox"]}}


@pytest.mark.parametrize("what", WRONG)
def test_SEC_110_the_broker_refuses_one_of_the_runs_own_kinds_that_is_more_than_it_may_be(broker, what):
    """SEC-110 (ARCHITECTURE.md: "must have the host image, the caller's uid, `drop_capabilities`, a read-only root, no feature"): a container of the kind `run`, `executor` or `plugin` with another image, another user or none, its capabilities or a feature: refused, and none is
    there. The same without that label is an agent's or a plugin's container, which may have it."""
    if what == "another image":
        assert broker.build("claude-sandbox-other", "FROM python:3.13-alpine\n") == 0, "the check itself: the image is not built"
    for kind in KINDS:
        name = f"claude-sandbox-{kind}-{secrets.token_hex(4)}"
        broker.names.append(name)
        for field in READ_ONLY:
            said = broker.ask("sandbox.create", **{**asked(broker, name, kind, ["sleep", "60"]), **field, **WRONG[what]})
            assert said.get("refused") is True, f"SEC-110: one of the kind {kind} with {what}: {said}"
        assert broker.run(f"docker inspect {name}").status != 0, "SEC-110: refused, and it is there"
    broker.names.append(name := f"sandbox-{secrets.token_hex(3)}")
    said = broker.ask("sandbox.create", **{**asked(broker, name, "x", ["sleep", "60"]), "labels": {}, **WRONG[what]})
    assert "result" in said, f"the check itself: a container of no such kind with {what}: {said}"


# --- SEC-118: where a mount may come from ------------------------------------------------------------------------------------------------------------------------------------

FROM = [f"{WORKSPACES}/of-a-run", f"{DATA}/data/p", f"{DATA}/plugins/x/0a1b2c/y", f"{STATE}/sessions/secrets/s", f"{STATE}/agent/homes/claude", f"{STATE}/credentials/runs/r"]  # ARCHITECTURE.md, Where a mount may come from
OUTSIDE = [f"{STATE}/plugin-data", f"{STATE}/agent", f"{STATE}/credentials", f"{STATE}/credproxy", f"{STATE}/credproxy/runs/r/s/sandbox", f"{STATE}/delegation/run-r", f"{STATE}/sessions-too/x"]  # in the volume, and in none of those
ONLY_AT_HOME = [f"{WORKSPACES}/of-the-home", f"{DATA}/data/of-the-home", f"{STATE}/sessions/secrets/of-the-home"]
NOT = [*OUTSIDE, *ONLY_AT_HOME, STATE, WORKSPACES, DATA, HOME, f"{HOME}/.ssh", f"{HOME}/.config/claude-sandbox", f"{HOME}/sandbox checkout", f"{HOME}/.local/share", f"{STATE}/service.key", f"{STATE}/driver.token", f"{STATE}/executor.token",
       "/tmp/of-nina", "/var/tmp/of-nina", f"/run/user/{UID}", f"{WORKSPACES}-too/x", "/run/claude-sandbox", "/etc", "/",
       KEPT, f"{KEPT}/state", f"{KEPT}/workspaces/of-a-run", f"{KEPT}/data/data/p", f"/var/lib/claude-sandbox/{UID}"]


@pytest.fixture(scope="module")
def places(host):
    """Each of FROM and OUTSIDE is there in the stack's volume, and each of FROM and NOT that NAME can make in the home, NAME's own, so that only where it lies can be what is wrong with it; `where` says of each of FROM in which of the two it is."""
    host.run("; ".join(f"[ -e '{p}' ] || mkdir -p '{p}'" for p in [*FROM, *NOT]), user=NAME)
    host.sh("; ".join(f"echo of-the-home >'{p}/where'" for p in FROM), user=NAME)
    host.sh("; ".join(f"[ -e '{kept(p)}' ] || mkdir -p '{kept(p)}'" for p in [*FROM, *OUTSIDE]) + "; " + "; ".join(f"echo of-the-volume >'{kept(p)}/where'" for p in FROM) +
            "; " + "; ".join(f"chown -R {UID}:{GID} '{KEPT}/{part}'" for part in ("state", "workspaces", "data")))


def test_SEC_118_a_mount_comes_from_the_sandboxs_own_directories_alone(broker, places):
    """SEC-118, SEC-128, RTM-13: NAME asks for a container with one mount: from each directory of ARCHITECTURE.md's table it is made, and what is mounted is the directory of the stack's volume, though NAME has one of that name in the home; from one that is only in the home, from one of the volume by its place on the
    host or the volume itself, from NAME's home, the settings, the checkout, the directories above those of the table, the service key, the tokens, another service's
    directory (the places of the credential proxy's and the delegation service's sockets, before part 4.4, among them), /tmp, NAME's runtime directory, a neighbour whose name only begins alike, the directory of the broker's socket and the host's own: refused, naming the path, read-only or not, and none is there."""
    wrong = {}
    for path in [*FROM, *NOT]:
        for readonly in (True, False):
            broker.names.append(name := f"claude-sandbox-m-{secrets.token_hex(4)}")
            said = broker.ask("sandbox.create", name=name, image="claude-sandbox-host", entrypoint="cat", command=["/m/where"], mounts=[{"source": path, "target": "/m", "readonly": readonly}])
            there = broker.run(f"docker inspect {name}").status == 0
            if there is not (path in FROM) or (path in NOT and not (said.get("refused") is True and re.search(rf"{re.escape(path)}(?![\w-])", said["error"]))):
                wrong[path] = said
            elif path in FROM and (read := broker.docker("start", "--attach", name).strip()) != "of-the-volume":
                wrong[path] = f"mounted is what is {read}"
    assert not wrong, f"SEC-118: {json.dumps(wrong, indent=1)[:3000]}"


def test_SEC_118_a_link_in_one_of_them_leads_nowhere_else(broker, places):
    """SEC-118, SEC-109: in a directory of the table, in the stack's volume, which who has the sandbox service writes, lies a link to the settings, and one in the place of a directory on the way: refused, naming the path as asked."""
    base = WORKSPACES
    broker.sh(f"ln -sfn {HOME}/.config/claude-sandbox {kept(base)}/link; ln -sfn {STATE} {kept(base)}/up; ln -sfn ../state {kept(base)}/beside; chown -h {UID}:{GID} {kept(base)}/link {kept(base)}/up {kept(base)}/beside")
    for path in (f"{base}/link", f"{base}/up/service.key", f"{base}/up/sessions", f"{base}/beside/plugin-data", f"{base}/of-a-run/../../.ssh"):
        broker.names.append(name := f"claude-sandbox-m-{secrets.token_hex(4)}")
        said = broker.ask("sandbox.create", name=name, image="claude-sandbox-host", entrypoint="sleep", command=["60"], mounts=[{"source": path, "target": "/m"}])
        assert said.get("refused") is True and path in said["error"], f"SEC-118: {path}: {said}"
