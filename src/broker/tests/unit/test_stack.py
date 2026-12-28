"""src/broker/stack.py: root's part of the services' stack, with Docker stood in for (`docker`: a program that says what the test does and notes how it was
started) and this user in root's place. What it does on a real Docker, as root: tests/real/acceptance/stack/test_stack.py."""
import hashlib
import hmac
import json
import os
import re
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import mounts  # noqa: E402
import sandbox_api as api  # noqa: E402
import stack  # noqa: E402
from support.standins import A_DRIVER, A_PUBLISHED_DRIVER as SHOWN, DRIVERS  # noqa: E402

ME = os.getuid()
OTHERS = {"without": [SHOWN], "flags": [], "images": {}, "authorities": "the authorities\n"}  # the options that most tests are not about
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
if words[0] == "run":  # the look into the runs' image: what is asked of comes last
    has = json.load(open(here + "/image"))
    print(json.dumps([p in has for p in words[words.index("-c") + 2:]]) if has is not None else "nothing")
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
        self.settings = self.home / ".config/claude-sandbox"
        self.settings.mkdir(parents=True)
        self.kept = tmp / "lib" / str(ME)  # where root keeps the keys and the options
        self.kept.mkdir(parents=True)
        self.key = self.kept / "service.key"
        self.key.write_text("key")
        self.environment = self.kept / "environment"
        self.environment.write_text("SANDBOX_HOST_NAME=box\n")
        (self.kept / "options.json").write_text(json.dumps({"mounts": [], **OTHERS}))
        self.image = []  # at which paths the runs' image has something of its own
        self.file = tmp / "etc/claude-sandbox/compose.yml"
        self.file.parent.mkdir(parents=True, mode=0o755)
        self.file.write_text(f"x-claude-sandbox-version: 8\nx-claude-sandbox-registry: ghcr.io/ssvenb\nx-claude-sandbox-drivers: {json.dumps(stack.of_the_drivers(stack.manifests(DRIVERS)))}\n")
        self.file.chmod(0o644)
        for folder in (tmp, tmp / "etc", self.file.parent, tmp / "lib", self.kept):
            folder.chmod(0o755)
        self.docker.parent.mkdir()
        self.docker.write_text(DOCKER)
        self.docker.chmod(0o755)
        self.config = {"services": {"agent": self.service("agent", 17811), "poll": self.service(None, 17816), "user-executor": self.executor(),
                                    SHOWN: {"image": "claude-sandbox-drivers", "user": f"{ME}:{os.getgid()}", "command": ["main.py"]}}}  # which OTHERS leaves out
        self.taken = set()  # the ports another program listens at
        self.says, self.containers = {}, []

    def bind(self, name, target, **more):
        return {"type": "bind", "source": f"{stack.STAGE}/{name}", "target": target if target.startswith("/") else f"{api.HOME}/{target}", **more}

    def executor(self):
        return {"image": "claude-sandbox-runs", "user": f"{ME}:{os.getgid()}", "environment": {"HOME": api.HOME}, "volumes": [
            self.bind("executor.token", "/run/stack/executor.token", read_only=True), self.bind("environment", "/run/stack/environment", read_only=True)]}

    def service(self, own, port):
        return {"image": "claude-sandbox-services", "user": f"{ME}:{os.getgid()}", "environment": {"HOME": api.HOME}, "ports": [{"host_ip": "127.0.0.1", "published": str(port)}],
                "volumes": [self.bind("service.key", ".local/state/claude-sandbox/service.key", read_only=True),
                            *([self.bind(own, f".local/state/claude-sandbox/{own}")] if own else [])]}

    def stack(self, uid=ME, **how):
        (self.docker.parent / "says").write_text(json.dumps({
            "version": (0, "28.0.4\n", ""), **self.says, "config": (0, json.dumps(self.config).replace("$", "$$"), "")}))
        (self.docker.parent / "containers").write_text(json.dumps(self.containers))
        (self.docker.parent / "image").write_text(json.dumps(self.image))
        return stack.Stack(uid, **{"kept": str(self.tmp / "lib"), "file": str(self.file), "stage": str(self.tmp / "stage"), "docker": str(self.docker), "owner": ME, "top": str(self.tmp), "binding": False, "home": str(self.home), **how})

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
    monkeypatch.setattr(stack, "in_use", lambda address, port: port in world.taken)  # whatever this machine has at them
    return world


def refused(fn, kind=api.Refused) -> str:
    with pytest.raises(kind) as e:
        fn()
    return str(e.value)


# --- the file -----------------------------------------------------------------------------------------

def test_STK_02_STK_40_the_file_is_the_users_by_their_ids_and_names_no_home_of_theirs():
    import yaml
    text = stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS)
    found = yaml.safe_load(text)
    agent = found["services"]["agent"]
    assert agent["user"] == "1234:1235" and agent["environment"]["HOME"] == "/home/sandbox" and not re.search("@[A-Z]+@", text)
    assert [v["target"] for v in agent["volumes"]][-1] == "/home/sandbox/.local/state/claude-sandbox/agent"
    assert {name: n["ipam"]["config"][0]["subnet"] for name, n in found["networks"].items()} == {"services": "10.77.255.240/28", "pages": "10.77.255.224/28", "signed": "10.77.255.208/28", "front": "10.77.255.192/28"}
    assert found["services"][SHOWN]["command"][-1] == "10.77.255.224/28", "the driver is told another network than the one it shares with its server"
    assert found["x-claude-sandbox-version"] >= 1


def test_STK_38_each_container_runs_the_image_of_its_boundary_and_the_sandbox_service_knows_the_others_names():
    import yaml
    services = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]
    assert {services[n]["image"] for n in api.SERVICES} == {"claude-sandbox-services"} and services["user-executor"]["image"] == "claude-sandbox-runs"
    assert {services[n]["image"] for n in ("sweep", SHOWN, A_DRIVER)} == {"claude-sandbox-drivers"}
    assert sorted(services["sandbox"]["environment"]["CLAUDE_SANDBOX_BESIDE"].split(",")) == sorted(set(services) - set(api.SERVICES))  # SBX-46


def test_SVC_11_SEC_94_the_directory_above_a_services_own_is_the_users_and_nobodys_to_write():
    import yaml
    services = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]
    state = "/home/sandbox/.local/state/claude-sandbox"
    assert all(f"{state}:uid=1234,gid=1235,mode=0500" in services[n]["tmpfs"] and "/tmp" in services[n]["tmpfs"] for n in api.SERVICES)
    assert f"{state}/agent:uid=1234,gid=1235,mode=0500" in services["sandbox"]["tmpfs"]


def test_STK_02_no_file_is_made_for_root():
    refused(lambda: stack.render(TEMPLATE, "0", "1000", "10.77.0.0/16", drivers=DRIVERS))


