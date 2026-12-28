"""The orchestrator driver in a container of the stack (step 5.8 of stage 5; REQUIREMENTS.md › Plugins › orchestrator › The orchestrator driver: ORC-76, ORC-296, ORC-297, ORC-301; › Services › The services' containers: STK-04, STK-11, STK-30; › Installation and running: INST-26, INST-54; SECURITY.md: SEC-110, SEC-124, SEC-129,
INST-93, INST-95), on a host of the test's own with a real Docker (stack_host.py, stack_runs.py), without the web driver: neither needs the other. What the driver does with a request, each case of it, as a process of the test's: drivers/orchestrator/tests/acceptance; that it is no user unit: test_services_install.py."""
import json
import shlex

import pytest

from acceptance import stack_host
from acceptance.services import PORTS
from acceptance.stack_stub import DRIVERS_IMAGE
from acceptance.stack_host import INSIDE, NAME, STATE, UID, Up, confined, images
from real.acceptance.stack.stack_runs import CODER, LEAD, Runs, container, lay_out, names, roles, secret_of
from real.acceptance.stack.web_stack import DRIVER, listening, mounts, published

LINES = "sudo journalctl -t claude-sandbox-orchestrator"  # ORC-296, ORC-297
ENVIRONMENT = f"{INSIDE}/.config/claude-sandbox/environment"
# A tool of the orchestrator's, asked as its agent's container asks it (ORC-216, ORC-56): with the token that is mounted there, over the wire of the service interface; by the client half of the host image, in that container's place on its networks.
TOOL = r"""
import json, sys
sys.path.insert(0, "/opt/claude-sandbox/src")
from interfaces.service.host.client import Client, Error
token, tool, args = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
try:
    print(json.dumps({"ok": Client("delegation", token).call(tool, **args)}))
except Error as e:
    print(json.dumps({"kind": e.kind, "message": e.message}))
"""


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = stack_host.Host()
    try:
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        lay_out(h)
        roles(h)
        h.installed = h.install("--env", "MY_SECRET", env={"MY_SECRET": "of-nina-alone"})
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    yield Up(host)


@pytest.fixture
def runs(host):
    r = Runs(host)
    yield r
    r.end()


def ready(host) -> bool:
    c = host.ask("stack.status").get("result", {}).get("containers", {}).get("orchestrator", {})
    return bool(c.get("running") and c.get("ready"))


def asks(host, lead, tool: str, **args) -> dict:
    token = secret_of(host, lead.agent)["token"].strip()
    env = dict(e.split("=", 1) for e in container(host, lead.agent)["Config"]["Env"])
    given = ["docker", "run", "--rm", "-i", "--network", f"container:{lead.agent}", "-e", f"CLAUDE_SANDBOX_SERVICES={env['CLAUDE_SANDBOX_SERVICES']}", "claude-sandbox-runs", "/opt/venv/bin/python", "-", token, tool, json.dumps(args)]
    return json.loads(host.sh(shlex.join(given), input=TOOL))


def test_STK_30_ORC_76_it_is_one_container_of_the_drivers_image_ready_beside_the_services(stack):
    """STK-43, STK-30, ORC-76, STK-06: one container, `orchestrator`, of the project claude-sandbox, from the drivers' image; `stack.status` says that it runs and is ready; it publishes nothing and listens nowhere; no process of its is on the host itself, and NAME has no unit of its."""
    assert ready(stack), f"STK-06: {stack.ask('stack.status')}"
    assert container(stack, DRIVER)["Image"] == images(stack)[DRIVERS_IMAGE], "STK-30, STK-43: another image"
    assert len([n for n in names(stack) if "orchestrator" in n]) == 1 and published(stack, DRIVER) == {} and listening(stack, DRIVER) == [], f"ORC-76, STK-10: {names(stack)} {listening(stack, DRIVER)}"
    assert not stack.sh("systemctl --user list-unit-files --no-legend 'claude-sandbox*'; true", user=NAME).strip(), "ORC-76: a user unit"
    inner = {pid for c in names(stack) for pid in stack.run(f"docker top {shlex.quote(c)} -eo pid").said.split()[1:]}
    there = [ln for ln in stack.sh("ps -eo pid,args --no-headers").splitlines() if "drivers/orchestrator" in ln and ln.split()[0] not in inner and "ps -eo" not in ln]
    assert not there, f"STK-30: on the host itself: {there}"


