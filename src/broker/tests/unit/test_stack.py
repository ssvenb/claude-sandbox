"""src/broker/stack.py: root's part of the services' stack, with Docker stood in for (`docker`: a program that says what the test does and notes how it was
started) and this user in root's place. What it does on a real Docker, as root: tests/acceptance/test_stack.py."""
import json
import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import mounts  # noqa: E402
import sandbox_api as api  # noqa: E402
import stack  # noqa: E402

ME = os.getuid()
TEMPLATE = Path(stack.__file__).with_name("compose.yml").read_text()

DOCKER = r'''#!%s
import json, os, sys
here = os.path.dirname(os.path.abspath(__file__))
with open(here + "/calls", "a") as f:
    f.write(json.dumps([sys.argv[1:], dict(os.environ), os.getcwd()]) + "\n")
words = sys.argv[1:]
there = json.load(open(here + "/containers"))
if words[0] == "ps":  # the containers there are: those that run, or with --all each; by a label
    wanted = [w[len("label="):].split("=", 1) for w in words if w.startswith("label=")]
    print("\n".join(c["Id"] for c in there if ("--all" in words or c["State"]["Running"]) and all(c["Config"]["Labels"].get(k) == v for k, v in wanted)))
    sys.exit(0)
if words[0] == "volume":  # one alone, which stays once it is made
    os.makedirs(here + "/../volume/_data", exist_ok=True)
    print(here + "/../volume/_data" if words[1] == "inspect" else words[-1])
    sys.exit(0)
if words[0] in ("inspect", "rm", "stop"):
    ids = [w for w in words[1:] if not w.startswith("-") and w != "container"]
    for cid in ids:
        if cid not in [c["Id"] for c in there]:
            sys.exit(f"Error response from daemon: No such container: {cid}")
        if cid.startswith("stuck") and words[0] == "rm":
            sys.exit("Error response from daemon: device or resource busy")
    if words[0] == "inspect":
        print(json.dumps([c for c in there if c["Id"] in ids]))
    else:
        left = [c for c in there if words[0] == "stop" or c["Id"] not in ids]
        for c in left:
            c["State"]["Running"] = c["State"]["Running"] and c["Id"] not in ids
        json.dump(left, open(here + "/containers", "w"))
    sys.exit(0)
said = json.load(open(here + "/says"))
for key, (status, out, err) in said.items():
    if key in words:
        sys.stdout.write(out); sys.stderr.write(err); sys.exit(status)
''' % sys.executable


class World:
    """The user's home, the stack's volume and root's file; `.says[word]` (status, stdout, stderr) of a docker command with that word; `.config` what Compose reads in the file."""

    def __init__(self, tmp):
        self.tmp, self.home, self.docker = tmp, tmp / "home", tmp / "bin/docker"
        self.state, self.volume = self.home / ".local/state/claude-sandbox", tmp / "volume/_data"
        self.state.mkdir(parents=True)
        (self.state / "service.key").write_text("key")
        self.environment = self.home / ".config/claude-sandbox/environment"
        self.environment.parent.mkdir(parents=True)
        self.environment.write_text("PATH=/x\n")
        self.file = tmp / "etc/claude-sandbox/compose.yml"
        self.file.parent.mkdir(parents=True, mode=0o755)
        self.file.write_text("x-claude-sandbox-version: 7\n")
        self.file.chmod(0o644)
        for folder in (tmp, tmp / "etc", self.file.parent):
            folder.chmod(0o755)
        self.docker.parent.mkdir()
        self.docker.write_text(DOCKER)
        self.docker.chmod(0o755)
        self.config = {"services": {"agent": self.service("agent", 17811), "poll": self.service(None, 17816)}}
        self.taken = set()  # the ports another program listens at
        self.says, self.containers = {}, []

    def service(self, own, port):
        def bind(name, target, **more):
            return {"type": "bind", "source": f"{stack.STAGE}/{name}", "target": f"{self.home}/{target}", **more}
        return {"user": f"{ME}:{os.getgid()}", "environment": {"HOME": str(self.home)}, "ports": [{"host_ip": "127.0.0.1", "published": str(port)}],
                "volumes": [bind("service.key", ".local/state/claude-sandbox/service.key", read_only=True), bind("environment", stack.ENVIRONMENT, read_only=True),
                            *([bind(own, f".local/state/claude-sandbox/{own}")] if own else [])]}

    def stack(self, uid=ME, **how):
        (self.docker.parent / "says").write_text(json.dumps({
            "version": (0, "28.0.4\n", ""), **self.says, "config": (0, json.dumps(self.config).replace("$", "$$"), "")}))
        (self.docker.parent / "containers").write_text(json.dumps(self.containers))
        return stack.Stack(uid, **{"file": str(self.file), "stage": str(self.tmp / "stage"), "docker": str(self.docker), "owner": ME, "top": str(self.tmp), "binding": False, **how})

    def there(self) -> list:
        """The containers there are after what was done, by name."""
        return [c["Name"][1:] for c in json.loads((self.docker.parent / "containers").read_text())]

    def calls(self, word="up"):
        """(arguments, environment, directory) of each docker command with that word."""
        file = self.docker.parent / "calls"
        return [c for line in (file.read_text().splitlines() if file.exists() else []) if word in (c := json.loads(line))[0]]