# What a manifest may not say (SEC-146): (how the published driver's is changed, how the other's is, what the message says beside the manifest's path).
OTHER = {"command": ["main.py"], "networks": ["services"]}
REFUSED = {
    **{f"a container called {name}": (None, lambda o, name=name: o["containers"].update({name: OTHER}), f"containers: {name}: the stack has one of that name itself")
       for name in ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll", "sweep", "user-executor")},
    **{f"another driver's container, {name}": (None, lambda o, name=name: o["containers"].update({name: OTHER}), f"containers: {name}: drivers/{A_DRIVER}/driver.json and drivers/{SHOWN}/driver.json both declare it")
       for name in (SHOWN, "a-server", "sign-in")},
    **{f"another driver's network, {name}": (None, lambda o, name=name: o.update(networks={name: {}}), f"networks: {name}: drivers/{A_DRIVER}/driver.json and drivers/{SHOWN}/driver.json both declare it")
       for name in ("pages", "signed", "front")},
    "the services' network": (None, lambda o: o.update(networks={"services": {}}), "networks: services: the stack has one of that name itself"),
    **{f"a network called {name}": (None, lambda o, name=name: o.update(networks={name: {}}), f"networks: {name}: @{name.upper()}@ is something else in the template") for name in ("uid", "gid", "beside")},
    "a network of another driver's": (None, lambda o: o["containers"][A_DRIVER].update(networks=["services", "pages"]), f"containers: {A_DRIVER}: networks: each is"),
    "another image on the services' network": (None, lambda o: o["containers"].update(more={"image": "claude-sandbox-web-server"}), "containers: more: networks: null: one of an image of the driver's own"),
    "a shared network that leads out": (None, lambda o: (o.update(networks={"own": {}}), o["containers"].update(b={**OTHER, "networks": ["own"]}, c={**OTHER, "networks": ["own"]})), "networks: own: containers share it"),
    "two published": (None, lambda o: o.update(published={"asks": A_DRIVER}), f"drivers/{A_DRIVER}/driver.json and drivers/{SHOWN}/driver.json are both published"),
    "the sign-in on the program's network": (lambda m: (m["published"]["signIn"].update(network="pages"), m["containers"]["sign-in"].update(networks=["front", "pages"])), None, "published: signIn: network: pages: "),
    "published on the program's network": (lambda m: (m["published"].update(network="pages"), m["containers"]["sign-in"].update(networks=["pages", "signed"])), None, "published: network: pages: "),
    "published on the sign-in's network": (lambda m: (m["published"].update(network="signed"), m["containers"]["sign-in"].update(networks=["signed"])), None, "published: signIn: network: signed: "),
    **{f"published on {name}": (lambda m, name=name: m["published"].update(network=name), None, "published: network: ") for name in ("services", "nowhere", None, ["front"])},
    **{f"the sign-in on {name}": (lambda m, name=name: m["published"]["signIn"].update(network=name), None, "published: signIn: network: ") for name in ("services", "nowhere", None, ["front"])},
    "published as nothing": (lambda m: m.update(published={}), None, "published: asks: null"),
    "no sign-in": (lambda m: m["published"].pop("signIn"), None, "published: signIn: "),
    **{f"no such {field}": (lambda m, field=field: m["published"].update({field: "nobody"}), None, f"published: {field}: \"nobody\"") for field in ("asks", "container")},
    "no such container of the sign-in": (lambda m: m["published"]["signIn"].update(container="nobody"), None, "published: signIn: container: \"nobody\""),
    "the sign-in is the published container": (lambda m: (m["published"].update(container="sign-in"), m["containers"].pop("a-server"), m["containers"]["sign-in"].pop("after")), None, "containers: sign-in: networks: "),
    "a further container on one of the three": (lambda m: m["containers"].update(more={"image": "claude-sandbox-web-server", "networks": ["front"]}), None, "containers: more: networks: "),
    **{f"the web server is handed the {what}": (lambda m, what=what: m["containers"]["a-server"].update(handed={what: "/x"}), None, f"containers: a-server: handed: {what}: ") for what in ("settings", "certificate", "key")},
    **{f"another driver's container is handed the {what}": (None, lambda o, what=what: (o.update(networks={"own": {}}), o["containers"].update(more={"image": "claude-sandbox-web-server", "networks": ["own"], "handed": {what: "/x"}})),
                                                          f"containers: more: handed: {what}: ") for what in ("settings", "certificate", "key")},
}


def checkout(folder, shown=None, other=None):
    """A checkout's template and stand-in drivers in that folder, their manifests changed by these; the template's path."""
    template = folder / "src/broker/compose.yml"
    template.parent.mkdir(parents=True)
    template.write_text(TEMPLATE)
    for name, change in ((SHOWN, shown), (A_DRIVER, other)):
        manifest = json.loads((DRIVERS / name / "driver.json").read_text())
        if change:
            change(manifest)
        (folder / "drivers" / name).mkdir(parents=True)
        (folder / "drivers" / name / "driver.json").write_text(json.dumps(manifest))
    return template


def rendering(template):
    return subprocess.run([sys.executable, "-I", "-B", stack.__file__, "render", str(template), "1000", "1000", "10.77.0.0/16"], capture_output=True, text=True, check=False)


@pytest.mark.parametrize("shown, other, says", REFUSED.values(), ids=REFUSED)
def test_SEC_146_no_file_is_made_of_a_manifest_that_does_not_hold_to_the_rules_and_the_message_names_it(tmp_path, shown, other, says):
    done = rendering(checkout(tmp_path, shown, other))
    assert (done.returncode, done.stdout) == (1, "") and done.stderr.count("\n") == 1, "not refused, or not in one line"
    assert f"drivers/{A_DRIVER if other else SHOWN}/driver.json" in done.stderr and says in done.stderr


def test_SEC_146_a_file_is_made_of_manifests_that_hold_to_them(tmp_path):
    """Among them a driver with a network of its own that leads out, whose container of another image is handed whom the host trusts."""
    done = rendering(checkout(tmp_path, None, lambda o: (o.update(networks={"own": {}}), o["containers"].update(more={"image": "claude-sandbox-web-server", "networks": ["own"], "handed": {"authorities": "/x"}}))))
    assert (done.returncode, done.stderr) == (0, "") and "\n  more:\n" in done.stdout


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
    assert argv == ["compose", "--project-name", "claude-sandbox", "--project-directory", str(world.file.parent), "--file", str(world.file), "--file", f"{world.tmp}/stage/options.yml",
                    "up", "--detach", "--no-build", "--pull", "never", "--remove-orphans"]
    assert set(env) - {"LC_CTYPE"} == {"PATH", "HOME", "LANG", "DOCKER_CLI_HINTS", "CLAUDE_SANDBOX_LOG", "CLAUDE_SANDBOX_MOUNTED_AGENT", "CLAUDE_SANDBOX_MOUNTED_POLL", "CLAUDE_SANDBOX_MOUNTED_USER_EXECUTOR"} and env["CLAUDE_SANDBOX_LOG"] == "" and cwd == "/"


@pytest.mark.parametrize("text, level", [("CLAUDE_SANDBOX_LOG=debug\n", "debug"), ("CLAUDE_SANDBOX_LOG=$(evil)\n", ""), ("CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=x\n", ""),
                                         ("X=CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=debug more\n", "")])
def test_SVC_07_of_the_users_environment_file_the_word_debug_alone_reaches_compose(world, text, level):
    world.environment.write_text(text)
    world.stack().up()
    assert world.calls()[0][1]["CLAUDE_SANDBOX_LOG"] == level


def test_STK_08_restart_is_of_one_container_of_the_file(world):
    world.stack().restart("poll")
    assert world.calls()[0][0][-7:] == ["--detach", "--no-build", "--pull", "never", "--no-deps", "--force-recreate", "poll"]
    assert "no container 'sandbox' (it has: agent, poll, user-executor)" in refused(lambda: world.stack().restart("sandbox")) and len(world.calls()) == 1


def test_STK_08_status_says_of_each_container_what_docker_does_and_of_the_options_no_secret(world):
    """Ready: it runs, and its health check says so."""
    (world.kept / "options.json").write_text('{"mounts": [1]}')
    world.containers = [container("claude-sandbox-agent-1"), container("claude-sandbox-poll-1"), container("claude-sandbox-user-executor-1", running=False)]
    for c, health in zip(world.containers, ("healthy", "starting", "healthy")):
        c["State"]["Health"] = {"Status": health}
    its = {"since": "2026-12-25T10:00:00Z", "image": "sha256:1"}
    assert world.stack().status() == {"template": 8, "docker": "28.0.4", "options": {"mounts": [1]}, "containers": {
        "agent": {"running": True, "ready": True, **its}, "poll": {"running": True, "ready": False, **its}, "user-executor": {"running": False, "ready": False, **its}}}
    (world.kept / "options.json").unlink()
    world.containers = []
    said = world.stack().status()
    assert said["options"] == {} and said["containers"]["agent"] == {"running": False, "ready": False, "since": None, "image": None}


def test_STK_17_a_port_that_is_taken_is_named_before_anything_is_changed(world):
    world.taken = {17816}
    said = refused(world.stack().up, api.DockerFailed)
    assert "port 17816 of 127.0.0.1, the poll container's, is taken" in said and world.calls() == []
    world.containers = [container("claude-sandbox-poll-1")]
    world.stack().up()  # it is its own container that has it


def test_STK_17_a_port_is_in_use_while_a_program_listens_at_it():
    with socket.create_server(("127.0.0.1", 0)) as s:
        assert stack.in_use("127.0.0.1", s.getsockname()[1])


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
    assert {n: s["running"] for n, s in world.stack().status()["containers"].items()} == {**{n: f"/claude-sandbox-{n}-1" != stranger["Name"] for n in ("agent", "poll")}, "user-executor": False}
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
    assert world.stack().status()["containers"]["agent"]["running"] is False
    world.stack().up()
    assert world.there() == ["claude-sandbox-agent-1"]


def test_SEC_121_one_that_cannot_be_removed_stops_it_before_compose_changes_anything(world, monkeypatch):
    monkeypatch.setattr(stack.time, "sleep", lambda s: None)
    world.containers = [container("mine", cid="stuck1"), container("claude-sandbox-poll-1")]
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        said = refused(lambda: op(world.stack()), api.DockerFailed)
        assert "the container mine, which has the label of the services' stack, could not be removed: Error response" in said
    assert world.calls() == [] and "claude-sandbox-poll-1" in world.there()


def test_STK_03_NET_07_one_that_does_not_run_and_was_on_a_network_that_is_gone_is_made_anew(world):
    """Regression: Docker starts it no more ("network … not found"), and the whole stack failed to come up. One that runs is left, and so is one whose networks are all there or that never had one."""
    def on(name, running, *ids):
        return {**container(name, running=running), "NetworkSettings": {"Networks": {f"n{i}": {"NetworkID": i} for i in ids}}}
    world.says["ls"] = (0, "there\n", "")
    world.containers = [on("claude-sandbox-agent-1", False, "there", "gone"), on("claude-sandbox-poll-1", False, "there", ""), on("claude-sandbox-user-executor-1", True, "gone")]
    world.stack().restart("poll")
    assert len(world.there()) == 3, "STK-08: a restart touches no other"
    world.stack().up()
    assert world.there() == ["claude-sandbox-poll-1", "claude-sandbox-user-executor-1"] and len(world.calls("up")) == 2


def test_a_container_that_goes_while_it_is_looked_at_fails_nothing(world, monkeypatch):
    """A one-off's, say: Docker lists it, and has none of that id a moment later."""
    world.containers = [container("claude-sandbox-agent-1"), container("mine")]
    s, real = world.stack(), stack.Stack.run

    def run(self, argv, *more):
        if argv[0] == "inspect" and "id-of-mine" in argv:
            real(self, ["rm", "--force", "id-of-mine"])
        return real(self, argv, *more)
    monkeypatch.setattr(stack.Stack, "run", run)
    assert s.status()["containers"]["agent"]["running"] is True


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
    ("Error response from daemon: driver failed: failed to bind host port 127.0.0.1:{port}/tcp: address already in use", "port {port} of 127.0.0.1, the agent container's, is taken"),
    ("Error response from daemon: Bind for 127.0.0.1:{port} failed: port is already allocated", "port {port} of 127.0.0.1, the agent container's, is taken"),
    ("Error response from daemon: No such image: claude-sandbox-runs:latest", "there is no image claude-sandbox-runs yet: run ./install.sh"), ("a\nb\nc\nd\ne\nf", "b\nc\nd\ne\nf")])