def test_SEC_110_SEC_124_ORC_301_it_has_the_drivers_token_and_the_environment_file_and_no_more(stack):
    """SEC-110, SEC-124, SEC-129, ORC-301, INST-93, INST-95: the container is NAME's with nothing to gain and writes to /tmp alone; mounted are the driver's token and the environment file, 0400, with the variable that `--env` named; neither is in its definition. Its process goes by that file."""
    confined(stack, DRIVER, [])
    assert mounts(stack, DRIVER) == {f"{STATE}/driver.token": False, ENVIRONMENT: False}, f"STK-14: {mounts(stack, DRIVER)}"
    assert stack.docker("exec", DRIVER, "stat", "-c", "%a %u", ENVIRONMENT).split() == ["400", str(UID)], "INST-93"
    definition = json.dumps(container(stack, DRIVER))
    assert "of-nina-alone" in stack.docker("exec", DRIVER, "cat", ENVIRONMENT) and "of-nina-alone" not in definition and "MY_SECRET" not in definition, "INST-95"


def test_ORC_76_ORC_297_an_orchestrators_tools_are_done_by_it_and_fail_naming_it_where_it_is_gone(stack, runs):
    """ORC-76, ORC-295, ORC-296, ORC-297: a run that orchestrates starts; its `start_session` starts a session of a project, which `list_sessions` has; with the driver's container stopped, a tool fails with the kind `failed` and names the command that shows its lines, and a new such run is refused, naming that and ./install.sh, before a container of its agent's is
    there; brought up again, the first run's tools work as before."""
    lead = runs.group(LEAD).up()
    started = asks(stack, lead, "start_session", project="p", role=CODER, task="nothing")
    assert "ok" in started, f"ORC-76: {started}\n{stack.run(f'docker logs --tail 20 {DRIVER}').said}"
    run = started["ok"]["run_id"]
    try:
        assert run in json.dumps(asks(stack, lead, "list_sessions")), "ORC-76"
        stack.docker("stop", DRIVER)
        said = asks(stack, lead, "list_sessions")
        assert said.get("kind") == "failed" and LINES in said["message"], f"ORC-297: {said}"
        new = runs.group(LEAD)
        assert stack.until(lambda: new.get()["exit"] is not None, 120), f"ORC-296: a run without a driver goes on: {new.get()}"
        assert LINES in new.said() and "./install.sh" in new.said() and new.agent not in names(stack), f"ORC-296: {new.said()[-2000:]}"
        assert "result" in stack.ask("stack.up") and stack.until(lambda: ready(stack), 60), "the check itself: it is not up again"
        again = asks(stack, lead, "list_sessions")
        assert run in json.dumps(again.get("ok")), f"ORC-300: {again}"
    finally:
        stack.ask("stack.up")
        for s in runs.sessions().values():
            if s["run_id"] == run:
                runs.ask("stop", args=[s["id"]])
                stack.until(lambda: runs.ask("get", args=[s["id"]])["ok"]["exit"] is not None, 90)  # noqa: B023
                runs.ask("remove", args=[s["id"]])


def test_STK_04_STK_11_it_starts_again_after_a_crash_and_its_lines_are_in_the_journal(stack):
    """STK-04, STK-11: its process is killed: Docker starts the container again, without anybody asking, and it is connected again; its lines are in the journal under claude-sandbox-orchestrator."""
    since = container(stack, DRIVER)["State"]["StartedAt"]
    stack.sh(f"kill -9 {container(stack, DRIVER)['State']['Pid']}")
    assert stack.until(lambda: container(stack, DRIVER)["State"]["StartedAt"] != since and ready(stack), 90), f"STK-04: {container(stack, DRIVER)['State']}"
    assert stack.until(lambda: stack.sh("journalctl --no-pager -o cat -t claude-sandbox-orchestrator").strip(), 30), "STK-11: no line of its is in the journal"


def test_INST_26_INST_54_skipped_it_is_not_there_until_a_run_that_does_not_skip_it(stack):
    """INST-26, INST-54, STK-28: `--skip orchestrator`: its container is gone and no other is made anew; `stack.up` and root's unit bring none up; the next run without it does."""
    before = stack.ids()
    try:
        done = stack.install("--skip", "orchestrator", "--env", "MY_SECRET", env={"MY_SECRET": "of-nina-alone"})
        assert done.status == 0, done.said[-2500:]
        for how in (lambda: None, lambda: stack.ask("stack.up"), lambda: stack.sh("systemctl restart claude-sandbox-stack.service")):
            how()
            assert stack.ids() == {n: i for n, i in before.items() if n != "orchestrator"} and set(PORTS) <= set(stack.ids()), f"INST-54: {sorted(stack.ids())}"
    finally:
        done = stack.install("--env", "MY_SECRET", env={"MY_SECRET": "of-nina-alone"})
    assert done.status == 0 and stack.until(lambda: ready(stack), 60), done.said[-2000:]
