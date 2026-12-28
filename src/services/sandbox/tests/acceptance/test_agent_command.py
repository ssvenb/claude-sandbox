"""Acceptance tests of `agent_command`, the sandbox service's op by which a job of the stack's executor has an agent's sign-in or sign-in check run in a container (REQUIREMENTS.md › Services › The sandbox service: SBX-57 to SBX-59, SVC-25,
SVC-27; › Image build: INST-32, INST-133): who may ask for one, from which image it is made, and what is built where there is none, over a stand-in docker that says what it was asked for (support.harness). The container itself, what it has and
how the login goes in and out, needs an engine: tests/real/acceptance/stack/test_stack_sign_in.py. The op as it is asked and answered: acceptance/sign_ins.py's docstring."""
import base64
import hashlib
import json
import os
import threading
import time
from pathlib import Path

import pytest

from support.harness import FakeDocker

from acceptance.services import SANDBOX, Daemon, address_of, close_run, greeted, open_run, stand_in_docker, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN = "0a1b2c-1a2b3c4d"
BUILT = {"claude-sandbox.inputs": "e" * 64}  # what every image the sandbox built has
PLUGINS = sorted(p.parent.name for p in (Path(__file__).resolve().parents[5] / "plugins").glob("*/plugin.json"))


class Asked:
    """A request on its way, on a connection of its own: `.said` each line of the answer, `.over` once there comes no more; `.build` what the build printed so far."""

    def __init__(self, home, who="agent:mine", word="login", build=True, data=None):
        self.wire = greeted(address_of(home, SANDBOX[1]), token(home, who))
        self.said, self.over = [], threading.Event()
        self.wire.sock.settimeout(None)
        login = {"path": ".mine/login.json", **({} if data is None else {"data": base64.b64encode(data).decode()})}
        self.wire.send(self.wire.request("agent_command", {"command": ["mine-cli", word], "env": {}, "login": login, "build": build}))
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            while (said := self.wire.recv()) is not None:
                self.said.append(said)
                if "end" in said or "error" in said:
                    break
        except (OSError, ValueError, AssertionError):
            pass
        self.over.set()

    @property
    def build(self) -> str:
        return b"".join(base64.b64decode(s["event"]["build"]) for s in list(self.said) if "build" in (s.get("event") or {})).decode()

    def error(self, within: float = 60) -> dict:
        assert self.over.wait(within) and self.said and "error" in self.said[-1], f"SBX-57: answered {self.said}, no error"
        assert self.said[-1]["error"]["kind"] != "unknown_op", f"SBX-57: the sandbox service has no op agent_command: {self.said[-1]}"
        return self.said[-1]["error"]

    def there(self) -> "Asked":
        """The op is there: said at once, not after a wait for what it does."""
        assert not (self.over.wait(0.5) and self.said and (self.said[-1].get("error") or {}).get("kind") == "unknown_op"), "SBX-57: the sandbox service has no op agent_command"
        return self

    def close(self):
        self.wire.close()


class Service:
    def __init__(self, home, env: dict):
        self.home, self.docker, self.asked = home, FakeDocker(Path(env["FAKE_DOCKER"])), []
        self.daemon = Daemon(home, {**os.environ, "HOME": str(home), **env}, name=SANDBOX[1], folder=SANDBOX[0]).start()

    def ask(self, **how) -> Asked:
        self.asked.append(Asked(self.home, **how))
        return self.asked[-1]

    def images(self, *them: dict) -> None:
        (self.docker.dir / "images.json").write_text(json.dumps(list(them)))

    def on_build(self, script: str) -> None:
        (self.docker.dir / "on-build").write_text(script)

    def builds(self) -> list[dict]:
        """Each build: {"tag", "args", "labels", "pull"}."""
        found = []
        for call in self.docker.calls("build"):
            def values(flag, call=call):
                return [call[i + 1] for i, a in enumerate(call) if a == flag]
            found.append({"tag": values("--tag")[0], "args": dict(v.split("=", 1) for v in values("--build-arg")), "labels": dict(v.split("=", 1) for v in values("--label")), "pull": "--pull" in call})
        return found

    def made(self) -> list:
        """The sign-in's containers it had made: (name, the image it named)."""
        return [(c[1], c[2]["Image"]) for c in self.docker.calls("create")]

    def close(self) -> None:
        for one in self.asked:
            one.close()
        self.daemon.stop()