def test_what_compose_fails_with_is_said_in_words(world, err, said):
    port = world.config["services"]["agent"]["ports"][0]["published"]
    world.says["up"] = (1, "", err.format(port=port))
    assert refused(world.stack().up, api.DockerFailed).startswith(said.format(port=port))


# --- the mounts (SEC-109) ----------------------------------------------------------------------------------

def test_SEC_109_what_the_file_mounts_from_elsewhere_or_root_does_not_keep_stops_it(world):
    key = world.config["services"]["poll"]["volumes"][0]
    for source, said in (("/etc/passwd", "/etc/passwd, which is not under"), (f"{stack.STAGE}/other.key", "other.key is missing among what root keeps")):
        key["source"] = source
        assert said in refused(world.stack().up)
    assert world.calls() == []


# --- the keys (STK-29, SVC-29, SEC-99, SEC-125) --------------------------------------------------------------

def signed(key: bytes, identity: str) -> str:
    return f"{identity}.{hmac.new(key, identity.encode(), hashlib.sha256).hexdigest()}"


def test_STK_29_SVC_29_the_key_is_made_where_there_is_none_with_its_tokens_and_kept(world):
    """Each is the user's to read alone, and nothing of it is in the home."""
    names = ("service.key", "driver.token", "executor.token")
    world.key.unlink()
    world.stack().up()
    first = world.key.read_bytes()
    assert len(first) == 32 and [(world.kept / n).read_text() for n in names[1:]] == [signed(first, "driver"), signed(first, "executor")]
    assert {(world.kept / n).stat().st_mode & 0o777 for n in names} == {0o400} and not [p for p in world.home.rglob("*") if p.is_file()]
    inodes = [(world.kept / n).stat().st_ino for n in names]
    world.stack().up()
    world.stack().restart("poll")
    assert [(world.kept / n).stat().st_ino for n in names] == inodes, "written anew, though it was right"
    world.key.unlink()
    world.stack().up()
    assert world.key.read_bytes() != first and world.stack().token() == signed(world.key.read_bytes(), "driver")


@pytest.mark.parametrize("wrong", [None, "driver." + "0" * 64, ""])
def test_SEC_99_a_token_that_is_missing_or_another_keys_is_made_anew_and_the_key_stays(world, wrong):
    world.stack().up()
    file = world.kept / "driver.token"
    file.unlink()
    if wrong is not None:
        file.write_text(wrong)
    world.stack().up()
    assert file.read_text() == signed(b"key", "driver") and world.key.read_bytes() == b"key"


def test_STK_29_a_container_restarted_by_itself_makes_no_key_that_the_others_would_not_have(world):
    world.key.unlink()
    assert "service.key is missing among what root keeps of the stack: run ./install.sh" in refused(lambda: world.stack().restart("poll"))
    assert not world.key.exists() and world.calls() == []


def test_SEC_125_the_token_is_the_drivers_and_docker_is_not_asked_for_it(world):
    assert "run ./install.sh" in refused(world.stack().token)
    world.stack().up()
    before = (world.docker.parent / "calls").read_text()
    assert world.stack().token() == signed(b"key", "driver") and (world.docker.parent / "calls").read_text() == before
    assert "run ./install.sh" in refused(world.stack(uid=ME + 1).token), "another user is given it"


def test_SEC_124_no_key_and_no_token_is_in_what_compose_is_told(world):
    world.stack().up()
    said = (world.docker.parent / "calls").read_text() + (world.tmp / "stage/options.yml").read_text() + json.dumps(world.stack().status())
    assert not [name for name in ("driver", "executor") if signed(b"key", name).rpartition(".")[2] in said]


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
    world.config["services"]["agent"]["volumes"][-1]["target"] = f"{api.HOME}/.ssh"
    assert f"{api.HOME}/.ssh to be written to, which is no place of the stack's volume" in refused(world.stack().up)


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
    assert {Path(p).name for p in mounted} == {"service.key", "environment", "agent", "executor.token"} and mounted[f"{on.stage_dir}/service.key"].st_ino == world.key.stat().st_ino
    assert os.stat(on.stage_dir).st_mode & 0o777 == 0o700 and os.path.isdir(f"{on.stage_dir}/agent") and os.path.isfile(f"{on.stage_dir}/service.key")
    before = dict(mounted)
    world.stack(binding=True).up()
    first, second = world.calls()
    assert mounted == before and not made_anew(second, first, "agent") and not made_anew(second, first, "poll")