def container(name, running=True, cid=None, **labels):
    """A container as Docker gives it, with Compose's labels: the service's own of that name, unless they are given otherwise (None: without it)."""
    service, _, number = name.removeprefix("claude-sandbox-").rpartition("-")
    its = {"project": "claude-sandbox", "service": service, "container-number": number, "oneoff": "False", "config-hash": "0f", **{k.replace("_", "-"): v for k, v in labels.items()}}
    return {"Id": cid or f"id-of-{name}", "Name": f"/{name}", "Image": "sha256:1", "State": {"Running": running, "StartedAt": "2026-12-25T10:00:00Z"},
            "Config": {"Labels": {f"com.docker.compose.{k}": v for k, v in its.items() if v is not None}}}


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = World(tmp_path)
    monkeypatch.setattr(stack, "in_use", lambda port: port in world.taken)  # whatever this machine has at them
    return world


def refused(fn, kind=api.Refused) -> str:
    with pytest.raises(kind) as e:
        fn()
    return str(e.value)


# --- the file -----------------------------------------------------------------------------------------

def test_STK_02_the_file_is_the_users_from_the_template_whatever_their_home_is_called():
    import yaml
    odd = '/home/a $HOME "b" \\ {c}: #d'
    found = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", odd, "10.77.0.0/16"))
    agent = found["services"]["agent"]
    assert agent["user"] == "1234:1235" and agent["environment"]["HOME"].replace("$$", "$") == odd and "@" not in json.dumps(found)
    assert [v["target"].replace("$$", "$") for v in agent["volumes"]][-1] == f"{odd}/.local/state/claude-sandbox/agent"
    assert found["networks"]["services"]["ipam"]["config"] == [{"subnet": "10.77.255.240/28"}] and found["x-claude-sandbox-version"] >= 1


@pytest.mark.parametrize("uid, home", [("0", "/root"), ("1000", "home/x"), ("1000", "/home/x\nservices: {}")])
def test_STK_02_no_file_is_made_for_root_or_for_a_home_that_is_no_path(uid, home):
    refused(lambda: stack.render(TEMPLATE, uid, "1000", home, "10.77.0.0/16"))


@pytest.mark.parametrize("wrong, said", [("a link", "is a link"), ("its group's to write", "can be written by others"), ("others' to write", "can be written by others"),
                                         ("its directory others' to write", "can be written by others"), ("in a linked directory", "is a link"), ("none", "there is no compose file"), ("a fifo", "is a link, or not what")])
def test_SEC_108_a_file_that_is_not_roots_alone_is_refused_before_docker_is_asked(world, wrong, said):
    if wrong == "a link":
        world.file.rename(world.tmp / "real.yml")
        world.file.symlink_to(world.tmp / "real.yml")
    elif wrong == "in a linked directory":
        world.file.parent.rename(world.tmp / "real")
        world.file.parent.symlink_to(world.tmp / "real")
    elif wrong in ("none", "a fifo"):
        world.file.unlink()
        if wrong == "a fifo":
            os.mkfifo(world.file, 0o644)
    else:
        (world.file.parent if "directory" in wrong else world.file).chmod(0o757 if "directory" in wrong else 0o664 if "group" in wrong else 0o646)
    for op in (lambda s: s.up(), lambda s: s.restart("agent"), lambda s: s.status()):
        assert said in refused(lambda: op(world.stack()))
    assert not (world.docker.parent / "calls").exists()


def test_SEC_108_a_file_that_is_not_roots_is_refused(world):
    assert "can be written by others than root" in refused(world.stack(owner=ME + 1, top=str(world.tmp)).status)


def test_SEC_108_another_users_stack_is_refused(world):
    assert "another user's" in refused(world.stack(uid=ME + 1).up)
    world.config["services"]["poll"]["user"] = "0:0"
    assert "no ordinary user" in refused(world.stack().up)
    assert world.calls() == []


# --- up, restart, status ---------------------------------------------------------------------------------

