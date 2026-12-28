"""Acceptance tests of what the sandbox service keeps of the logs of a run's own containers (REQUIREMENTS.md › The sandbox service: SBX-60, SBX-33; the root's STK-11), for step 6.3 of stage 6: a session started by the driver's `start` on the service's daemon in HOME, over a stand-in docker, into whose log of the session's
container the test writes. A driver asks by the op `log`, `{"id": <the session's id>}`, answered with a list of `{"container": <its name>, "log": <text>}`, one for each container the service started for the run, in the order they were started. On a real Docker, with the containers of a run whose plugin has a process of its own:
tests/real/acceptance/stack/test_stack_run_logs.py."""
import json
import os
from pathlib import Path

import pytest

from support.harness import load

from acceptance.services import SANDBOX, ask, until

session = load("src/services/sandbox/tests/acceptance/test_session_holders.py").session  # a fixture: a session whose process runs until it is told to end
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
MIB = 1 << 20


def docker_of(d) -> Path:
    """The stand-in docker's directory: what containers there are, and each one's log."""
    return Path(d.env["FAKE_DOCKER"])


def container(s) -> dict | None:
    """The session's own container, as the stand-in has it."""
    return next((c for c in json.loads((docker_of(s.d) / "containers.json").read_text()) if c["Name"] == f"/claude-sandbox-run-{s.id}"), None)


def prints(s, text: str) -> None:
    """The session's container has printed this: it is in Docker's log of it."""
    its = container(s)
    assert its, "the check itself: the session has no container of its own"
    with (docker_of(s.d) / f"log-{its['Id']}").open("ab") as log:
        log.write(text.encode())


def logs(s, who: str = "driver") -> dict:
    return ask(s.d.home, "log", {"id": s.id}, identity=who, name=SANDBOX[1])


def kept(s) -> str:
    """The log of the session's container, as the service answers it to a driver."""
    said = logs(s)
    assert "ok" in said, f"SBX-60: the op `log`: {said}"
    found = {one["container"]: one["log"] for one in said["ok"]}
    assert f"claude-sandbox-run-{s.id}" in found, f"SBX-60: the logs are of {sorted(found)}"
    return found[f"claude-sandbox-run-{s.id}"]


def stopped(s) -> None:
    """The session has ended, and its container is gone (SBX-33)."""
    assert "ok" in ask(s.d.home, "stop", {"id": s.id}, name=SANDBOX[1])
    assert until(lambda: (s.summary() or {}).get("exit") is not None, 40) and until(lambda: container(s) is None, 40), "SBX-33: the session's container is there still"


def test_SBX_60_of_a_session_that_runs_the_log_is_what_docker_has_then(session):
    """SBX-60 ("for a container that is still there with what its log holds then"): what is printed between two questions is in the second answer."""
    s = session()
    prints(s, "a first word\n")
    assert "a first word" in kept(s) and "a second word" not in kept(s)
    prints(s, "a second word\n")
    assert "a first word\na second word" in kept(s), f"SBX-60: {kept(s)[-300:]!r}"


def test_SBX_60_SBX_33_the_log_outlives_the_container_until_the_session_is_deleted(session):
    """SBX-60: the session ends and its container is removed: its log is answered as before, also by the service started anew; the session deleted, there is none, and none of it lies in the service's state."""
    s = session()
    prints(s, "the last words of a container\n")
    stopped(s)
    assert "the last words of a container" in kept(s), "SBX-60: once the container was removed"
    s.d.start()
    assert "the last words of a container" in kept(s), "SBX-60: after the service was started anew"
    assert "ok" in ask(s.d.home, "remove", {"id": s.id}, name=SANDBOX[1])
    said = logs(s)
    assert said.get("error", {}).get("kind") == "not_found", f"SBX-60: of a session that was deleted: {said}"
    left = [p for p in (s.d.home / ".local/state/claude-sandbox").rglob("*") if p.is_file() and b"the last words of a container" in p.read_bytes()]
    assert not left, f"SBX-60: kept beyond the session: {left}"


def test_SBX_60_the_last_MiB_is_kept_and_no_more(session):
    """SBX-60: of 3 MiB that a container has printed the last 1 MiB, whole: neither less, nor all of it."""
    s = session()
    lines = [f"{n:07d} " + "x" * 119 + "\n" for n in range(3 * MIB // 128)]
    prints(s, "".join(lines))
    stopped(s)
    said = kept(s)
    numbers = [int(line[:7]) for line in said.splitlines()[1:] if line[:7].isdigit()]  # the first may be cut
    assert numbers and numbers == list(range(numbers[0], numbers[0] + len(numbers))) and numbers[-1] == len(lines) - 1, f"SBX-60: not the end of it without a gap: {numbers[:2]} to {numbers[-2:]}"
    assert MIB - 256 <= len(said.encode()) <= MIB + 256, f"SBX-60: {len(said.encode())} bytes are kept"


def test_SBX_60_SBX_07_the_logs_are_a_drivers_to_read(session):
    """SBX-60 ("answer the driver with it"), SBX-07: a plugin and the agent of a run, a run's container and an executor are refused, naming the op; of an id that is no session's a driver learns that there is none."""
    s = session()
    prints(s, "for a driver alone\n")
    assert "for a driver alone" in kept(s)
    for who in ("plugin:p@0a1b2c-1a2b3c4d", "agent:mine@0a1b2c-1a2b3c4d", "container@0a1b2c-1a2b3c4d", "executor"):
        said = logs(s, who)
        assert said.get("error", {}).get("kind") in ("denied", "refused") and "for a driver alone" not in json.dumps(said), f"SBX-07: {who}: {said}"
    said = ask(s.d.home, "log", {"id": "abcdef"}, name=SANDBOX[1])
    assert said.get("error", {}).get("kind") == "not_found", said