def test_JOB_03_another_environment_file_makes_the_executor_anew_and_a_new_key_each_service_and_the_label_gives_nothing_of_it_away(world, mounted):
    """STK-06: a container goes on with the secrets it was started with; one that holds the same is no other."""
    world.stack(binding=True).up()
    same = world.environment.read_text()
    replaced(world.environment)
    world.environment.write_text(same)
    world.stack(binding=True).up()
    assert not any(made_anew(world.calls()[-1], world.calls()[-2], n) for n in ("agent", "poll", "user_executor"))
    for file, services in ((world.environment, False), (world.key, True)):
        replaced(file)
        world.stack(binding=True).up()
        before, now = world.calls()[-2:]
        assert mounted[f"{world.tmp}/stage/{'environment' if file == world.environment else 'service.key'}"].st_ino == file.stat().st_ino
        assert made_anew(now, before, "agent") is made_anew(now, before, "poll") is services and made_anew(now, before, "user_executor")  # its token is the new key's
    said = now[1]["CLAUDE_SANDBOX_MOUNTED_POLL"]
    assert len(said) == 64 and "another" not in said and hashlib.sha256(b"another").hexdigest() not in json.dumps(now)


def replaced(path):
    """Another file or directory in the place of `path`, as somebody puts another key there, or makes a directory that was removed."""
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
    replaced(world.key)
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
    """Each mount of compose.yml's, of the sandbox service's nested ones too, is opened at its place in the stack's volume, but for what root keeps."""
    import yaml
    config = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))
    folder = world.tmp / "run-claude-sandbox"
    folder.mkdir(mode=0o755)
    (world.kept / "sign-in").mkdir()
    for name in stack.GIVEN:
        (world.kept / "sign-in" / name).touch()
    for name in stack.TOKENS.values():
        (world.kept / name).write_text("token")
    for s in config["services"].values():
        for v in s.get("volumes") or []:
            if v["source"] == stack.BROKER:
                v["source"] = v["target"] = str(folder)
        s["user"] = f"{ME}:{os.getgid()}"
    s = world.stack(binding=True, broker=str(folder))
    os.mkdir(s.stage_dir)
    for name in (stack.PASSWD, stack.TRUSTED):
        (world.kept / name).write_text("its")
    said = s.mount(config, ME, list(config["services"]), {"mounts": []})
    assert set(said) == {stack.LOG, *map(stack.variable, config["services"])}
    own = {name: f"{world.volume}/state/{name}" for name in ("agent", "credentials", "plugin-data", "credproxy", "delegation", "sessions", "runs", "volumes")}
    wanted = {**own, "homes": f"{world.volume}/state/agent/homes", "mirrors": f"{world.volume}/workspaces", "data": f"{world.volume}/data",
              **{name: world.kept / name for name in ("service.key", "executor.token", "driver.token", "environment", "passwd", "authorities.crt")}, **{f"sign-in.{name}": world.kept / "sign-in" / name for name in stack.GIVEN}}
    assert {Path(p).name: st.st_ino for p, st in mounted.items()} == {name: os.stat(at).st_ino for name, at in wanted.items()}


def test_INST_93_STK_21_nothing_of_the_stacks_is_mounted_within_what_the_users_executor_has_of_the_home():
    """Regression: the environment file was, in the settings directory: Docker makes a missing mount point, there an empty file of root's in the user's home."""
    import yaml
    its = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]["user-executor"]
    assert [v["target"] for v in its["volumes"]] == ["/etc/passwd", "/etc/ssl/certs/ca-certificates.crt", "/run/stack/executor.token", "/run/stack/environment"]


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


# --- what the broker takes of it (SEC-108) ---------------------------------------------------------------------

@pytest.mark.parametrize("op, args", [("stack.up", {"file": "/x"}), ("stack.up", {"container": "agent"}), ("stack.up", {"mounts": "/"}), ("stack.up", {"environment": ["A=1"]}), ("stack.restart", {}),
                                      ("stack.restart", {"container": ""}), ("stack.restart", {"service": "agent"}),
                                      ("stack.restart", {"container": "--force-recreate"}), ("stack.restart", {"container": "a b"}), ("stack.restart", {"container": "../agent"}),
                                      ("stack.restart", {"container": ["agent"]}), ("stack.status", {"user": "x"}), ("stack.token", {"identity": "executor"}), ("stack.token", {"container": "agent"}), ("stack.token", {"file": "/x"}), ("stack.down", {})])
def test_SEC_108_a_stack_operation_takes_a_containers_name_and_the_options_at_most(op, args):
    refused(lambda: api.check(op, args))


@pytest.mark.parametrize("of_the_stack", [True, False])
def test_SEC_123_the_stacks_operations_are_answered_on_their_own_socket_and_no_other_there(world, of_the_stack):
    import broker
    b = broker.Broker({ME}, broker.Sources([]), docker=str(world.docker), stack_file=str(world.file))
    world.stack()
    said = {}
    for op in ("stack.status", "sandbox.list"):
        ours, theirs = socket.socketpair()
        with ours, ours.makefile("rb") as f:
            ours.sendall(json.dumps(api.request(op, {})).encode() + b"\n")
            b.handle(theirs, of_the_stack)
            said[op] = json.loads(f.readline())
    other = said["sandbox.list" if of_the_stack else "stack.status"]
    assert other["refused"] and "on this socket" in other["error"]
    assert "on this socket" not in json.dumps(said["stack.status" if of_the_stack else "sandbox.list"])


def test_the_broker_acts_for_its_caller(world):
    import broker
    its = broker.Broker({ME}, broker.Sources([]), docker=str(world.docker), stack_file=str(world.file)).stack(ME)
    assert (its.uid, its.file, its.docker, its.owner, its.top, its.kept) == (ME, str(world.file), str(world.docker), 0, "/", "/var/lib/claude-sandbox")


# --- the options (STK-27, STK-28, SEC-122) ------------------------------------------------------------------------

def mount(path, source=None, write=False):
    return {"path": str(path), "source": str(source or path), "write": write}


def kept(world):
    """What root keeps, but for the keys, which are no option's."""
    return {f.name: (f.read_bytes(), f.stat().st_mode & 0o777) for f in world.kept.rglob("*") if f.is_file() and f.name not in ("service.key", "driver.token", "executor.token")}


def test_STK_28_the_options_are_kept_by_root_and_gone_by_until_others_are_handed_over(world, mounted):
    its, file = world.home / ".an-agent", world.home / ".an-agent.json"
    its.mkdir()
    file.write_text("{}")
    given = {"mounts": [mount(its, write=True), mount(file)], "environment": "A=$x \udcff\nB=\n"}
    world.stack(binding=True).up(**OTHERS, **given)
    of_itself = {"authorities.crt": (b"the authorities\n", 0o400), "passwd": (stack.account(ME, world.config).encode(), 0o400)}
    assert kept(world) == {"environment": (b"A=$x \xff\nB=\n", 0o400), "options.json": (json.dumps({"mounts": given["mounts"], **OTHERS}).encode(), 0o600), **of_itself} and world.kept.stat().st_mode & 0o777 == 0o700
    options = told(world)["user-executor"]["volumes"]
    assert [(v["target"], v["read_only"], v["bind"]) for v in options] == [(str(its), False, {"create_host_path": False}), (str(file), True, {"create_host_path": False})]
    staged = {Path(v["source"]).name for v in options}
    assert {Path(p).name for p in mounted if "mount-" in p} == staged
    world.stack(binding=True).up()
    first, second = world.calls()
    assert not made_anew(second, first, "user_executor")
    replaced(file)  # by the user's own program (USR-22)
    world.stack(binding=True).restart("user-executor")
    world.stack(binding=True).up(**OTHERS, mounts=[mount(its, write=True)], environment="A=1\n")
    assert made_anew(world.calls()[2], first, "user_executor") and {Path(p).name for p in mounted if "mount-" in p} == {Path(options[0]["source"]).name}, "what is no option any more stays mounted"


def test_STK_27_without_options_no_container_is_started_and_install_sh_is_named(world):
    for f in world.kept.iterdir():
        f.unlink()
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        assert "./install.sh" in refused(lambda: op(world.stack()))
    world.kept.rmdir()
    assert "./install.sh" in refused(world.stack().up) and world.calls() == []
    world.stack().up(**OTHERS, mounts=[], environment="")
    assert len(world.calls()) == 1 and world.environment.read_text() == ""