def test_STK_08_up_is_composes_with_roots_file_and_nothing_of_the_callers(world, monkeypatch):
    for name in ("COMPOSE_FILE", "DOCKER_HOST", "COMPOSE_PROJECT_NAME", "CLAUDE_SANDBOX_LOG"):
        monkeypatch.setenv(name, "planted")
    world.stack().up()
    [(argv, env, cwd)] = world.calls()
    assert argv == ["compose", "--project-name", "claude-sandbox", "--project-directory", str(world.file.parent), "--file", str(world.file),
                    "up", "--detach", "--no-build", "--pull", "never", "--remove-orphans"]
    assert set(env) - {"LC_CTYPE"} == {"PATH", "HOME", "LANG", "DOCKER_CLI_HINTS", "CLAUDE_SANDBOX_LOG", "CLAUDE_SANDBOX_MOUNTED_AGENT", "CLAUDE_SANDBOX_MOUNTED_POLL"} and env["CLAUDE_SANDBOX_LOG"] == "" and cwd == "/"


@pytest.mark.parametrize("text, level", [("CLAUDE_SANDBOX_LOG=debug\n", "debug"), ("CLAUDE_SANDBOX_LOG=$(evil)\n", ""), ("CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=x\n", ""),
                                         ("X=CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=debug more\n", "")])
def test_SVC_07_of_the_users_environment_file_the_word_debug_alone_reaches_compose(world, text, level):
    world.environment.write_text(text)
    world.stack().up()
    assert world.calls()[0][1]["CLAUDE_SANDBOX_LOG"] == level


def test_STK_08_restart_is_of_one_service_of_the_file(world):
    world.stack().restart("poll")
    assert world.calls()[0][0][-7:] == ["--detach", "--no-build", "--pull", "never", "--no-deps", "--force-recreate", "poll"]
    assert "no service 'sandbox' (it has: agent, poll)" in refused(lambda: world.stack().restart("sandbox")) and len(world.calls()) == 1


def test_STK_08_status_says_of_each_service_what_docker_does(world):
    world.containers = [container("claude-sandbox-agent-1")]
    assert world.stack().status() == {"template": 7, "docker": "28.0.4", "services": {
        "agent": {"running": True, "since": "2026-12-25T10:00:00Z", "image": "sha256:1"}, "poll": {"running": False, "since": None, "image": None}}}


def test_STK_17_a_port_that_is_taken_is_named_before_anything_is_changed(world):
    world.taken = {17816}
    said = refused(world.stack().up, api.DockerFailed)
    assert "port 17816 of 127.0.0.1, the poll service's, is taken" in said and world.calls() == []
    world.containers = [container("claude-sandbox-poll-1")]
    world.stack().up()  # it is its own container that has it


def test_STK_17_a_port_is_in_use_while_a_program_listens_at_it():
    with socket.create_server(("127.0.0.1", 0)) as s:
        assert stack.in_use(s.getsockname()[1])


# --- whose a container is (SEC-121) -------------------------------------------------------------------------

# What has the project's label and is none of the stack's. Measured with Compose 5.8.1: beside the first two it leaves the agent service's own container made and not started, with status 0; at the next two `up` fails for good.
STRANGERS = {"another number than its name's": container("claude-sandbox-agent-2", container_number="1"), "number 0": container("claude-sandbox-agent-0"), "number 0 in its label alone": container("claude-sandbox-agent-2", container_number="0"),
             "number 00": container("claude-sandbox-agent-00"), "a zero in front": container("claude-sandbox-agent-01"),
             "a one-off under a service's name": container("claude-sandbox-agent-1", oneoff="True"), "without a hash": container("claude-sandbox-agent-1", config_hash=None),
             "another name": container("mine", service="agent", container_number="1"), "another service's name": container("claude-sandbox-poll-1", service="agent"),
             "half made": container("0123456789ab_claude-sandbox-agent-1", service="agent"), "the project's label alone": container("claude-sandbox-agent-1", service=None, container_number=None, oneoff=None, config_hash=None),
             "a name with a letter more": container("claude-sandbox-agent-1x", service="agent", container_number="1"), "no number": container("claude-sandbox-agent-", container_number="")}