@pytest.fixture
def service(home):
    with stand_in_docker() as env:
        s = Service(home, env)
        yield s
        s.close()


def an_image(n: int, tag: str | None, agent: str, created: str, **labels) -> dict:
    return {"Id": f"sha256:{n:064x}", "RepoTags": [tag] if tag else [], "Created": created, "Config": {"Labels": {**BUILT, "claude-sandbox.agent": agent, **labels}}}


def a_sessions(n: int, project: str, agent: str = "mine", created: str = "2026-12-01T00:00:00Z") -> dict:
    return an_image(n, f"claude-agent:{agent}-{project}-{n:012x}", agent, created, **{"claude-sandbox.kind": "project", "claude-sandbox.name": project})


def sign_in_tag(agent: str) -> str:
    """SBX-58's tag, worked out from its text."""
    return f"claude-agent:{agent}-sign-in-{hashlib.sha256(f'{agent}:sign-in'.encode()).hexdigest()[:12]}"


# --- who may ask ------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["driver", "plugin:p", f"plugin:p@{RUN}", f"agent:mine@{RUN}", f"container@{RUN}", f"sibling@{RUN}", "executor", f"executor@{RUN}", "holder@0a1b2c3d"])
def test_SBX_57_SVC_27_no_other_caller_than_an_agents_code_without_a_run_is_served(service, who):
    """SBX-57, SVC-27, SEC-129: the driver, a plugin's code, a run's plugin, agent, container and executor, the stack's executor itself and a session's holder: refused, naming the caller and the op; nothing is built or started, though there is an image."""
    service.images(a_sessions(1, "p"))
    run = {"PATH": os.environ["PATH"], "HOME": str(service.home), "RUN_ID": RUN[:6], "RUN_DATE": "20261226", "REPO_URL": "https://github.com/o/widget.git", "AGENT": "mine"}
    assert "ok" in open_run(service.home, RUN, run, SANDBOX[1], agent="mine", plugins=[{"name": "p", "sibling": False}])
    had = service.made()
    try:
        error = service.ask(who=who, build=True).error()
        assert error["kind"] == "refused" and "agent_command" in error["message"] and who in error["message"], f"SVC-27: {error}"
        assert service.builds() == [] and [m for m in service.made() if m not in had and "sign-in" in m[0]] == []
    finally:
        close_run(service.home, RUN, SANDBOX[1])


# --- SBX-59 ----------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("there", ["no image", "images of others"])
def test_SBX_59_a_check_without_an_image_builds_none_and_starts_nothing(service, there):
    """SBX-59: no image of a session of the agent's nor one for a sign-in of it (none at all; another agent's, the host image, one built by hand under the agent's name): the check is answered `failed`; nothing is built, no container and no network made."""
    if there != "no image":
        service.images(a_sessions(1, "p", agent="other"), an_image(2, sign_in_tag("other"), "other", "2026-12-01T00:00:00Z"),
                       {"Id": f"sha256:{3:064x}", "RepoTags": ["claude-sandbox-services:latest"], "Created": "2026-12-01T00:00:00Z", "Config": {"Labels": {**BUILT, "claude-sandbox.host-image": "1"}}},
                       {"Id": f"sha256:{4:064x}", "RepoTags": ["claude-agent:mine"], "Created": "2026-12-01T00:00:00Z", "Config": {"Labels": {}}})
    error = service.ask(word="status", build=False, data=b"{}").error()
    assert error["kind"] == "failed", f"SBX-59: {error}"
    networks = service.docker.dir / "networks.json"
    assert service.builds() == [] and service.made() == [] and not (networks.exists() and json.loads(networks.read_text())), f"SBX-59: {service.docker.calls()}"