NO = {"the home": lambda w: mount(w.home), "above it": lambda w: mount(w.home.parent), "the root": lambda w: mount("/"), "the home by its source alone": lambda w: mount(w.home / "a", w.home), "the sandbox's state": lambda w: mount(w.state),
      "above the state": lambda w: mount(w.home / "a", w.home / ".local"), "in the state": lambda w: mount(w.home / "a", w.state / "service.key"), "the broker's sockets": lambda w: mount(w.home / "a", "/run/claude-sandbox"), "above the sockets": lambda w: mount(w.home / "a", "/run"),
      "the stack's socket": lambda w: mount("/run/claude-sandbox-host/stack.sock"), "not normalized": lambda w: mount(f"{w.home}/a/../.ssh"), "not absolute": lambda w: mount("a"), "a line break": lambda w: mount(f"{w.home}/a\nb"), "a line separator": lambda w: mount(f"{w.home}/a\u2028b"),
      "the kernel's": lambda w: mount("/proc/1"), "the container's /tmp": lambda w: mount("/tmp"), "a link": lambda w: mount(w.home / "link"), "through a link": lambda w: mount(w.home / "link/x"), "not there": lambda w: mount(w.home / "none"),
      "a fifo": lambda w: mount(w.home / "fifo"), "root's to write": lambda w: mount(w.home / "a", "/usr/share", True), "the image's own": lambda w: mount(w.home / "own"), "a field more": lambda w: {**mount(w.home / "a"), "z": 1}, "no switch": lambda w: {**mount(w.home / "a"), "write": "yes"}}


@pytest.mark.parametrize("which", NO)
def test_SEC_122_SEC_109_a_mount_that_is_not_to_be_is_refused_and_nothing_is_another(world, which):
    for name in ("a", "own"):
        (world.home / name).mkdir()
    (world.home / "a/x").mkdir()
    (world.home / "link").symlink_to(world.home / "a")
    os.mkfifo(world.home / "fifo")
    world.image = [str(world.home / "own")]
    wrong, before = NO[which](world), kept(world)
    said = refused(lambda: world.stack().up(**OTHERS, mounts=[mount(world.home / "a/x"), wrong], environment="A=1\n"))
    assert "the option mounts" in said and (repr(wrong["path"]) in said or which in ("a field more", "no switch")), said
    assert kept(world) == before and world.calls() == []


def linked(world, place="data/alice"):
    """The home elsewhere, and a link to it where it is spelled."""
    real = world.tmp / place
    real.parent.mkdir(exist_ok=True)
    world.home.rename(real)
    world.home.symlink_to(real)
    return real


LINKED = {"the home": lambda real: mount(real), "above it": lambda real: mount(real.parent), "the state": lambda real: mount(real / ".local/state/claude-sandbox"), "above the state": lambda real: mount(real / ".local"),
          "in the state": lambda real: mount(real / ".local/state/claude-sandbox/service.key"), "by its source alone": lambda real: mount("/a", real)}


@pytest.mark.parametrize("which", LINKED)
def test_SEC_122_a_home_that_is_a_link_is_known_by_where_it_really_is(world, which):
    """Regression: it was known by how /etc/passwd spells it alone, and the executor had all of it."""
    real = linked(world)
    wrong, before = LINKED[which](real), kept(world)
    said = refused(lambda: world.stack().up(**OTHERS, mounts=[wrong], environment=""))
    assert f"the option mounts: {wrong['path']!r}: " in said and ("home directory" in said or "the sandbox's own state" in said), said
    assert kept(world) == before and world.calls() == []


def test_SEC_122_what_lies_in_a_home_that_is_a_link_is_mounted_by_either_spelling(world):
    real = linked(world)
    for name in (".an-agent", ".another-agent"):
        (real / name).mkdir()
    world.stack().up(**OTHERS, mounts=[mount(world.home / ".an-agent", real / ".an-agent", True), mount(real / ".another-agent")], environment="")
    assert len(world.calls()) == 1


def test_SEC_122_a_state_that_is_a_link_is_known_by_where_it_really_is(world):
    (world.tmp / "elsewhere").mkdir()
    (world.home / ".local/state").rename(world.tmp / "elsewhere/state")
    (world.home / ".local/state").symlink_to(world.tmp / "elsewhere/state")
    for path in (world.tmp / "elsewhere", world.tmp / "elsewhere/state/claude-sandbox"):
        assert "the sandbox's own state" in refused(lambda: world.stack().up(**OTHERS, mounts=[mount(path)], environment=""))


def test_SEC_122_a_home_that_moved_into_what_is_mounted_since_stops_the_stack(world):
    """At a boot, say: the options are those of before the move."""
    (world.tmp / "disk").mkdir()
    world.stack().up(**OTHERS, mounts=[mount(world.tmp / "disk")], environment="")
    linked(world, "disk/alice")
    for op in (lambda s: s.up(), lambda s: s.restart("user-executor")):
        assert "a directory above the home directory" in refused(lambda: op(world.stack()))
    assert len(world.calls()) == 1


def test_SEC_109_a_directory_of_roots_that_nobody_else_may_enter_is_not_passed_through(world, monkeypatch):
    """What NAME could not reach is mounted for nobody: /root, a directory of another user's on the way."""
    (world.home / "a/b").mkdir(parents=True)
    real = os.fstat

    def owned(uid, mode):
        def fstat(fd):
            st = real(fd)
            return os.stat_result((st.st_mode & ~0o777 | mode, *st[1:4], uid, *st[5:])) if st.st_ino == (world.home / "a").stat().st_ino else st
        return fstat
    for uid, mode, ok in ((0, 0o700, False), (0, 0o711, True), (ME + 1, 0o777, False), (ME, 0o700, True)):
        monkeypatch.setattr(mounts.os, "fstat", owned(uid, mode))
        if ok:
            os.close(mounts.open_users(str(world.home / "a/b"), ME, True))
        else:
            assert f"{world.home}/a on the way" in refused(lambda: mounts.open_users(str(world.home / "a/b"), ME, False))


@pytest.mark.parametrize("text", ["nothing\n", "A B=1\n", "A=1\n\nB=2\n", "A=\0\n", "A=1\rB=2\n", "=1\n", "1A=1\n", "A=\ud800\n"])
def test_SEC_122_a_line_that_is_no_variable_is_refused_and_not_repeated(world, text):
    before = kept(world)
    said = refused(lambda: world.stack().up(**OTHERS, mounts=[], environment=text))
    assert "the option environment: its line" in said and "nothing" not in said and kept(world) == before


def options_file(world):
    return [v["target"] for v in told(world)["user-executor"]["volumes"]]


def test_a_mount_to_read_that_is_gone_since_is_left_out_with_a_warning_until_it_is_there_again(world, mounted, capsys):
    """Regression: a machine whose user had removed one had no container after a boot."""
    a, b = world.home / "a", world.home / "b"
    a.mkdir(), b.mkdir()
    world.stack(binding=True).up(**OTHERS, mounts=[mount(a), mount(b)], environment="")
    assert options_file(world) == [str(a), str(b)] and capsys.readouterr().err == ""
    before = kept(world)
    a.rmdir()
    for op in (lambda s: s.up(), lambda s: s.restart("user-executor")):
        op(world.stack(binding=True))
        said = capsys.readouterr().err
        assert options_file(world) == [str(b)] and " WARNING stack: " in said and str(a) in said and "./install.sh" in said and str(b) not in said, said
    assert len([p for p in mounted if "mount-" in p]) == 1 and kept(world) == before
    a.mkdir()
    world.stack(binding=True).up()
    assert options_file(world) == [str(a), str(b)] and capsys.readouterr().err == ""


@pytest.mark.parametrize("now", ["a link", "a link on the way", "a file on the way", "to be written to, and gone"])
def test_SEC_109_a_mount_that_is_another_since_stops_the_stack_naming_it_and_the_remedy(world, now):
    there, write = world.home / "a/b", now.startswith("to be written")
    there.mkdir(parents=True)
    world.stack().up(**OTHERS, mounts=[mount(there, write=write)], environment="")
    there.rmdir()
    if now == "a link":
        there.symlink_to(world.settings)
    elif not write:
        there.parent.rmdir()
        there.parent.symlink_to(world.settings) if "link" in now else there.parent.write_text("")
    said = refused(world.stack().up)
    assert str(there) in said and "./install.sh" in said and len(world.calls()) == 1
    world.stack().restart("poll")  # which has it not