@pytest.mark.parametrize("which", STRANGERS)
@pytest.mark.parametrize("running", [True, False])
def test_SEC_121_what_has_the_projects_label_alone_is_removed_before_compose_is_asked_and_never_counted(world, which, running):
    stranger = {**STRANGERS[which], "Id": "stranger", "State": {**STRANGERS[which]["State"], "Running": running}}
    own = [container(f"claude-sandbox-{n}-1") for n in ("agent", "poll") if f"/claude-sandbox-{n}-1" != stranger["Name"]]
    others = [container("widget-agent-1", project="widget"), container("claude-sandbox-agent-3", project=None)]
    world.containers = [stranger, *own, *others]
    assert {n: s["running"] for n, s in world.stack().status()["services"].items()} == {n: f"/claude-sandbox-{n}-1" != stranger["Name"] for n in ("agent", "poll")}
    assert world.calls("rm") == [], "it is asked about, and nothing is changed"
    for op in (lambda s: s.up(), lambda s: s.restart("poll")):
        op(world.stack())
        assert world.there() == [c["Name"][1:] for c in (*own, *others)]
    done = [c[0][0] if c[0][0] != "compose" else c[0][-1] if "config" not in c[0] else "" for c in world.calls("rm") + world.calls("up")]
    assert done == ["rm", "rm", "--remove-orphans", "poll"] and [c[0] for c in world.calls("rm")] == [["rm", "--force", "stranger"]] * 2
    every = [json.loads(line)[0] for line in (world.docker.parent / "calls").read_text().splitlines()]
    assert every.index(["rm", "--force", "stranger"]) < next(n for n, c in enumerate(every) if "up" in c)


def test_SEC_121_of_two_that_pass_for_one_services_the_first_stays(world):
    """A service has one container: as Compose is to make it anew, a second that is as the new file has it already would stay in its place."""
    world.containers = [container("claude-sandbox-agent-10"), container("claude-sandbox-agent-2"), container("claude-sandbox-agent-1", running=False)]
    assert world.stack().status()["services"]["agent"]["running"] is False
    world.stack().up()
    assert world.there() == ["claude-sandbox-agent-1"]


def test_SEC_121_one_that_cannot_be_removed_stops_it_before_compose_changes_anything(world, monkeypatch):
    monkeypatch.setattr(stack.time, "sleep", lambda s: None)
    world.containers = [container("mine", cid="stuck1"), container("claude-sandbox-poll-1")]
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        said = refused(lambda: op(world.stack()), api.DockerFailed)
        assert "the container mine, which has the label of the services' stack, could not be removed: Error response" in said
    assert world.calls() == [] and "claude-sandbox-poll-1" in world.there()


def test_a_container_that_goes_while_it_is_looked_at_fails_nothing(world, monkeypatch):
    """A one-off's, say: Docker lists it, and has none of that id a moment later."""
    world.containers = [container("claude-sandbox-agent-1"), container("mine")]
    s, real = world.stack(), stack.Stack.run

    def run(self, argv, *more):
        if argv[0] == "inspect" and "id-of-mine" in argv:
            real(self, ["rm", "--force", "id-of-mine"])
        return real(self, argv, *more)
    monkeypatch.setattr(stack.Stack, "run", run)
    assert s.status()["services"]["agent"]["running"] is True


# --- Docker's restart (INST-15, INST-151) ----------------------------------------------------------------------

@pytest.fixture
def unit(world, monkeypatch):
    """Root's unit: `.did`, each (what systemctl was asked, the containers there then); `.fails` why it does not."""
    class Unit:
        did, fails = [], ""

        def __call__(self, what):
            self.did.append((what, world.there()))
            return self.fails
    unit = Unit()
    unit.did = []
    monkeypatch.setattr(stack.Stack, "systemctl", staticmethod(unit))
    return unit


OWN = [container("claude-sandbox-agent-1"), container("claude-sandbox-poll-1", running=False)]


def test_INST_151_the_services_make_way_and_are_brought_back_by_roots_unit(world, unit):
    """Each told to end and removed, its unit stopped first, so that Docker's coming back brings none up; what has the project's label and has ended goes too, since the package counts it; somebody's that has ended stays."""
    world.containers = [*OWN, container("mine", running=False), container("somebodys", running=False, project=None)]
    names = [c["Name"][1:] for c in world.containers]
    s = world.stack()
    assert s.make_way() is True and world.there() == ["somebodys"]
    assert unit.did == [("stop", names)] and len(world.calls("stop")) == 1
    s.back()
    assert unit.did[1:] == [("start", ["somebodys"])]
    s.back()
    assert len(unit.did) == 2, "once"


@pytest.mark.parametrize("other", [container("sandbox-0a1b2c", project=None), STRANGERS["another name"]], ids=["a run's", "one with the project's label alone"])
def test_INST_15_beside_any_other_container_that_runs_nothing_is_touched(world, unit, other):
    world.containers = [*OWN, other]
    s = world.stack()
    assert s.make_way() is False
    s.back()
    assert unit.did == [] and len(world.there()) == 3 and world.calls("rm") + world.calls("stop") == []