# --- SBX-58 ----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_SBX_58_a_first_sign_in_builds_the_agents_image_and_hands_on_what_it_prints(service, tmp_path):
    """SBX-58, INST-133: no image: one is built under the sign-in's tag, on the newest base images, with that agent's program and an ENABLED_PLUGINS that names no plugin (empty means all), no project's tools; what the build prints comes as it is printed; then the container is started from it. Asked for once more, nothing is built."""
    go = tmp_path / "go"
    service.on_build(f'echo "step one"\nfor i in $(seq 600); do [ -e "{go}" ] && break; sleep 0.1; done\necho "step two"\n')
    asked = service.ask().there()
    try:
        assert until(lambda: "step one" in asked.build, 30), f"SBX-58: what the build prints does not come as it prints it: {asked.said}"
        assert "step two" not in asked.build and service.made() == []
    finally:
        go.touch()
    assert until(lambda: "step two" in asked.build and service.made(), 30), f"SBX-58: {asked.said}, {service.made()}"
    [built] = service.builds()
    assert built["tag"] == sign_in_tag("mine") and built["pull"], f"SBX-58, INST-133: {built}"
    enabled = built["args"].get("ENABLED_PLUGINS", "").split()
    assert built["args"]["AGENT"] == "mine" and enabled and not set(enabled) & set(PLUGINS), f"SBX-58: {built['args']}"
    tools = {k: v for k, v in built["args"].items() if k.startswith("BUILD_") and v}
    assert not tools, f"SBX-58: a project's tools: {tools}"
    [(name, image)] = service.made()
    [there] = [i for i in json.loads((service.docker.dir / "images.json").read_text()) if sign_in_tag("mine") in i["RepoTags"]]
    assert name.startswith("claude-sandbox-sign-in-") and image in (there["Id"], sign_in_tag("mine")), f"SBX-57: {name} of {image}"
    asked.close()
    service.ask()
    assert until(lambda: len(service.made()) == 2, 30) and len(service.builds()) == 1, "SBX-58: built again though there is an image"


def test_SBX_58_a_build_that_fails_starts_no_container_and_its_last_20_lines_are_the_answer(service):
    """SBX-58: the build prints 30 lines and fails: no container; the kind `failed`, with the last 20 lines and none before them."""
    service.on_build('for i in $(seq 101 130); do echo "line $i"; done\nexit 1\n')
    error = service.ask().error()
    lines = [ln.strip() for ln in error["message"].splitlines() if ln.strip().startswith("line ")]
    assert error["kind"] == "failed" and lines == [f"line {i}" for i in range(111, 131)], f"SBX-58: {error}"
    assert service.made() == []


def test_SBX_58_INST_32_two_first_sign_ins_build_one_after_the_other(service, tmp_path):
    """SBX-58, INST-32: two agents' first sign-ins at once: two builds, never both at a time."""
    log, go = tmp_path / "log", tmp_path / "go"
    service.on_build(f'echo begin >>"{log}"\nfor i in $(seq 600); do [ -e "{go}" ] && break; sleep 0.1; done\necho end >>"{log}"\n')
    first, second = service.ask().there(), service.ask(who="agent:other")
    try:
        assert until(lambda: log.exists(), 30), f"SBX-58: nothing is built: {first.said}"
        time.sleep(2)  # the other's would have begun by now, were it not to wait: one that is only slow passes, none that waits fails
    finally:
        go.touch()
    assert until(lambda: len(service.made()) == 2, 60), f"SBX-58: {first.said}, {second.said}"
    assert log.read_text().split() == ["begin", "end"] * 2, f"INST-32: {log.read_text().split()}"
    assert {b["tag"] for b in service.builds()} == {sign_in_tag("mine"), sign_in_tag("other")}


# --- SBX-57: which image ---------------------------------------------------------------------------------------------------------------------------------------------

def test_SBX_57_the_newest_image_of_a_session_of_the_agent_comes_before_one_of_a_sign_in(service):
    """SBX-57: of the agent's images the newest that was built for a session is taken, whatever the order they are listed in; not another agent's that is newer, nor a sign-in's own that is newer; with none of a session, the sign-in's own; nothing is built."""
    old, new = a_sessions(1, "p", created="2026-12-01T00:00:00Z"), a_sessions(2, "q", created="2026-12-20T00:00:00Z")
    others, own = a_sessions(3, "p", agent="other", created="2026-12-25T00:00:00Z"), an_image(4, sign_in_tag("mine"), "mine", "2026-12-26T00:00:00Z")
    for them, wanted in (([old, new, others, own], new), ([own, others, new, old], new), ([others, own], own)):
        service.images(*them)
        had = len(service.made())
        asked = service.ask(word="status", build=False, data=b"{}").there()
        assert until(lambda: len(service.made()) > had, 30), f"SBX-57: no container: {asked.said}"  # noqa: B023
        assert service.made()[-1][1] in (wanted["Id"], *wanted["RepoTags"]), f"SBX-57: {service.made()[-1]}, not {wanted['RepoTags']}"
        asked.close()
    assert service.builds() == []