def test_the_options_come_together(world):
    assert "environment is missing" in refused(lambda: world.stack().up(**OTHERS, mounts=[])) and "mounts is missing" in refused(lambda: world.stack().up(**OTHERS, environment=""))


def test_an_image_that_does_not_say_what_it_holds_or_is_not_there_stops_it(world):
    (world.home / "a").mkdir()
    world.image = None
    assert "does not say what it holds" in refused(lambda: world.stack().up(**OTHERS, mounts=[mount(world.home / "a")], environment=""), api.DockerFailed)


def test_what_the_host_image_is_asked_tells_an_empty_directory_from_what_is_its_own(tmp_path):
    import subprocess
    (tmp_path / "empty").mkdir()
    (tmp_path / "full/x").mkdir(parents=True)
    (tmp_path / "file").touch()
    (tmp_path / "link").symlink_to("empty")
    said = subprocess.run([sys.executable, "-I", "-c", stack.HAS, *(str(tmp_path / n) for n in ("empty", "full", "file", "link", "none"))], capture_output=True, text=True, check=True)
    assert json.loads(said.stdout) == [False, True, True, True, False]


def test_INST_95_another_word_than_debug_reaches_no_definition_and_restart_goes_by_the_same_file(world):
    world.environment.write_text("SECRET=of-nina\nCLAUDE_SANDBOX_LOG=debug\n")
    world.stack().restart("poll")
    [(argv, env, _)] = world.calls()
    assert env["CLAUDE_SANDBOX_LOG"] == "debug" and "of-nina" not in json.dumps([argv, env]) and "of-nina" not in (world.tmp / "stage/options.yml").read_text()


# --- how the web UI is reached, and the flags (STK-10, STK-28, STK-31, SEC-122, SEC-124) ----------------------------------

LOOPBACK = {"address": "127.0.0.1", "port": 8787, "names": [], "demo_ports": False}
BOUND = {"address": "127.0.0.9", "port": 9123, "names": ["vpn.box", ".x.example"], "demo_ports": True}  # an address that this machine has, in the place of one off loopback
SIGNED = {"sign_in": {"host": "box.example.com", "port": 4443, "domain": "example.org", "flags": ["--cookie-expire=1h", "--banner=a $HOME"], "names": [], "client_id": "of-the-client", "client_secret": "a \"secret\" \\ of-it",
                      "cookie_secret": "of-the-cookie", "tls_cert": "of-the-certificate\n", "tls_key": "of-the-key\n"}}
OPTIONS = {"images": {}, "authorities": "the authorities\n", "mounts": [], "environment": "SANDBOX_HOST_NAME=box\n", "without": [], "flags": [["--shown-port", "8787"]]}


@pytest.fixture
def whole(world):
    """The world with the template's own containers, as Compose reads them."""
    import yaml
    broker_dir = world.tmp / "run-claude-sandbox"
    broker_dir.mkdir(mode=0o755)
    config = yaml.safe_load(stack.render(TEMPLATE, str(ME), str(os.getgid()), "10.77.0.0/16", drivers=DRIVERS))
    for s in config["services"].values():
        s["ports"] = [stack.published(address, port, int(inner)) for address, port, inner in (p.split(":") for p in s.get("ports") or [])]
        for v in s.get("volumes") or []:
            if v["source"] == stack.BROKER:
                v["source"] = v["target"] = str(broker_dir)
    world.config = config
    world.says["image"] = (0, "sha256:1\n", "")
    real = world.stack
    world.stack = lambda uid=ME, **how: real(uid, **{"broker": str(broker_dir), **how})
    return world


def told(world) -> dict:
    """What Docker Compose is told of the options: {container: what is said of it}, None for one that is left out."""
    text = (world.tmp / "stage/options.yml").read_text()
    return json.loads(text.replace(": !reset null", ": null").replace("$$", "$"))["services"]


def test_STK_10_the_web_server_is_published_where_the_option_says_and_the_web_driver_is_told(whole):
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    its = told(whole)
    assert its["a-server"] == {"networks": {"front": {}}, "ports": [{"host_ip": "127.0.0.1", "published": "8787", "target": 8080, "protocol": "tcp"}]} and its["sign-in"] is None
    assert its[SHOWN] == {"command": [*whole.config["services"][SHOWN]["command"], "--at=127.0.0.1", "--at-port=8787", '--installed-with=[["--shown-port", "8787"]]']}
    whole.stack().up(**OPTIONS, **{SHOWN: BOUND})
    its = told(whole)
    assert [(p["host_ip"], p["published"], p["target"]) for p in its["a-server"]["ports"]] == [("127.0.0.9", "9123", 8080), *(("127.0.0.9", str(p), p) for p in range(17840, 17872))]
    assert its[SHOWN]["command"][-6:-1] == ["--at=127.0.0.9", "--at-port=9123", "--open", "--named=vpn.box", "--named=.x.example"]


def test_INST_157_SEC_124_STK_36_the_sign_in_alone_is_published_and_its_secrets_are_in_files_of_roots_alone(whole):
    whole.stack().up(**{**OPTIONS, "environment": "HTTPS_PROXY=http://p:1\nno_proxy=x\nMINE=of-nina\n"}, **{SHOWN: SIGNED})
    its = told(whole)
    assert its["a-server"] == {"networks": {"signed": {}}} and its[SHOWN]["environment"] == {"SANDBOX_WEB_SUBDOMAINS": "1"} and "--named=box.example.com" in its[SHOWN]["command"]
    assert its["sign-in"] == {"command": ["--config=/run/sign-in/settings.cfg", "--cookie-expire=1h", "--banner=a $HOME"], "environment": {"HTTPS_PROXY": "http://p:1", "no_proxy": "x"},
                              "ports": [{"published": "4443", "target": 4180, "protocol": "tcp"}]}
    import tomllib
    files = {f.name: (f.read_text(), f.stat().st_mode & 0o777) for f in (whole.kept / "sign-in").iterdir()}
    assert {m for _, m in files.values()} == {0o400} and files["certificate"][0] == "of-the-certificate\n" and files["key"][0] == "of-the-key\n" and set(files) == set(stack.GIVEN)
    settings = tomllib.loads(files["settings"][0])
    assert settings["client_secret"] == SIGNED["sign_in"]["client_secret"] and settings["email_domains"] == ["example.org"] and settings["cookie_domains"] == [".box.example.com"] and settings["upstream_timeout"] == "200s" and settings["upstreams"] == ["http://a-server.:8080/"]
    assert (settings["http_address"], settings["https_address"]) == ("", "0.0.0.0:4180") and settings["redirect_url"] == "https://box.example.com/oauth2/callback"
    elsewhere = (whole.tmp / "stage/options.yml").read_text() + (whole.kept / "options.json").read_text() + json.dumps(whole.stack().status()) + json.dumps(whole.calls())
    assert not [s for s in ("secret", "of-the-cookie", "of-the-client", "of-the-key", "of-the-certificate", "of-nina") if s in elsewhere]
    whole.stack().up()  # as at a boot: by what is kept
    assert told(whole) == its
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    assert not list((whole.kept / "sign-in").iterdir()), "the secrets are kept though there is no sign-in any more"


def test_a_renewed_certificate_makes_the_sign_in_anew_and_nothing_changed_makes_none(whole, mounted):
    for cert in ("a", "a", "b"):
        whole.stack(binding=True).up(**OPTIONS, **{SHOWN: {"sign_in": {**SIGNED["sign_in"], "tls_cert": cert}}})
    first, same, renewed = whole.calls()
    assert not made_anew(same, first, "sign_in") and made_anew(renewed, same, "sign_in") and not made_anew(renewed, same, SHOWN)
    assert [p for p in mounted if "sign-in." in p]
    whole.stack(binding=True).up(**OPTIONS, **{SHOWN: LOOPBACK})
    assert not [p for p in mounted if "sign-in." in p], "the sign-in's secrets stay mounted without it"