def test_INST_15_one_that_was_started_while_the_services_made_way_holds_it_back_and_they_are_brought_back(world, unit, monkeypatch):
    world.containers = OWN
    s, real = world.stack(), stack.Stack.rid

    def rid(self, listed):
        real(self, listed)
        (world.docker.parent / "containers").write_text(json.dumps([container("sandbox-0a1b2c", project=None)]))
    monkeypatch.setattr(stack.Stack, "rid", rid)
    assert s.make_way() is False
    s.back()
    assert [what for what, _ in unit.did] == ["stop", "start"]


def test_INST_151_what_did_not_come_back_is_brought_back_by_the_next_run(world, unit):
    """Docker down after its restart, or a run that was ended: the note of it outlives the process."""
    world.containers = OWN
    assert world.stack().make_way() is True
    unit.fails = "Job for claude-sandbox-stack.service failed."
    world.containers = []
    assert unit.fails in refused(world.stack().back, api.DockerFailed)
    unit.fails = ""
    world.stack().back()
    assert [what for what, _ in unit.did] == ["stop", "start", "start"]


def test_INST_151_the_note_is_made_before_the_first_is_ended(world, unit, monkeypatch):
    monkeypatch.setattr(stack.time, "sleep", lambda s: None)
    world.containers = [container("claude-sandbox-agent-1", cid="stuck1")]
    refused(world.stack().make_way, api.DockerFailed)
    world.stack().back()
    assert [what for what, _ in unit.did] == ["stop", "start"]


def test_INST_150_INST_154_a_docker_that_somebody_stopped_is_not_started_for_the_services_and_the_next_run_brings_them_back(world, unit, monkeypatch):
    """Regression: root's unit needs Docker, so to start the one was to start the other."""
    world.containers = OWN
    assert world.stack().make_way() is True
    monkeypatch.setattr(stack.Stack, "stopped", staticmethod(lambda: True))
    assert "somebody stopped it" in refused(world.stack().back, api.DockerFailed)
    assert [what for what, _ in unit.did] == ["stop"]
    monkeypatch.setattr(stack.Stack, "stopped", staticmethod(lambda: False))
    world.stack().back()
    assert [what for what, _ in unit.did] == ["stop", "start"]


@pytest.mark.parametrize("state, stopped", [("inactive", True), ("failed", False), ("active", False), ("activating", False), (None, False)])
def test_INST_150_somebody_stopped_a_docker_that_is_down_without_having_failed(tmp_path, monkeypatch, state, stopped):
    if state:
        (tmp_path / "systemctl").write_text(f'#!/bin/sh\n[ "$*" = "show -p ActiveState --value docker.service" ] && echo {state}\n')
        (tmp_path / "systemctl").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:/bin" if state else str(tmp_path))
    assert stack.Stack.stopped() is stopped


def test_INST_150_a_docker_that_does_not_run_has_no_container_that_holds_back(world, unit):
    world.says["version"] = (1, "", "Cannot connect to the Docker daemon")
    assert world.stack().make_way() is True and unit.did == []


def test_INST_15_with_no_container_at_all_the_look_at_them_is_the_last_thing_asked(world, unit):
    assert world.stack().make_way() is True and unit.did == []
    assert [json.loads(line)[0][0] for line in (world.docker.parent / "calls").read_text().splitlines()][-1] == "ps"


def test_what_the_programs_words_do(world, monkeypatch):
    """make-way's answer is its exit status; what goes wrong is said, with status 1, so that nothing is restarted."""
    for answer, status in ((True, 0), (False, 1), (api.DockerFailed("no"), "claude-sandbox's stack: no")):
        def make_way(self, answer=answer):
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(stack.Stack, "make_way", make_way)
        with pytest.raises(SystemExit) as e:
            stack.main(["make-way"])
        assert e.value.code == status


@pytest.mark.parametrize("err, said", [
    ("Error response from daemon: driver failed: failed to bind host port 127.0.0.1:{port}/tcp: address already in use", "port {port} of 127.0.0.1, the agent service's, is taken"),
    ("Error response from daemon: Bind for 127.0.0.1:{port} failed: port is already allocated", "port {port} of 127.0.0.1, the agent service's, is taken"),
    ("Error response from daemon: No such image: claude-sandbox-host:latest", "there is no host image yet: ./install.sh"), ("a\nb\nc\nd\ne\nf", "b\nc\nd\ne\nf")])
def test_what_compose_fails_with_is_said_in_words(world, err, said):
    port = world.config["services"]["agent"]["ports"][0]["published"]
    world.says["up"] = (1, "", err.format(port=port))
    assert refused(world.stack().up, api.DockerFailed).startswith(said.format(port=port))


