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
said = json.load(open(here + "/says"))
for key, (status, out, err) in said.items():
    if key in words:
        sys.stdout.write(out); sys.stderr.write(err); sys.exit(status)
''' % sys.executable


class World:
    """The user's home and root's file; `.says[word]` (status, stdout, stderr) of a docker command with that word; `.config` what Compose reads in the file."""

    def __init__(self, tmp):
        self.tmp, self.home, self.docker = tmp, tmp / "home", tmp / "bin/docker"
        self.state = self.home / ".local/state/claude-sandbox"
        for name in ("agent", "poll-is-none", "credentials"):
            (self.state / name).mkdir(parents=True)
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
        self.config = {"services": {"agent": self.service("agent", 1), "poll": self.service(None, 2)}}
        self.says, self.containers = {}, []

    def service(self, own, n):
        def bind(name, target, **more):
            return {"type": "bind", "source": f"{stack.STAGE}/{name}", "target": f"{self.home}/{target}", **more}
        return {"user": f"{ME}:{ME}", "environment": {"HOME": str(self.home)}, "ports": [{"host_ip": "127.0.0.1", "published": str(free() if n else 0)}],
                "volumes": [bind("service.key", ".local/state/claude-sandbox/service.key"), bind("environment", stack.ENVIRONMENT),
                            *([bind(own, f".local/state/claude-sandbox/{own}")] if own else [])]}

    def stack(self, uid=ME, **how):
        (self.docker.parent / "says").write_text(json.dumps({
            **self.says, "config": (0, json.dumps(self.config).replace("$", "$$"), ""), "ps": (0, "\n".join(c["Id"] for c in self.containers), ""),
            "inspect": (0, json.dumps(self.containers), ""), "version": (0, "28.0.4\n", "")}))
        return stack.Stack(uid, **{"file": str(self.file), "stage": str(self.tmp / "stage"), "docker": str(self.docker), "owner": ME, "top": str(self.tmp), "binding": False, **how})

    def calls(self, word="up"):
        """(arguments, environment, directory) of each docker command with that word."""
        file = self.docker.parent / "calls"
        return [c for line in (file.read_text().splitlines() if file.exists() else []) if word in (c := json.loads(line))[0]]


def free() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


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
    world.containers = [{"Id": "c1", "Image": "sha256:1", "State": {"Running": True, "StartedAt": "2026-12-25T10:00:00Z"}, "Config": {"Labels": {"com.docker.compose.service": "agent"}}}]
    assert world.stack().status() == {"template": 7, "docker": "28.0.4", "services": {
        "agent": {"running": True, "since": "2026-12-25T10:00:00Z", "image": "sha256:1"}, "poll": {"running": False, "since": None, "image": None}}}


def test_STK_17_a_port_that_is_taken_is_named_before_anything_is_changed(world):
    port = int(world.config["services"]["poll"]["ports"][0]["published"])
    with socket.create_server(("127.0.0.1", port)):
        said = refused(world.stack().up, api.DockerFailed)
        assert f"port {port} of 127.0.0.1, the poll service's, is taken" in said and world.calls() == []
        world.containers = [{"Id": "c1", "State": {"Running": True}, "Config": {"Labels": {"com.docker.compose.service": "poll"}}}]
        world.stack().up()  # it is its own container that has it


@pytest.mark.parametrize("err, said", [
    ("Error response from daemon: driver failed: failed to bind host port 127.0.0.1:{port}/tcp: address already in use", "port {port} of 127.0.0.1, the agent service's, is taken"),
    ("Error response from daemon: Bind for 127.0.0.1:{port} failed: port is already allocated", "port {port} of 127.0.0.1, the agent service's, is taken"),
    ("Error response from daemon: No such image: claude-sandbox-host:latest", "there is no host image yet: ./install.sh"), ("a\nb\nc\nd\ne\nf", "b\nc\nd\ne\nf")])
def test_what_compose_fails_with_is_said_in_words(world, err, said):
    port = world.config["services"]["agent"]["ports"][0]["published"]
    world.says["up"] = (1, "", err.format(port=port))
    assert refused(world.stack().up, api.DockerFailed).startswith(said.format(port=port))


# --- the mounts (SEC-109) ----------------------------------------------------------------------------------

@pytest.mark.parametrize("path", [".local/state/claude-sandbox/agent", ".local/state/claude-sandbox/service.key", ".local/state", ".config/claude-sandbox/environment"])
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
        with socket.create_server(("127.0.0.1", int(world.config["services"]["poll"]["ports"][0]["published"]))):
            refused(world.stack(binding=True).up, api.DockerFailed)
    world.stack(binding=True).up()
    now = world.calls()[-1]
    assert made_anew(now, before, "poll") and made_anew(now, before, "agent")


def test_a_directory_that_is_another_reaches_its_own_service_alone(world, mounted):
    world.stack(binding=True).up()
    replaced(world.state / "agent")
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