@pytest.mark.parametrize("without, gone", [([SHOWN], {SHOWN, "a-server", "sign-in"}), ([A_DRIVER], {A_DRIVER, "sign-in"}), ([SHOWN, A_DRIVER], {SHOWN, "a-server", "sign-in", A_DRIVER})])
def test_INST_26_INST_54_a_skipped_drivers_containers_are_left_out_also_at_a_boot(whole, without, gone):
    options = {**OPTIONS, "without": without}
    whole.stack().up(**options, **({} if SHOWN in without else {SHOWN: LOOPBACK}))
    whole.stack().up()
    assert {name for name, its in told(whole).items() if its is None} == gone
    assert set(whole.stack().status()["containers"]) == set(whole.config["services"]) - gone
    assert "no container" in refused(lambda: whole.stack().restart(without[0]))


WRONG_WEB = {"no address": {"address": "vpn.box"}, "another machine's": {"address": "192.0.2.10"}, "not as it is written": {"address": "127.0.0.01"}, "a port of the kernel's": {"port": 80}, "past the last": {"port": 65536}, "a service's": {"port": 17810},
             "a demo's": {"port": 17843}, "a text": {"port": "8787"}, "a switch": {"port": True}, "a name with a space": {"names": ["a b"]}, "a line break": {"names": ["x\ny"]}, "an option": {"names": ["--x"]}, "no list": {"names": "x"}, "no switch": {"demo_ports": 1},
             "a field more": {"volumes": []}, "both ways": {"sign_in": {}}}
WRONG_SIGN_IN = {"a flag that says who may": {"flags": ["--email-domain=*"]}, "one without a value": {"flags": ["--cookie-expire"]}, "one with a line break": {"flags": ["--banner=a\nb"]}, "no flag": {"flags": ["cookie-expire=1h"]}, "no text": {"flags": [1]}, "every domain": {"domain": "*"},
                 "an address for a name": {"host": "https://x"}, "a port of the kernel's": {"port": 443}, "a secret with a line break": {"cookie_secret": "a\nb"}, "an empty one": {"client_id": ""}, "no file": {"tls_key": 1}, "one too long": {"tls_cert": "x" * (stack.BIG + 1)}, "a field more": {"upstream": "x"}}


@pytest.mark.parametrize("reached", [*({**LOOPBACK, **w} for w in WRONG_WEB.values()), *({"sign_in": {**SIGNED["sign_in"], **w}} for w in WRONG_SIGN_IN.values()), {"sign_in": {k: v for k, v in SIGNED["sign_in"].items() if k != "tls_key"}}, {"address": "127.0.0.1"}, {}],
                         ids=[*WRONG_WEB, *(f"sign-in, {w}" for w in WRONG_SIGN_IN), "a certificate without its key", "fields missing", "nothing"])
def test_SEC_122_SEC_77_a_web_option_that_is_not_to_be_is_refused_and_nothing_is_another(whole, reached):
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    before = kept(whole)
    said = refused(lambda: whole.stack().up(**OPTIONS, **{SHOWN: reached}))
    assert f"the option {SHOWN}: " in said and not [s for s in ("of-the-cookie", "of-the-key") if s in said], said
    assert kept(whole) == before and len(whole.calls()) == 1


@pytest.mark.parametrize("flags", [["--shown-port"], [["--shown-port"]], [["--shown-port", "1", "2"]], [["--yes", "1"]], [["--upstream", "x"]], [["--shown-port", 1]], [["--shown-port", "a\nb"]], [["--mount", "/a\x1b[2J"]], [["--mount", "/a\x7f"]], [["--mount", "/" + "x" * 20_000]], [["--shown-port", "1"]] * 201, [[["--shown-port"], "1"]]], ids=lambda f: json.dumps(f)[:40])
def test_SEC_122_flags_that_are_none_of_install_shs_are_refused(whole, flags):
    assert "the option flags: " in refused(lambda: whole.stack().up(**{**OPTIONS, "flags": flags}, **{SHOWN: LOOPBACK})) and whole.calls() == []


@pytest.mark.parametrize("without", [["agent"], ["a-server"], ["nobodys"], [[SHOWN]]])
def test_SEC_122_nothing_but_a_drivers_containers_is_left_out(whole, without):
    assert "the option without: " in refused(lambda: whole.stack().up(**{**OPTIONS, "without": without}, **{SHOWN: LOOPBACK})) and whole.calls() == []


# --- the images and the authorities (STK-05, STK-16, STK-40, SEC-122) ------------------------------------------------

DIGESTS = {name: "sha256:" + n * 64 for name, n in (("claude-sandbox-services", "a"), ("claude-sandbox-runs", "b"), ("claude-sandbox-drivers", "c"), ("claude-sandbox-web-server", "d"))}


def test_STK_05_each_image_is_fetched_by_its_digest_from_the_files_registry_and_has_its_name_from_then_on(whole):
    whole.says.update(image=(1, "", "Error: No such image: x\n"), pull=(0, "", ""), tag=(0, "", ""))
    whole.stack().up(**{**OPTIONS, "images": DIGESTS}, **{SHOWN: LOOPBACK})
    refs = {name: f"ghcr.io/ssvenb/{name}@{digest}" for name, digest in DIGESTS.items()}
    assert [c[0] for c in whole.calls("pull")] == [["pull", "--quiet", ref] for ref in refs.values()]
    assert [c[0] for c in whole.calls("tag")] == [["tag", ref, name] for name, ref in refs.items()]
    assert whole.stack().status()["options"]["images"] == DIGESTS and "--from-archive" in told(whole)[SHOWN]["command"]
    whole.stack().up()
    whole.stack().restart("agent")
    assert len(whole.calls("pull")) == len(DIGESTS) and len(whole.calls("tag")) == len(DIGESTS), "at a boot or a restart something is fetched"
    whole.says["image"] = (0, "sha256:1\n", "")
    whole.stack().up(**{**OPTIONS, "images": DIGESTS}, **{SHOWN: LOOPBACK})
    assert len(whole.calls("pull")) == len(DIGESTS), "one that is there is fetched"


def test_STK_05_where_one_cannot_be_fetched_no_name_leads_elsewhere_and_nothing_is_another(whole):
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    before = kept(whole)
    whole.says.update(image=(1, "", "Error: No such image: x\n"), **{f"ghcr.io/ssvenb/claude-sandbox-runs@{DIGESTS['claude-sandbox-runs']}": (1, "", "Error response from daemon: manifest unknown\n")}, pull=(0, "", ""))
    whole.says = dict(sorted(whole.says.items(), key=lambda one: one[0] in ("pull", "image")))  # the first that fits counts
    said = refused(lambda: whole.stack().up(**{**OPTIONS, "images": DIGESTS}, **{SHOWN: LOOPBACK}), api.DockerFailed)
    assert "claude-sandbox-runs" in said and "manifest unknown" in said and kept(whole) == before and whole.calls("tag") == [] and len(whole.calls()) == 1


def test_STK_05_SEC_122_what_the_image_has_of_its_own_is_asked_of_the_one_that_was_fetched_before_any_name_leads_to_it(whole):
    """Regression: the runs' image was asked by its name before it was fetched, so that nothing was installed out of the archive where it was not there yet."""
    (whole.home / "refs").mkdir()
    mounts, ref = [{"path": str(whole.home / "refs"), "source": str(whole.home / "refs"), "write": False}], f"ghcr.io/ssvenb/claude-sandbox-runs@{DIGESTS['claude-sandbox-runs']}"
    whole.says.update(image=(1, "", "Error: No such image: x\n"), pull=(0, "", ""), tag=(0, "", ""))
    whole.image = [str(whole.home / "refs")]
    before = kept(whole)
    assert "has something of its own there" in refused(lambda: whole.stack().up(**{**OPTIONS, "images": DIGESTS, "mounts": mounts}, **{SHOWN: LOOPBACK}))
    assert kept(whole) == before and whole.calls("tag") == [] == whole.calls()
    whole.image = []
    whole.stack().up(**{**OPTIONS, "images": DIGESTS, "mounts": mounts}, **{SHOWN: LOOPBACK})
    every = [json.loads(line)[0] for line in (whole.docker.parent / "calls").read_text().splitlines()]
    [asked] = [n for n, argv in enumerate(every) if argv[0] == "run"][1:]
    assert ref in every[asked] and max(n for n, argv in enumerate(every) if argv[0] == "pull") < asked < min(n for n, argv in enumerate(every) if argv[0] == "tag")