# --- the mounts (SEC-109) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("path", [".local/state/claude-sandbox/service.key", ".local/state", ".config/claude-sandbox/environment"])
def test_SEC_109_a_link_in_a_mounts_place_or_on_the_way_stops_it_naming_the_path(world, path):
    there = world.home / path
    there.rename(there.with_name("aside"))
    there.symlink_to(there.with_name("aside"))
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        assert str(there) in refused(lambda: op(world.stack()))
    assert world.calls() == []


def test_SEC_109_what_is_missing_or_no_file_or_directory_or_mounted_elsewhere_stops_it(world):
    key = world.state / "service.key"
    key.unlink()
    assert str(key) in refused(world.stack().up)
    os.mkfifo(key)
    assert str(key) in refused(world.stack().up)
    key.unlink()
    key.write_text("k")
    world.config["services"]["poll"]["volumes"][0]["source"] = "/etc/passwd"
    assert "/etc/passwd, which is not under" in refused(world.stack().up)
    assert "not yours" in refused(lambda: world.stack().mount(world.config, ME + 1, ["agent"]))


# --- the stack's volume (STK-21, STK-22, SEC-128) -----------------------------------------------------------

def test_STK_21_the_volume_is_made_where_it_is_missing_with_its_owners_label_and_is_never_named_to_compose(world):
    world.stack().up()
    world.stack().restart("agent")
    every = [json.loads(line)[0] for line in (world.docker.parent / "calls").read_text().splitlines()]
    made = ["volume", "create", "--label", f"claude-sandbox.owner={ME}", f"claude-sandbox-{ME}"]
    assert [c for c in every if c[0] == "volume"] == [made, ["volume", "inspect", "--format", "{{.Mountpoint}}", f"claude-sandbox-{ME}"]] * 2
    assert not [c for c in every if c[0] == "compose" and f"claude-sandbox-{ME}" in " ".join(c)]
    assert world.volume.stat().st_mode & 0o777 == 0o700


def test_STK_21_SVC_10_a_directory_of_a_services_is_made_in_the_volume_the_users_alone_and_one_there_is_kept(world, mounted):
    (world.state / "agent").mkdir()
    (world.state / "agent/of-the-home").touch()
    old = os.umask(0o002)
    try:
        world.stack(binding=True).up()
    finally:
        os.umask(old)
    made = {str(p.relative_to(world.volume)): (p.stat().st_mode & 0o777, p.stat().st_uid) for p in world.volume.rglob("*")}
    assert made == {"state": (0o700, ME), "state/agent": (0o700, ME)}
    assert mounted[f"{world.tmp}/stage/agent"].st_ino == (world.volume / "state/agent").stat().st_ino
    (world.volume / "state/agent/kept").touch()
    (world.volume / "state/agent").chmod(0o750)
    world.stack().up()
    assert (world.volume / "state/agent/kept").exists() and (world.volume / "state/agent").stat().st_mode & 0o777 == 0o750


@pytest.mark.parametrize("which", ["state/agent", "state"])
def test_SEC_128_a_link_in_the_volume_stops_it_naming_the_directory_and_nothing_is_made_through_it(world, which):
    """The user's containers write in some of what is above a service's directory."""
    world.stack().up()
    before, elsewhere = len(world.calls()), world.tmp / "elsewhere"
    elsewhere.mkdir()
    (world.volume / which).rename(world.tmp / "aside")
    (world.volume / which).symlink_to(elsewhere)
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        assert f"{which.rpartition('/')[2]} is a link" in refused(lambda: op(world.stack()))
    assert len(world.calls()) == before and not list(elsewhere.iterdir())


def test_a_directory_that_a_program_of_roots_cut_short_left_as_roots_is_the_users_the_next_time(world, monkeypatch):
    given = []
    monkeypatch.setattr(mounts.os, "fchown", lambda fd, uid, gid: given.append((os.path.basename(os.readlink(f"/proc/self/fd/{fd}")), uid, gid)))
    world.volume.mkdir(parents=True)
    os.close(mounts.make(str(world.volume), "state/agent", ME, 7))
    assert given == []
    os.close(mounts.make(str(world.volume), "state/agent", ME + 1, 7))
    assert given == [("state", ME + 1, 7), ("agent", ME + 1, 7)]


def test_SEC_128_nothing_of_the_home_is_mounted_to_be_written_to(world):
    world.config["services"]["agent"]["volumes"][-1]["target"] = f"{world.home}/.ssh"
    (world.home / ".ssh").mkdir()
    assert f"{world.home}/.ssh to be written to, which is no place of the stack's volume" in refused(world.stack().up)


@pytest.fixture
def broker_dir(world):
    """The directory of the broker's socket, which the agent service has mounted here."""
    folder = world.tmp / "run/claude-sandbox"
    folder.mkdir(parents=True)
    for one in (folder.parent, folder):
        one.chmod(0o755)
    world.config["services"]["agent"]["volumes"].append({"type": "bind", "source": str(folder), "target": str(folder), "read_only": True})
    return folder


