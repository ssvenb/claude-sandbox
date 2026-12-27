"""What install-host.sh says of the sessions that an update from a version before the services' stack ends (REQUIREMENTS.md › install-host.sh: INST-155), over a host of stand-ins (installers.py).

What does it is migrating.py's to say, and no other file depends on this one: the user has decided that a script of its own is to move an installation over, whose requirements are being written."""
import json
import os
import re
import shutil
import subprocess

import pytest

from support.harness import REPO

from acceptance.installers import tree
from acceptance.migrating import set_up_by_root

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")


# --- INST-155: the sessions of a version before the services' stack, whose broker's restart ends them ------------------------------

def of_before(host, *running: str, stopped: tuple = (), unlabelled: tuple = (), broker: str = "before the stack") -> dict:
    """A host with containers of these names, those `running` and `stopped` with the owner's label, and root's copy of the Docker broker: of a version `before the stack`, whose directory has no stack.py; one `with the stack`; or `none`. What install-host.sh writes, as it is there now."""
    host.root()
    if broker != "none":
        assert host.install_host().returncode == 0
        (host.broker / "broker.py").write_text("# of an earlier version\n")
        if broker == "before the stack":
            for name in ("stack.py", "mounts.py"):
                (host.broker / name).unlink(missing_ok=True)
            shutil.rmtree(host.compose)
    owned = {"claude-sandbox.owner": "1001"}
    there = [(name, True, owned) for name in running] + [(name, False, owned) for name in stopped] + [(name, True, {}) for name in unlabelled]
    (host.tmp / "containers.json").write_text(json.dumps([{"id": f"{n:064x}", "name": name, "image": "sha256:" + "0" * 64, "labels": labels, "running": runs} for n, (name, runs, labels) in enumerate(there, 1)]))
    return tree(host.broker)


def says_nothing(host) -> None:
    """Docker answers which version it is, and not which containers there are."""
    text = (host.stubs / "docker").read_text().split("\n", 2)
    (host.stubs / "docker").write_text("\n".join([*text[:2], 'case "$1 $2" in ps*|"container ls"*|"container list"*|inspect*) echo "Error response from daemon: context deadline exceeded" >&2; exit 1 ;; esac', text[2]]))


def ending(done) -> list[str]:
    """The warnings that sessions end."""
    return [line for line in done.stderr.splitlines() if line.startswith("⚠️") and "sessions" in line and "/workspace" in line]


def test_INST_155_install_host_names_the_sessions_that_an_older_brokers_restart_ends_and_goes_on(host):
    """INST-155: root's copy of the broker is of a version without the stack, and two sessions' agents run: one warning that the running sessions end now and that what is not pushed from /workspace is lost, with the RUN_ID of both; not of a container that has ended, of one of that form without the owner's
    label, or of any other of the sandbox's. It asks nothing (its input is empty) and goes on: exit status 0, the new broker in place. Run again, with that one there: no such warning."""
    of_before(host, "sandbox-0a1b2c", "sandbox-d4e5f6", "claude-sandbox-demo-777777", "sandbox-0a1b2c-x", stopped=("sandbox-aaaaaa",), unlabelled=("sandbox-bbbbbb",))
    done = set_up_by_root(host)
    assert done.returncode == 0, done.stdout + done.stderr
    [said] = ending(done) or [None]
    assert said and "lost" in said and "end" in said, f"INST-155: not one warning that the sessions end: {done.stderr}"
    assert sorted(set(re.findall(r"\b[0-9a-f]{6}\b", said))) == ["0a1b2c", "d4e5f6"], f"INST-155: {said}"
    assert (host.broker / "stack.py").is_file() and (host.broker / "broker.py").read_text() != "# of an earlier version\n", "INST-155: it did not go on"
    assert ending(set_up_by_root(host)) == [], "INST-155: warned though the broker has the stack's program by now"


def test_INST_155_where_docker_does_not_say_which_containers_run_it_says_that_it_cannot_tell(host):
    """INST-155: the same broker, and Docker does not say which containers run: the warning says that the running sessions end now, what is lost, and that it cannot tell which sessions run; exit status 0, the new broker in place."""
    of_before(host, "sandbox-0a1b2c")
    says_nothing(host)
    done = set_up_by_root(host)
    assert done.returncode == 0, done.stdout + done.stderr
    [said] = ending(done) or [None]
    assert said and "lost" in said and "end" in said and re.search(r"\b(cannot|can't|not)\b.*\btell\b|\bcannot be told\b", said), f"INST-155: {done.stderr}"
    assert "0a1b2c" not in said and (host.broker / "stack.py").is_file(), said


@pytest.mark.parametrize("docker", ["says which", "does not say"])
@pytest.mark.parametrize("broker", ["with the stack", "none"])
def test_INST_155_beside_a_broker_that_has_the_stacks_program_or_none_nothing_is_warned(host, broker, docker):
    """INST-155: a session's agent runs, and root's copy of the broker has `stack.py` (its sessions go on through a restart: SVC-38), though it is of an earlier version and is replaced, or there is no broker at all: no such warning, whether or not Docker says which containers run."""
    of_before(host, "sandbox-0a1b2c", broker=broker)
    if docker == "does not say":
        says_nothing(host)
    done = set_up_by_root(host)
    assert done.returncode == 0, done.stdout + done.stderr
    assert ending(done) == [] and (host.broker / "broker.py").read_text() != "# of an earlier version\n", f"INST-155: {done.stderr}"


def test_INST_155_without_a_session_that_runs_nothing_is_warned(host):
    """INST-155: the broker of before is replaced while no container of a session's agent runs, only one that has ended and others of the sandbox's: no such warning."""
    of_before(host, "claude-sandbox-demo-777777", stopped=("sandbox-aaaaaa",))
    done = set_up_by_root(host)
    assert done.returncode == 0 and ending(done) == [], f"INST-155: {done.returncode}: {done.stderr}"


@pytest.mark.parametrize("docker", ["says which", "does not say"])
def test_INST_155_the_warning_comes_before_the_brokers_first_file_is_another(host, docker):
    """INST-155: "before it changes the first file of the broker": nobody reads what install-host.sh warns, so that the system ends it as it writes its first warning, which is this one: the broker's files, its units and the compose file are those of before, and systemd was told nothing."""
    before = of_before(host, "sandbox-0a1b2c")
    if docker == "does not say":
        says_nothing(host)
    units = tree(host.units)
    said = host.tmp / "first"
    read, write = os.pipe()
    os.close(read)
    try:
        with open(said, "w") as out:
            host.logfile.write_text("")
            done = subprocess.run(["bash", str(REPO / "install-host.sh"), "--user", "svc"], env=host.env(), stdin=subprocess.DEVNULL, stdout=out, stderr=write, timeout=180, check=False)
    finally:
        os.close(write)
    assert done.returncode != 0, "the check itself: it warned of nothing"
    assert tree(host.broker) == before and tree(host.units) == units and not host.compose.exists(), f"INST-155: files were changed before the warning; it had come to:\n{said.read_text()}"
    assert not [line for line in host.logfile.read_text().splitlines() if line.startswith("systemctl") and {"restart", "try-restart", "enable", "daemon-reload"} & set(line.split())], host.logfile.read_text()
    whole = host.install_host()
    assert whole.stderr.splitlines()[:1] == ending(whole)[:1] != [], f"the check itself: the first warning is another: {whole.stderr}"