@pytest.mark.parametrize("images", [{"claude-sandbox-services": "latest"}, {"claude-sandbox-services": DIGESTS["claude-sandbox-services"] + "\n"}, {"claude-sandbox-services": 7}, {"claude-sandbox-other": DIGESTS["claude-sandbox-runs"]},
                                    {"quay.io/x": DIGESTS["claude-sandbox-runs"]}, {"claude-sandbox-runs": f"docker.io/library/x@{DIGESTS['claude-sandbox-runs']}"}], ids=str)
def test_SEC_122_an_image_that_is_not_to_be_is_refused(whole, images):
    assert "the option images: " in refused(lambda: whole.stack().up(**{**OPTIONS, "images": images}, **{SHOWN: LOOPBACK})) and whole.calls() == whole.calls("pull") == []


@pytest.mark.parametrize("bundle", ["a\0b", "\ud800", "x" * (stack.BUNDLE + 1)], ids=["a NUL", "no text", "too long"])
def test_SEC_122_authorities_that_are_no_bundle_are_refused(whole, bundle):
    assert "the option authorities: " in refused(lambda: whole.stack().up(**{**OPTIONS, "authorities": bundle}, **{SHOWN: LOOPBACK})) and whole.calls() == []


def test_STK_40_STK_16_root_keeps_the_account_and_the_authorities_that_each_container_is_handed(whole):
    whole.stack().up(**OPTIONS, **{SHOWN: SIGNED})
    assert (whole.kept / "passwd").read_text().splitlines()[1:] == [f"sandbox:x:{ME}:{os.getgid()}::/home/sandbox:/bin/sh"]
    assert {(whole.kept / name).read_text() for name in ("authorities.crt", "sign-in/authorities")} == {OPTIONS["authorities"]}


def test_STK_16_where_the_host_has_no_store_debians_authorities_hold_and_every_other_mount_stays(whole):
    before = {name: [v["target"] for v in its.get("volumes") or []] for name, its in whole.config["services"].items()}
    whole.stack().up(**{**OPTIONS, "authorities": ""}, **{SHOWN: LOOPBACK})
    text = (whole.tmp / "stage/options.yml").read_text()
    lacks = {name for name, its in before.items() if "/etc/ssl/certs/ca-certificates.crt" in its}
    assert lacks == {*api.SERVICES, "user-executor", "sweep", SHOWN, A_DRIVER} and text.count("!override") == len(lacks) and "authorities.crt" not in text
    services = json.loads(text.replace("!override ", "").replace("!reset ", ""))["services"]
    assert {name: [v["target"] for v in services[name]["volumes"]] for name in lacks} == {name: [at for at in before[name] if not at.startswith("/etc/ssl/")] for name in lacks}


def test_STK_27_options_of_roots_program_of_before_are_none(world):
    (world.kept / "options.json").write_text(json.dumps({"mounts": [], "without": [SHOWN], "flags": []}))
    assert "./install.sh" in refused(world.stack().up) and world.calls() == []


def test_STK_28_a_stack_with_the_web_driver_is_told_how_it_is_reached(whole):
    assert f"the option {SHOWN} is missing" in refused(lambda: whole.stack().up(**OPTIONS)) and whole.calls() == []


@pytest.fixture
def late(whole, monkeypatch):
    """The stack brought up as at a boot while the web UI's address is not there: the addresses that are, to change."""
    there = {"127.0.0.9"}
    monkeypatch.setattr(stack, "is_there", lambda address: address in there)
    whole.stack().up(**OPTIONS, **{SHOWN: BOUND})
    assert whole.stack().follow() is False
    there.clear()
    whole.stack().up()
    return there


def test_STK_31_a_web_server_whose_address_is_not_there_at_a_boot_is_left_out_and_follows_it_alone(whole, capsys, late):
    argv = whole.calls()[-1][0]
    names = argv[argv.index("--remove-orphans") + 1:]
    assert "a-server" not in names and {SHOWN, "agent", "sandbox"} <= set(names)
    whole.stack().up()
    said = capsys.readouterr().err
    assert said.count("a-server") == 1 and "127.0.0.9" in said, said
    late.add("127.0.0.9")
    assert whole.stack().follow() is True
    argv = whole.calls()[-1][0]
    assert argv[argv.index("up"):] == ["up", "--detach", "--no-build", "--pull", "never", "--no-deps", "a-server"], "another container than the web server is brought up"
    done = len(whole.calls())
    assert whole.stack().follow() is False and len(whole.calls()) == done


def test_STK_31_USR_22_while_the_address_is_missing_nothing_is_brought_up(whole, late):
    """Regression: the whole stack was, every 20 s, and the user's executor made anew each time a file it has mounted was replaced."""
    done = len(whole.calls())
    assert whole.stack().follow() is False and len(whole.calls()) == done


def test_STK_31_INST_151_containers_that_made_way_stay_away_though_the_address_is_there(whole, late):
    """Regression: the broker brought them back while install-host.sh installed what is installed beside no container."""
    late.add("127.0.0.9")
    (whole.tmp / "stage" / stack.DOWN).touch()
    done = len(whole.calls())
    assert whole.stack().follow() is False and len(whole.calls()) == done


def test_STK_35_the_sign_ins_image_is_fetched_before_anything_is_another_and_never_at_a_boot(whole, capsys):
    image = whole.config["services"]["sign-in"]["image"]
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    before = kept(whole)
    whole.says.update(image=(1, "", "Error: No such image: x\n"), pull=(1, "", "Error response from daemon: dial tcp: i/o timeout\n"))
    said = refused(lambda: whole.stack().up(**OPTIONS, **{SHOWN: SIGNED}), api.DockerFailed)
    assert image in said and "i/o timeout" in said and kept(whole) == before and len(whole.calls()) == 1
    whole.says["image"] = (0, "sha256:1\n", "")
    whole.stack().up(**OPTIONS, **{SHOWN: SIGNED})
    whole.says["image"], asked = (1, "", "Error: No such image: x\n"), len(whole.calls("pull"))
    whole.stack().up()
    argv = whole.calls()[-1][0]
    assert "sign-in" not in argv[argv.index("--remove-orphans"):] and "a-server" in argv and len(whole.calls("pull")) == asked
    assert image in capsys.readouterr().err and told(whole)["a-server"] == {"networks": {"signed": {}}}, "published without the sign-in"


def test_a_port_that_moves_from_one_container_of_the_stack_to_another_is_not_taken(whole):
    whole.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    its = container("claude-sandbox-a-server-1")
    its["HostConfig"] = {"PortBindings": {"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8787"}]}}
    whole.containers, whole.taken = [its], {8787}
    whole.stack().up(**OPTIONS, **{SHOWN: {"sign_in": {**SIGNED["sign_in"], "port": 8787}}})
    whole.containers = []
    assert "port 8787 of 0.0.0.0, the sign-in container's, is taken" in refused(lambda: whole.stack().up(), api.DockerFailed)


def test_STK_06_the_sign_in_is_ready_while_it_answers_at_its_port():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Answers(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/ping" else 404)
            self.end_headers()

        def log_message(self, *_):
            pass
    server = HTTPServer(("127.0.0.1", 0), Answers)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    assert stack.pings(server.server_port) is True
    server.shutdown(), server.server_close()
    assert stack.pings(server.server_port) is False


def test_STK_31_the_broker_tries_again_and_says_a_failure_once(monkeypatch, capsys):
    import broker
    did = iter([api.DockerFailed("no"), api.DockerFailed("no"), True, KeyboardInterrupt()])

    class Its:
        def follow(self):
            one = next(did)
            if isinstance(one, BaseException):
                raise one
            return one
    b = broker.Broker({ME}, broker.Sources([]))
    monkeypatch.setattr(b, "stack", lambda uid: Its())
    monkeypatch.setattr(b, "TRIES", 0)
    with pytest.raises(KeyboardInterrupt):
        b.follow_stack()
    said = capsys.readouterr().err
    assert said.count("failed: no") == 1 and "succeeded" in said