@pytest.mark.parametrize("wrong", ["its group's to write", "others' to write", "above it others' to write", "a link", "a link above it", "a file", "gone"])
def test_SEC_109_SEC_111_a_directory_of_the_brokers_socket_that_is_not_roots_alone_stops_what_has_it_mounted(world, broker_dir, wrong):
    s = lambda: world.stack(broker=str(broker_dir))  # noqa: E731
    s().up()
    named = broker_dir.parent if "above" in wrong else broker_dir
    if "write" in wrong:
        named.chmod(0o775 if "group" in wrong else 0o757)
    else:
        named.rename(world.tmp / "aside")
        if "link" in wrong:
            named.symlink_to(world.tmp / "aside")
        elif wrong == "a file":
            named.write_text("")
    before = len(world.calls())
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        assert str(named) in refused(lambda: op(s()))
    assert len(world.calls()) == before
    s().restart("poll")  # which has it not


def test_SEC_109_any_other_path_by_its_own_name_is_refused(world, broker_dir):
    """No place but that one: not the socket itself, nor the directory mounted elsewhere."""
    volumes = world.config["services"]["agent"]["volumes"]
    for source, target in ((f"{broker_dir}/broker.sock", f"{broker_dir}/broker.sock"), (str(broker_dir), "/elsewhere"), (str(broker_dir.parent), str(broker_dir.parent))):
        volumes[-1] = {"type": "bind", "source": source, "target": target}
        assert "which is not under" in refused(world.stack(broker=str(broker_dir)).up)


@pytest.fixture
def mounted(monkeypatch):
    """bind and unbind stood in for: a mount is a hard link's worth of a note, {place: the inode mounted there}."""
    there: dict = {}
    real = os.lstat

    def bind(fd, target):
        there[target] = os.fstat(fd)

    def unbind(target):
        return there.pop(target, None) is not None
    monkeypatch.setattr(stack, "bind", bind)
    monkeypatch.setattr(stack, "unbind", unbind)
    monkeypatch.setattr(stack.os, "lstat", lambda path, *a, **k: there.get(path) or real(path, *a, **k))
    return there


def test_SEC_109_what_was_opened_is_mounted_where_the_file_says_and_stays_there(world, mounted):
    on = world.stack(binding=True)
    on.up()
    assert {Path(p).name for p in mounted} == {"service.key", "environment", "agent"} and mounted[f"{on.stage_dir}/service.key"].st_ino == (world.state / "service.key").stat().st_ino
    assert os.stat(on.stage_dir).st_mode & 0o777 == 0o700 and os.path.isdir(f"{on.stage_dir}/agent") and os.path.isfile(f"{on.stage_dir}/service.key")
    before = dict(mounted)
    world.stack(binding=True).up()
    first, second = world.calls()
    assert mounted == before and not made_anew(second, first, "agent") and not made_anew(second, first, "poll")


def test_a_new_environment_file_makes_no_container_anew_and_a_new_key_each_and_the_label_gives_nothing_of_it_away(world, mounted):
    """install.sh writes the file anew each time, and its log level is a label's; a container goes on with the key it was started with."""
    world.stack(binding=True).up()
    for file, anew in ((world.environment, False), (world.state / "service.key", True)):
        replaced(file)
        world.stack(binding=True).up()
        before, now = world.calls()[-2:]
        assert mounted[f"{world.tmp}/stage/{'environment' if file == world.environment else 'service.key'}"].st_ino == file.stat().st_ino
        assert made_anew(now, before, "agent") is made_anew(now, before, "poll") is anew
    import hashlib
    said = now[1]["CLAUDE_SANDBOX_MOUNTED_POLL"]
    assert len(said) == 64 and "another" not in said and hashlib.sha256(b"another").hexdigest() not in json.dumps(now)


def replaced(path):
    """Another file or directory in the place of `path`, as install.sh writes a new key, or makes a directory that was removed."""
    new = path.with_name("new")
    new.mkdir() if path.is_dir() else new.write_text("another")
    path.rename(path.with_name(f"{path.name}.aside"))
    new.rename(path)


def made_anew(call, before, service) -> bool:
    """Whether Compose, told `call`, makes the service's container anew that it made when told `before`: by force, or as its definition is another."""
    name = f"CLAUDE_SANDBOX_MOUNTED_{service.upper()}"
    return "--force-recreate" in call[0] or call[1].get(name) != before[1].get(name)


@pytest.mark.parametrize("meanwhile", ["the port of a service is taken", "compose fails", "one service is restarted"])
def test_a_new_key_reaches_every_service_though_the_first_attempt_after_it_did_not(world, mounted, meanwhile):
    """Regression: that the key is another was known in the one attempt that mounted it: the next left the containers on the key of before for good."""
    world.stack(binding=True).up()
    [before] = world.calls()
    replaced(world.state / "service.key")
    if meanwhile == "one service is restarted":
        world.stack(binding=True).restart("agent")
    elif meanwhile == "compose fails":
        world.says["up"] = (1, "", "no space left on device")
        refused(world.stack(binding=True).up, api.DockerFailed)
        world.says.clear()
    else:
        world.taken = {17816}
        refused(world.stack(binding=True).up, api.DockerFailed)
        world.taken = set()
    world.stack(binding=True).up()
    now = world.calls()[-1]
    assert made_anew(now, before, "poll") and made_anew(now, before, "agent")


def test_another_directory_of_the_brokers_socket_reaches_the_service_that_has_it(world, broker_dir, mounted):
    world.stack(binding=True, broker=str(broker_dir)).up()
    replaced(broker_dir)
    broker_dir.chmod(0o755)
    world.stack(binding=True, broker=str(broker_dir)).up()
    before, now = world.calls()
    assert made_anew(now, before, "agent") and not made_anew(now, before, "poll") and not [p for p in mounted if "/run/" in p]


def test_the_template_names_places_that_the_program_takes(world, mounted):
    """Each mount of compose.yml's, of the sandbox service's nested ones too, is opened at its place in the stack's volume, but for the two of the home."""
    import yaml
    config = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", str(world.home), "10.77.0.0/16"))
    folder = world.tmp / "run-claude-sandbox"
    folder.mkdir(mode=0o755)
    for s in config["services"].values():
        for v in s["volumes"]:
            if v["source"] == stack.BROKER:
                v["source"] = v["target"] = str(folder)
        s["user"] = f"{ME}:{os.getgid()}"
    s = world.stack(binding=True, broker=str(folder))
    os.mkdir(s.stage_dir)
    said = s.mount(config, ME, list(config["services"]))
    assert set(said) == {stack.LOG, *map(stack.variable, config["services"])}
    own = {name: f"{world.volume}/state/{name}" for name in ("agent", "credentials", "plugin-data", "credproxy", "delegation", "sessions", "runs", "volumes")}
    wanted = {**own, "homes": f"{world.volume}/state/agent/homes", "mirrors": f"{world.volume}/workspaces", "data": f"{world.volume}/data",
              "service.key": world.state / "service.key", "environment": world.environment}
    assert {Path(p).name: st.st_ino for p, st in mounted.items()} == {name: os.stat(at).st_ino for name, at in wanted.items()}


def test_a_directory_that_is_another_reaches_its_own_service_alone(world, mounted):
    world.stack(binding=True).up()
    replaced(world.volume / "state/agent")
    world.stack(binding=True).up()
    before, now = world.calls()
    assert made_anew(now, before, "agent") and not made_anew(now, before, "poll")


def test_SEC_109_a_directory_for_what_is_mounted_that_is_not_roots_is_refused(world):
    (world.tmp / "stage").mkdir()
    (world.tmp / "stage").chmod(0o777)
    assert "not root's own" in refused(world.stack().up)


def test_sources_are_one_for_the_broker_and_the_stack():
    import broker
    assert broker.Sources is stack.Sources is mounts.Sources


# --- what the broker takes of it (SEC-108) ---------------------------------------------------------------------

@pytest.mark.parametrize("op, args", [("stack.up", {"file": "/x"}), ("stack.up", {"service": "agent"}), ("stack.restart", {}), ("stack.restart", {"service": ""}),
                                      ("stack.restart", {"service": "--force-recreate"}), ("stack.restart", {"service": "a b"}), ("stack.restart", {"service": "../agent"}),
                                      ("stack.restart", {"service": ["agent"]}), ("stack.status", {"user": "x"}), ("stack.down", {})])
def test_SEC_108_a_stack_operation_takes_a_services_name_at_most(op, args):
    refused(lambda: api.check(op, args))


def test_without_a_broker_there_is_no_stack():
    class Local(api.Executor):
        owner = ME
    assert "the Docker broker's" in refused(lambda: Local().execute("stack.up", {}))


def test_the_broker_acts_for_its_caller(world):
    import broker
    b = broker.Broker({ME}, broker.Sources([]), docker=str(world.docker), stack_file=str(world.file))
    c = broker.Connection(b, None, ME)
    assert (c.stack().uid, c.stack().file, c.stack().docker, c.stack().owner, c.stack().top) == (ME, str(world.file), str(world.docker), 0, "/")
