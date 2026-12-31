"""src/broker/stack.py: root's part of the services' stack, with Docker stood in for (`docker`: a program that says what the test does and notes how it was
started) and this user in root's place. What it does on a real Docker, as root: tests/real/acceptance/stack/test_stack.py."""
import base64
import hashlib
import hmac
import json
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import mounts  # noqa: E402
import sandbox_api as api  # noqa: E402
import stack  # noqa: E402
from support.standins import A_DRIVER, A_PUBLISHED_DRIVER as SHOWN, DRIVERS  # noqa: E402

ME = os.getuid()
OTHERS = {"without": [SHOWN], "flags": [], "authorities": "the authorities\n"}  # the options that most tests are not about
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
if words[0] == "exec":  # a program of the sandbox's own in one of its containers, by its path
    with open(here + "/handed", "a") as f:
        f.write(sys.stdin.read() + "\n")
    status, out, err = json.load(open(here + "/says"))[words[-1]]
    sys.stdout.write(out); sys.stderr.write(err); sys.exit(status)
said = json.load(open(here + "/says"))
for key, (status, out, err) in said.items():
    if key in words:
        sys.stdout.write(out); sys.stderr.write(err); sys.exit(status)
''' % sys.executable


class World:
    """The user's home, the stack's volume and root's files, the template rendered for this user with the stand-in drivers; `.says[word]` (status, stdout, stderr) of a docker command with that word."""

    def __init__(self, tmp):
        self.tmp, self.home, self.docker = tmp, tmp / "home", tmp / "bin/docker"
        self.volume = tmp / "volume/_data"
        self.home.mkdir()
        self.kept = tmp / "lib" / str(ME)  # where root keeps the keys and the options
        (self.kept / "certificates").mkdir(parents=True)
        self.key, self.environment = self.kept / "service.key", self.kept / "environment"
        for name, text in {"service.key": "key", "environment": "SANDBOX_HOST_NAME=box\n", "options.json": json.dumps({"certificates": {}, **OTHERS}), "passwd": "its", "authorities.crt": OTHERS["authorities"]}.items():
            (self.kept / name).write_text(text)
        self.template, self.file = tmp / "root/compose.yml", tmp / "etc/claude-sandbox/compose.yml"
        for file in (self.template, self.file):
            file.parent.mkdir(parents=True, mode=0o755)
        self.rendered()
        self.file.write_text("# of before\n" + self.template.read_text())
        self.file.chmod(0o600)
        for folder in (tmp, tmp / "etc", self.file.parent, tmp / "lib", self.kept, self.template.parent):
            folder.chmod(0o755)
        self.docker.parent.mkdir()
        self.docker.write_text(DOCKER)
        self.docker.chmod(0o755)
        self.says, self.containers = {}, []

    def rendered(self, version="", user=ME):
        """The template as install-host.sh leaves it, of a release's archive where there is a version."""
        self.template.write_text(stack.render(TEMPLATE, user, os.getgid(), "10.77.0.0/16", version, DRIVERS))
        self.template.chmod(0o644)

    def stack(self, uid=ME, **how):
        (self.docker.parent / "says").write_text(json.dumps({"version": (0, "28.0.4\n", ""), **self.says}))
        (self.docker.parent / "containers").write_text(json.dumps(self.containers))
        return stack.Stack(uid, **{"kept": str(self.tmp / "lib"), "file": str(self.file), "template": str(self.template), "docker": str(self.docker), "owner": ME, "top": str(self.tmp), **how})

    def told(self) -> dict:
        """The containers of the compose file as it is now, as Docker Compose reads it."""
        import yaml
        text = self.file.read_text()
        assert "${" not in text.replace("$$", "") and not re.search("@[A-Z_]+@", text), "STK-02: something in it is still to be said"
        return yaml.safe_load(text.replace("$$", "$"))["services"]

    def mounted(self) -> dict:
        """{container: what of its label has Compose make it anew, where a file of root's is another}"""
        return {name: its["labels"]["claude-sandbox.mounted"] for name, its in self.told().items() if "claude-sandbox.mounted" in its["labels"]}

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
def world(tmp_path):
    return World(tmp_path)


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
    assert agent["user"] == "1234:1235" and agent["environment"]["HOME"] == "/home/sandbox" and set(re.findall("@[A-Z_]+@", text)) == {"@LOG_LEVEL@", "@MOUNTED_FILES@"}
    assert [v["target"] for v in agent["volumes"]][-2:] == ["/home/sandbox/.local/state/claude-sandbox/agent", "/home/sandbox/.local/state/claude-sandbox/agent/homes"]
    assert {name: n["ipam"]["config"][0]["subnet"] for name, n in found["networks"].items()} == {"services": "10.77.255.240/28", "pages": "10.77.255.224/28", "signed": "10.77.255.208/28", "front": "10.77.255.192/28"}
    assert found["services"][SHOWN]["command"][-1] == "10.77.255.224/28", "the driver is told another network than the one it shares with its server"
    assert found["x-claude-sandbox-version"] >= 1


def test_STK_38_each_container_runs_the_image_of_its_boundary_and_the_sandbox_service_knows_the_others_names():
    import yaml
    services = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]
    assert {services[n]["image"] for n in api.SERVICES} == {"claude-sandbox-services"} and services["jobs"]["image"] == "claude-sandbox-runs"
    assert {services[n]["image"] for n in ("sweep", SHOWN, A_DRIVER)} == {"claude-sandbox-drivers"}
    assert sorted(services["sandbox"]["environment"]["CLAUDE_SANDBOX_BESIDE"].split(",")) == sorted(set(services) - set(api.SERVICES))  # SBX-46


def test_SVC_11_SEC_94_the_directory_above_a_services_own_is_the_users_and_nobodys_to_write():
    import yaml
    services = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]
    state = "/home/sandbox/.local/state/claude-sandbox"
    assert all(f"{state}:uid=1234,gid=1235,mode=0500" in services[n]["tmpfs"] and "/tmp" in services[n]["tmpfs"] for n in api.SERVICES)
    assert f"{state}/agent:uid=1234,gid=1235,mode=0500" in services["sandbox"]["tmpfs"]


@pytest.mark.parametrize("version, tag, asked", [("", "", "never"), ("0.1.0", "0.1", "always"), ("12.3.45", "12.3", "always")])
def test_STK_05_a_releases_images_are_named_by_its_minor_and_a_clones_alone(version, tag, asked):
    """The sign-in's by its digest either way, fetched only where the machine has it not."""
    import yaml
    services = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", version, DRIVERS))["services"]
    sign_in = services.pop("sign-in")
    assert "@sha256:" in sign_in["image"] and not sign_in["image"].startswith("ghcr.io/ssvenb") and sign_in["pull_policy"] == "missing"
    assert {s["pull_policy"] for s in services.values()} == {asked}
    names = {s["image"] for s in services.values()}
    assert {n.rpartition("/")[2].partition(":")[0] for n in names} == {"claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server"}
    assert all(n == (f"ghcr.io/ssvenb/{n.rpartition('/')[2].partition(':')[0]}:{tag}" if version else n.partition(":")[0]) and (version or "/" not in n) for n in names)


@pytest.mark.parametrize("version", ["0.1", "main", "0.1.0\n  x: y", "0.1.0-rc.1"])
def test_STK_05_what_is_no_version_of_a_release_is_refused(version):
    refused(lambda: stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", version, DRIVERS))


def test_STK_02_no_file_is_made_for_root():
    refused(lambda: stack.render(TEMPLATE, "0", "1000", "10.77.0.0/16", drivers=DRIVERS))


# What a manifest may not say (SEC-146): (how the published driver's is changed, how the other's is, what the message says beside the manifest's path).
OTHER = {"command": ["main.py"], "networks": ["services"]}
REFUSED = {
    **{f"a container called {name}": (None, lambda o, name=name: o["containers"].update({name: OTHER}), f"containers: {name}: the stack has one of that name itself")
       for name in ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll", "sweep", "jobs")},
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
    return subprocess.run([sys.executable, "-I", "-B", stack.__file__, "render", str(template), "1000", "1000", "10.77.0.0/16", ""], capture_output=True, text=True, check=False)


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
    for file in (world.template, world.file):
        file.write_text(file.read_text().replace(f'"{ME}:{os.getgid()}"', '"0:0"'))
        assert "no ordinary user" in refused(world.stack().up)
    assert world.calls() == []


@pytest.mark.parametrize("wrong", ["a link", "others' to write", "none"])
def test_SEC_108_a_template_that_is_not_roots_alone_is_refused_and_the_file_stays(world, wrong):
    before = world.file.read_text()
    if wrong == "others' to write":
        world.template.chmod(0o646)
    else:
        world.template.rename(world.tmp / "aside")
        if wrong == "a link":
            world.template.symlink_to(world.tmp / "aside")
    refused(world.stack().up)
    assert world.file.read_text() == before and world.calls() == []


# --- up, restart, status ---------------------------------------------------------------------------------

@pytest.mark.parametrize("version, pull", [("", []), ("0.1.0", ["--pull", "missing"])])
def test_STK_08_STK_06_up_is_composes_with_roots_file_alone_and_no_update(world, monkeypatch, version, pull):
    """Of a release an image is fetched only where the machine has it not; a clone's are never asked for, as the file says."""
    for name in ("COMPOSE_FILE", "DOCKER_HOST", "COMPOSE_PROJECT_NAME", "CLAUDE_SANDBOX_LOG"):
        monkeypatch.setenv(name, "planted")
    world.rendered(version)
    world.stack().up()
    [(argv, env, cwd)] = world.calls()
    assert argv == ["compose", "--file", str(world.file), "up", "--detach", "--quiet-pull", *pull, "--remove-orphans"]
    assert set(env) - {"LC_CTYPE"} == {"PATH", "HOME", "LANG", "DOCKER_CLI_HINTS"} and cwd == "/"
    assert world.file.stat().st_mode & 0o777 == 0o600 and [f.name for f in world.file.parent.iterdir()] == ["compose.yml"]
    world.stack().restart("poll")
    assert world.calls()[-1][0] == [*argv[:-1], "--no-deps", "--force-recreate", "poll"]


@pytest.mark.parametrize("text, level", [("CLAUDE_SANDBOX_LOG=debug\n", "debug"), ("CLAUDE_SANDBOX_LOG=$(evil)\n", ""), ("CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=x\n", ""),
                                         ("X=CLAUDE_SANDBOX_LOG=debug\nCLAUDE_SANDBOX_LOG=debug more\n", "")])
def test_SVC_07_INST_95_of_the_users_environment_file_the_word_debug_alone_is_in_the_compose_file(world, text, level):
    world.environment.write_text(f"SECRET=of-nina\n{text}")
    world.stack().up()
    assert {(s["environment"]["CLAUDE_SANDBOX_LOG"], s["labels"]["claude-sandbox.log"]) for n, s in world.told().items() if n in api.SERVICES} == {(level, level)}
    assert "of-nina" not in world.file.read_text() + json.dumps(world.calls())


def test_STK_08_restart_is_of_one_container_of_the_file(world):
    world.stack().up()
    assert "no container 'a-server' (it has: a-driver, agent," in refused(lambda: world.stack().restart("a-server")) and len(world.calls()) == 1


def test_STK_08_status_says_of_each_container_what_docker_does_and_of_the_options_no_secret(world):
    """Ready: it runs, and its health check says so."""
    world.stack().up()
    world.containers = [container("claude-sandbox-agent-1"), container("claude-sandbox-poll-1"), container("claude-sandbox-jobs-1", running=False)]
    for c, health in zip(world.containers, ("healthy", "starting", "healthy")):
        c["State"]["Health"] = {"Status": health}
    its = {"since": "2026-12-25T10:00:00Z", "image": "sha256:1"}
    said = world.stack().status()
    assert (said["template"], said["docker"], said["options"]) == (int(stack.VERSION.search(TEMPLATE)[1]), "28.0.4", {"certificates": {}, **OTHERS})
    assert set(said["containers"]) == {*api.SERVICES, "jobs", "sweep", A_DRIVER}, "those of a driver that is left out are none of it"
    assert {n: said["containers"][n] for n in ("agent", "poll", "jobs", "sweep")} == {"agent": {"running": True, "ready": True, **its}, "poll": {"running": True, "ready": False, **its}, "jobs": {"running": False, "ready": False, **its},
                                                                                       "sweep": {"running": False, "ready": False, "since": None, "image": None}}


@pytest.mark.parametrize("err, said", [("Error response from daemon: failed to bind host port 127.0.0.1:17810/tcp: address already in use", "failed to bind host port 127.0.0.1:17810/tcp"), ("a\nb\nc\nd\ne\nf", "b\nc\nd\ne\nf")])
def test_STK_06_what_compose_fails_with_is_said(world, err, said):
    world.says["up"] = (1, "", err)
    assert said in refused(world.stack().up, api.DockerFailed)


# --- whose a container is (SEC-121) -------------------------------------------------------------------------

# What has the project's label and is none of the stack's.
STRANGERS = {"another number than its name's": container("claude-sandbox-agent-2", container_number="1"), "number 0": container("claude-sandbox-agent-0"), "number 0 in its label alone": container("claude-sandbox-agent-2", container_number="0"),
             "number 00": container("claude-sandbox-agent-00"), "a zero in front": container("claude-sandbox-agent-01"),
             "a one-off under a service's name": container("claude-sandbox-agent-1", oneoff="True"), "without a hash": container("claude-sandbox-agent-1", config_hash=None),
             "another name": container("mine", service="agent", container_number="1"), "another service's name": container("claude-sandbox-poll-1", service="agent"),
             "half made": container("0123456789ab_claude-sandbox-agent-1", service="agent"), "the project's label alone": container("claude-sandbox-agent-1", service=None, container_number=None, oneoff=None, config_hash=None),
             "a name with a letter more": container("claude-sandbox-agent-1x", service="agent", container_number="1"), "no number": container("claude-sandbox-agent-", container_number="")}


@pytest.mark.parametrize("which", STRANGERS)
@pytest.mark.parametrize("running", [True, False])
def test_SEC_121_what_has_the_projects_label_alone_is_never_counted_and_never_touched(world, which, running):
    world.stack().up()
    stranger = {**STRANGERS[which], "Id": "stranger", "State": {**STRANGERS[which]["State"], "Running": running}}
    own = [container(f"claude-sandbox-{n}-1") for n in ("agent", "poll") if f"/claude-sandbox-{n}-1" != stranger["Name"]]
    world.containers = [stranger, *own, container("widget-agent-1", project="widget"), container("claude-sandbox-agent-3", project=None)]
    said = world.stack().status()["containers"]
    assert {n: said[n]["running"] for n in ("agent", "poll", "jobs")} == {**{n: f"/claude-sandbox-{n}-1" != stranger["Name"] for n in ("agent", "poll")}, "jobs": False}
    for op in (lambda s: s.up(), lambda s: s.restart("poll")):
        op(world.stack())
    assert len(world.there()) == len(world.containers) and world.calls("rm") + world.calls("stop") == []


def test_SEC_121_of_two_that_pass_for_one_services_the_first_by_its_number_counts(world):
    world.stack().up()
    world.containers = [container("claude-sandbox-agent-10"), container("claude-sandbox-agent-2"), container("claude-sandbox-agent-1", running=False)]
    assert world.stack().status()["containers"]["agent"]["running"] is False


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

OWN = [container("claude-sandbox-agent-1"), container("claude-sandbox-poll-1", running=False)]


def test_INST_151_the_services_are_told_to_end_and_removed_where_that_is_asked_for_and_nobody_elses(world):
    world.containers = [*OWN, container("mine", running=False), container("somebodys", running=False, project=None)]
    assert world.stack().make_way() is True and len(world.there()) == 4 and world.calls("rm") + world.calls("stop") == []
    assert world.stack().make_way(remove=True) is True and world.there() == ["mine", "somebodys"]
    ids = ["id-of-claude-sandbox-poll-1", "id-of-claude-sandbox-agent-1"]
    assert [c[0] for c in world.calls("stop") + world.calls("rm")] == [["stop", *ids], ["rm", "--force", *ids]]


@pytest.mark.parametrize("other", [container("sandbox-0a1b2c", project=None), STRANGERS["another name"]], ids=["a run's", "one with the project's label alone"])
def test_INST_15_beside_any_other_container_that_runs_nothing_is_touched(world, other):
    world.containers = [*OWN, other]
    assert world.stack().make_way() is False and world.stack().make_way(remove=True) is False
    assert len(world.there()) == 3 and world.calls("rm") + world.calls("stop") == []


def test_INST_15_one_that_was_started_while_the_services_were_removed_holds_it_back(world, monkeypatch):
    world.containers = OWN
    s, real = world.stack(), stack.Stack.run

    def run(self, argv, *more):
        said = real(self, argv, *more)
        if argv[0] == "rm":
            (world.docker.parent / "containers").write_text(json.dumps([container("sandbox-0a1b2c", project=None)]))
        return said
    monkeypatch.setattr(stack.Stack, "run", run)
    assert s.make_way(remove=True) is False


def test_INST_150_a_docker_that_does_not_run_has_no_container_that_holds_back(world):
    world.says["version"] = (1, "", "Cannot connect to the Docker daemon")
    assert world.stack().make_way(remove=True) is True


def test_INST_15_with_no_container_at_all_the_look_at_them_is_the_last_thing_asked(world):
    assert world.stack().make_way(remove=True) is True
    assert [json.loads(line)[0][0] for line in (world.docker.parent / "calls").read_text().splitlines()][-1] == "ps"


def test_what_the_programs_words_do(monkeypatch):
    """make-way's answer is its exit status; what goes wrong is said, with status 1, so that nothing is restarted."""
    asked = []
    for answer, status in ((True, 0), (False, 1), (api.DockerFailed("no"), "claude-sandbox's stack: no")):
        def make_way(self, remove=False, answer=answer):
            asked.append(remove)
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(stack.Stack, "make_way", make_way)
        for words in (["make-way"], ["make-way", "remove"]):
            with pytest.raises(SystemExit) as e:
                stack.main(words)
            assert e.value.code == status
    assert asked == [False, True] * 3
    for words in ([], ["up"], ["back"], ["make-way", "x"]):
        with pytest.raises(SystemExit, match="usage: "):
            stack.main(words)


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
    world.stack().restart("poll")
    assert not world.key.exists()


def test_SEC_125_the_token_is_the_drivers_and_docker_is_not_asked_for_it(world):
    assert "run ./install.sh" in refused(world.stack().token)
    world.stack().up()
    before = (world.docker.parent / "calls").read_text()
    assert world.stack().token() == signed(b"key", "driver") and (world.docker.parent / "calls").read_text() == before
    assert "run ./install.sh" in refused(world.stack(uid=ME + 1).token), "another user is given it"


def test_SEC_124_no_key_and_no_token_is_in_what_compose_is_told(world):
    world.stack().up()
    said = (world.docker.parent / "calls").read_text() + world.file.read_text() + json.dumps(world.stack().status())
    assert not [name for name in ("driver", "executor") if signed(b"key", name).rpartition(".")[2] in said]


# --- the stack's volume (STK-21, STK-22, SEC-128) -----------------------------------------------------------

def test_STK_21_the_volume_is_made_where_it_is_missing_with_its_owners_label_and_the_users_own_directories(world):
    old = os.umask(0o002)
    try:
        world.stack().up()
    finally:
        os.umask(old)
    assert [c[0] for c in world.calls("volume")] == [["volume", "create", "--label", f"claude-sandbox.owner={ME}", f"claude-sandbox-{ME}"], ["volume", "inspect", "--format", "{{.Mountpoint}}", f"claude-sandbox-{ME}"]]
    assert world.volume.stat().st_mode & 0o777 == 0o700 and not list(world.home.iterdir())
    made = {str(p.relative_to(world.volume)): (p.stat().st_mode & 0o777, p.stat().st_uid) for p in world.volume.rglob("*")}
    assert made == dict.fromkeys(("state", *(f"state/{n}" for n in ("sessions", "runs", "volumes", "homes", "agent", "credentials", "plugin-data", "credproxy", "delegation")), "workspaces", "data"), (0o700, ME))
    (world.volume / "state/agent/kept").touch()
    (world.volume / "state/agent").chmod(0o750)
    world.stack().up()
    assert (world.volume / "state/agent/kept").exists() and (world.volume / "state/agent").stat().st_mode & 0o777 == 0o750


@pytest.mark.parametrize("which", ["state/agent", "state"])
def test_SEC_128_a_link_in_the_volume_stops_it_naming_the_directory_and_nothing_is_made_through_it(world, which):
    world.stack().up()
    before, elsewhere = (len(world.calls()), world.file.read_text()), world.tmp / "elsewhere"
    elsewhere.mkdir()
    (world.volume / which).rename(world.tmp / "aside")
    (world.volume / which).symlink_to(elsewhere)
    assert f"{which.rpartition('/')[2]} is a link" in refused(world.stack().up)
    assert (len(world.calls()), world.file.read_text()) == before and not list(elsewhere.iterdir())


def test_a_directory_that_a_program_of_roots_cut_short_left_as_roots_is_the_users_the_next_time(world, monkeypatch):
    given = []
    monkeypatch.setattr(mounts.os, "fchown", lambda fd, uid, gid: given.append((os.path.basename(os.readlink(f"/proc/self/fd/{fd}")), uid, gid)))
    world.volume.mkdir(parents=True)
    os.close(mounts.make(str(world.volume), "state/agent", ME, 7))
    assert given == []
    os.close(mounts.make(str(world.volume), "state/agent", ME + 1, 7))
    assert given == [("state", ME + 1, 7), ("agent", ME + 1, 7)]


def test_STK_06_JOB_03_another_file_of_roots_makes_anew_the_containers_that_have_it_and_the_label_gives_nothing_of_it_away(world):
    """A container goes on with what it was started with, and Compose does not look into a file: one that holds the same makes none anew."""
    world.stack().up()
    before = world.mounted()
    assert set(before) == {*api.SERVICES, "jobs", "sweep", A_DRIVER}
    replaced(world.environment, world.environment.read_text())
    world.stack().up()
    assert world.mounted() == before
    beside = {"jobs", "sweep", A_DRIVER}
    for file, whose in ((world.environment, beside), (world.key, {*api.SERVICES, *beside})):  # the tokens are the new key's
        replaced(file, f"another for {len(whose)}")
        world.stack().up()
        now = world.mounted()
        assert {n for n in now if now[n] != before[n]} == whose
        before = now
    assert all(re.fullmatch("[0-9a-f]{64}", its) for its in before.values()) and hashlib.sha256(world.key.read_bytes()).hexdigest() not in world.file.read_text()


def replaced(path, text="another"):
    """Another file in the place of `path`, as somebody puts another key there."""
    new = path.with_name("new")
    new.write_text(text)
    new.rename(path)


def test_a_new_key_reaches_every_service_though_the_first_attempt_after_it_did_not(world):
    """Regression: that the key is another was known in the one attempt that mounted it: the next left the containers on the key of before for good."""
    world.stack().up()
    before = world.mounted()
    replaced(world.key)
    world.says["up"] = (1, "", "no space left on device")
    refused(world.stack().up, api.DockerFailed)
    now = world.mounted()
    assert now["poll"] != before["poll"]
    world.says.clear()
    world.stack().up()
    assert world.mounted() == now


def test_JOB_03_the_stacks_executor_has_its_token_the_environment_file_and_the_certificates_to_read_and_nothing_else():
    import yaml
    its = yaml.safe_load(stack.render(TEMPLATE, "1234", "1235", "10.77.0.0/16", drivers=DRIVERS))["services"]["jobs"]
    assert {v["target"]: v["read_only"] for v in its["volumes"]} == dict.fromkeys(("/etc/passwd", "/etc/ssl/certs/ca-certificates.crt", "/run/stack/executor.token", "/run/stack/environment", "/run/stack/certificates"), True)


# --- what the broker takes of it (SEC-108) ---------------------------------------------------------------------

@pytest.mark.parametrize("op, args", [("stack.up", {"file": "/x"}), ("stack.up", {"container": "agent"}), ("stack.up", {"mounts": []}), ("stack.up", {"certificates": ["a.crt"]}), ("stack.up", {"environment": ["A=1"]}), ("stack.restart", {}),
                                      ("stack.restart", {"container": ""}), ("stack.restart", {"service": "agent"}),
                                      ("stack.restart", {"container": "--force-recreate"}), ("stack.restart", {"container": "a b"}), ("stack.restart", {"container": "../agent"}),
                                      ("stack.restart", {"container": ["agent"]}), ("stack.status", {"user": "x"}), ("stack.token", {"identity": "executor"}), ("stack.token", {"container": "agent"}), ("stack.token", {"file": "/x"}), ("stack.down", {}),
                                      ("stack.export", {"container": "agent"}), ("stack.import", {}), ("stack.import", {"what": "{}"}), ("stack.import", {"what": {}, "container": "agent"})])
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


# --- what the user has entered (CFG-30, CFG-31, SEC-136) -----------------------------------------------------------------

HANDS = {m[1]: json.loads(m[2]) for m in stack.HANDS.finditer(TEMPLATE)}
EXPORT = {name: f"{stack.CODE}/{program}" for name, program in HANDS["exports"].items()}
IMPORT = f"{stack.CODE}/{HANDS['imports']['sweep']}"


def test_each_program_of_an_export_or_an_import_that_the_template_names_is_there():
    assert set(EXPORT) == {"sandbox", "credentials"} and set(HANDS["imports"]) == {"sweep"}
    assert all((Path(stack.__file__).parents[2] / program).is_file() for its in HANDS.values() for program in its.values())


def test_CFG_31_an_export_is_what_the_two_services_programs_say_each_in_its_own_container(world):
    world.containers = [container(f"claude-sandbox-{n}-1") for n in ("sandbox", "credentials", "agent")]
    world.says = {EXPORT["sandbox"]: (0, '{"ok": {"settings": {"a": "é"}}}', ""), EXPORT["credentials"]: (0, '{"ok": {"authentications": {}}}', "")}
    assert world.stack().export() == {"settings": {"a": "é"}, "authentications": {}}
    assert [argv for argv, *_ in world.calls("exec")] == [["exec", "--interactive", f"id-of-claude-sandbox-{n}-1", "/opt/venv/bin/python", EXPORT[n]] for n in ("sandbox", "credentials")]


def test_CFG_30_an_import_is_handed_as_data_to_the_driver_that_saves_it(world):
    world.containers = [container("claude-sandbox-sweep-1")]
    world.says = {IMPORT: (0, '{"ok": ["project a b"]}', "")}
    what = {"projects": {"a b": {"x": "$HOME\n--flag \u2028"}}}
    assert world.stack().import_(what) == ["project a b"]
    [(argv, env, _)] = world.calls("exec")
    assert argv == ["exec", "--interactive", "id-of-claude-sandbox-sweep-1", "/opt/venv/bin/python", IMPORT] and "flag" not in json.dumps(env)
    assert json.loads((world.docker.parent / "handed").read_text()) == what


@pytest.mark.parametrize("said, kind, why", [((0, '{"refused": "project q: no"}', ""), api.Refused, "project q: no"), ((0, '{"error": "nobody answers"}', ""), api.DockerFailed, "nobody answers"),
                                             ((1, "", "Traceback: a-secret"), api.DockerFailed, "journalctl -t claude-sandbox-sweep"), ((0, "a-secret", ""), api.DockerFailed, "journalctl -t claude-sandbox-sweep"),
                                             ((0, "[]", ""), api.DockerFailed, "journalctl -t claude-sandbox-sweep"), (None, api.DockerFailed, "the sweep container does not run")])
def test_CFG_32_SEC_137_an_import_that_is_not_done_says_why_and_nothing_that_was_printed_otherwise(world, said, kind, why):
    world.containers = [container("claude-sandbox-sweep-1", running=said is not None), container("mine", service="sweep", container_number="1")]
    world.says = {IMPORT: said} if said else {}
    told = refused(lambda: world.stack().import_({}), kind)
    assert why in told and "a-secret" not in told


def test_SEC_136_the_broker_does_both_on_the_stacks_socket_alone_and_takes_16_mib_and_more_there(monkeypatch):
    import broker
    its = broker.Broker({ME}, broker.Sources([]))
    did = []

    class Its:
        export = staticmethod(lambda: did.append("export") or {"settings": {}})
        import_ = staticmethod(lambda what: did.append(len(what["roles"])) or ["roles"])
    monkeypatch.setattr(its, "stack", lambda uid: Its())

    def answered(op, args, of_the_stack=True):
        ours, theirs = socket.socketpair()
        with ours, ours.makefile("rb") as f:
            serving = threading.Thread(target=its.handle, args=(theirs, of_the_stack), daemon=True)
            serving.start()
            try:
                ours.sendall(json.dumps(api.request(op, args)).encode() + b"\n")
            except OSError:
                pass  # turned away before it was read
            said = json.loads(f.readline())
            serving.join(10)
            return said
    assert answered("stack.export", {}) == {"result": {"settings": {}}} and answered("stack.import", {"what": {"roles": "x" * (17 << 20)}}) == {"result": ["roles"]} and did == ["export", 17 << 20]
    for op, args in (("stack.export", {}), ("stack.import", {"what": {}})):
        assert answered(op, args, False)["refused"] and len(did) == 2


# --- the options (STK-27, STK-28, SEC-122) ------------------------------------------------------------------------

def certificates(**its):
    return {name.replace("__", "/") + ".crt": base64.b64encode(held.encode()).decode() for name, held in its.items()}


def kept(world):
    """What root keeps, but for the keys, which are no option's."""
    return {str(f.relative_to(world.kept)): (f.read_bytes(), f.stat().st_mode & 0o777) for f in world.kept.rglob("*")
            if f.is_file() and f.name not in ("service.key", "driver.token", "executor.token") and not f.is_relative_to(world.kept / "certificates.old")}


def test_STK_28_STK_37_the_options_are_kept_by_root_and_gone_by_until_others_are_handed_over(world):
    given = {"certificates": certificates(ours="one", **{"a folder__inner $x": "two"}), "environment": "A=$x \udcff\nB=\n"}
    world.stack().up(**OTHERS, **given)
    assert kept(world) == {"environment": (b"A=$x \xff\nB=\n", 0o400), "options.json": (json.dumps({"certificates": given["certificates"], **OTHERS}).encode(), 0o600), "authorities.crt": (b"the authorities\n", 0o400), "passwd": (stack.account(ME, os.getgid()).encode(), 0o400),
                           "certificates/ours.crt": (b"one", 0o444), "certificates/a folder/inner $x.crt": (b"two", 0o444)} and world.kept.stat().st_mode & 0o777 == 0o700
    at, first = world.kept / "certificates", world.mounted()
    had = at.stat().st_ino
    assert (at / "a folder").stat().st_mode & 0o777 == 0o755
    world.stack().up()
    world.stack().up(**OTHERS, **given)
    assert world.mounted() == first and at.stat().st_ino == had
    world.stack().up(**OTHERS, **{**given, "certificates": certificates(ours="another")})
    now = world.mounted()
    assert {n for n in now if now[n] != first[n]} == {"jobs"} and {n for n in kept(world) if n.startswith("certificates/")} == {"certificates/ours.crt"}
    assert (world.kept / "certificates.old").stat().st_ino == had and (world.kept / "certificates.old/ours.crt").read_text() == "one", "a container that still runs has lost its certificates"
    world.stack().up(**OTHERS, certificates={}, environment="")
    assert [f.name for f in at.iterdir()] == [] and world.mounted()["jobs"] != now["jobs"]


def test_STK_27_without_options_no_container_is_started_and_install_sh_is_named(world):
    before = world.file.read_text()
    for f in world.kept.iterdir():
        f.rmdir() if f.is_dir() else f.unlink()
    for op in (lambda s: s.up(), lambda s: s.restart("agent")):
        assert "./install.sh" in refused(lambda: op(world.stack()))
    world.kept.rmdir()
    assert "./install.sh" in refused(world.stack().up) and world.calls() == [] and world.file.read_text() == before
    world.stack().up(**OTHERS, certificates={}, environment="")
    assert len(world.calls()) == 1 and world.environment.read_text() == ""


NO = {"above their place": {"../a.crt": ""}, "with `..` in it": {"a/../../b.crt": ""}, "a path of the host": {"/etc/passwd": ""}, "a `/` at its end": {"folder/": ""}, "no name": {"": ""}, "itself": {".": ""}, "a NUL": {"a\0.crt": ""},
      "a name no file system takes": {"x" * 256: ""}, "no text": {"a.crt": 5}, "no base64": {"a.crt": "-----BEGIN"}, "a file that is a directory": {"a": "", "a/b.crt": ""}, "too much": {f"{n}.crt": base64.b64encode(b"x" * (stack.MOST // 4)).decode() for n in range(5)}}


@pytest.mark.parametrize("which", NO)
def test_SEC_122_STK_37_a_certificate_that_is_not_to_be_is_refused_and_nothing_is_another(world, which):
    before = kept(world)
    said = refused(lambda: world.stack().up(**OTHERS, certificates={**certificates(good="x"), **NO[which]}, environment="A=1\n"))
    assert "the option certificates: " in said and (which != "too much" or "512 KiB" in said and str(5 * (stack.MOST // 4) + 1) in said), said
    assert kept(world) == before and world.calls() == [] and not (world.kept / "certificates.new").exists()


def test_STK_37_as_many_certificates_as_there_may_be_are_kept(world):
    world.stack().up(**OTHERS, certificates=certificates(a="x" * (stack.MOST - 1), b="y"), environment="")
    assert (world.kept / "certificates/a.crt").stat().st_size == stack.MOST - 1


@pytest.mark.parametrize("text", ["nothing\n", "A B=1\n", "A=1\n\nB=2\n", "A=\0\n", "A=1\rB=2\n", "=1\n", "1A=1\n", "A=\ud800\n"])
def test_SEC_122_a_line_that_is_no_variable_is_refused_and_not_repeated(world, text):
    before = kept(world)
    said = refused(lambda: world.stack().up(**OTHERS, certificates={}, environment=text))
    assert "the option environment: its line" in said and "nothing" not in said and kept(world) == before


def test_the_options_come_together(world):
    assert "environment is missing" in refused(lambda: world.stack().up(**OTHERS, certificates={})) and "certificates is missing" in refused(lambda: world.stack().up(**OTHERS, environment=""))


# --- how the web UI is reached, and the flags (STK-10, STK-28, STK-31, SEC-122, SEC-124) ----------------------------------

LOOPBACK = {"address": "127.0.0.1", "port": 8787, "names": [], "demo_ports": False}
BOUND = {"address": "127.0.0.9", "port": 9123, "names": ["vpn.box", ".x.example"], "demo_ports": True}  # an address that this machine has, in the place of one off loopback
SIGNED = {"sign_in": {"host": "box.example.com", "port": 4443, "domain": "example.org", "flags": ["--cookie-expire=1h", "--banner=a $HOME"], "names": [], "client_id": "of-the-client", "client_secret": "a \"secret\" \\ of-it",
                      "cookie_secret": "of-the-cookie", "tls_cert": "of-the-certificate\n", "tls_key": "of-the-key\n"}}
OPTIONS = {"certificates": {}, "authorities": "the authorities\n", "environment": "SANDBOX_HOST_NAME=box\n", "without": [], "flags": [["--shown-port", "8787"]]}


def on_the_way(world):
    """The containers' lines that a test is not about: {name: what the file has} of the published driver's."""
    its = world.told()
    return {name: {key: its[name].get(key) for key in ("command", "networks", "ports", "environment", "depends_on")} if name in its else None for name in (SHOWN, "a-server", "sign-in")}


def of_the_template(world, name):
    import yaml
    return yaml.safe_load(world.template.read_text())["services"][name]


def test_STK_10_the_web_server_is_published_where_the_option_says_and_the_web_driver_is_told(world):
    world.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    its = on_the_way(world)
    assert its["a-server"]["networks"] == ["pages", "front"] and its["a-server"]["ports"] == [{"host_ip": "127.0.0.1", "published": "8787", "target": 8080, "protocol": "tcp"}] and its["sign-in"] is None
    assert its[SHOWN]["command"] == [*of_the_template(world, SHOWN)["command"], "--at=127.0.0.1", "--at-port=8787", '--installed-with=[["--shown-port", "8787"]]'] and its[SHOWN]["ports"] is None
    world.stack().up(**OPTIONS, **{SHOWN: BOUND})
    its = on_the_way(world)
    assert [(p["host_ip"], p["published"], p["target"]) for p in its["a-server"]["ports"]] == [("127.0.0.9", "9123", 8080), *(("127.0.0.9", str(p), p) for p in range(17840, 17872))]
    assert its[SHOWN]["command"][-6:-1] == ["--at=127.0.0.9", "--at-port=9123", "--open", "--named=vpn.box", "--named=.x.example"]


def test_WEB_335_the_published_driver_of_a_release_is_told_whose_stack_it_is(world):
    import pwd
    world.rendered("0.1.0")
    world.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    assert world.told()[SHOWN]["command"][-1] == f"--from-archive={pwd.getpwuid(ME).pw_name}"


def test_INST_157_SEC_124_STK_36_the_sign_in_alone_is_published_and_its_secrets_are_in_files_of_roots_alone(world):
    odd = "http://p:a$HOME$$b${PATH}#c: 'd' \"e\"@x:1"
    world.stack().up(**{**OPTIONS, "environment": f"HTTPS_PROXY={odd}\nno_proxy=x\nMINE=of-nina\n"}, **{SHOWN: SIGNED})
    its, manifests = on_the_way(world), {name: of_the_template(world, name) for name in (SHOWN, "sign-in")}
    assert its["a-server"]["networks"] == ["pages", "signed"] and its["a-server"]["ports"] is None
    assert its[SHOWN]["environment"] == {**manifests[SHOWN]["environment"], "SANDBOX_WEB_SUBDOMAINS": "1"} and "--named=box.example.com" in its[SHOWN]["command"]
    assert its["sign-in"]["command"] == [*manifests["sign-in"]["command"], "--cookie-expire=1h", "--banner=a $HOME"] and its["sign-in"]["ports"] == [{"published": "4443", "target": 4180, "protocol": "tcp"}]
    assert its["sign-in"]["environment"] == {**manifests["sign-in"].get("environment", {}), "HTTPS_PROXY": odd, "no_proxy": "x"}
    import tomllib
    files = {f.name: (f.read_text(), f.stat().st_mode & 0o777) for f in (world.kept / "sign-in").iterdir()}
    assert {m for _, m in files.values()} == {0o400} and files["certificate"][0] == "of-the-certificate\n" and files["key"][0] == "of-the-key\n" and set(files) == set(stack.GIVEN)
    settings = tomllib.loads(files["settings"][0])
    assert settings["client_secret"] == SIGNED["sign_in"]["client_secret"] and settings["email_domains"] == ["example.org"] and settings["cookie_domains"] == [".box.example.com"] and settings["upstream_timeout"] == "200s" and settings["upstreams"] == ["http://a-server.:8080/"]
    assert (settings["http_address"], settings["https_address"]) == ("", "0.0.0.0:4180") and settings["redirect_url"] == "https://box.example.com/oauth2/callback"
    elsewhere = world.file.read_text() + (world.kept / "options.json").read_text() + json.dumps(world.stack().status()) + json.dumps(world.calls())
    assert not [s for s in ("secret", "of-the-cookie", "of-the-client", "of-the-key", "of-the-certificate", "of-nina") if s in elsewhere]
    text = world.file.read_text()
    world.stack().up()  # by what is kept
    assert world.file.read_text() == text
    world.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    assert not list((world.kept / "sign-in").iterdir()), "the secrets are kept though there is no sign-in any more"


@pytest.mark.parametrize("how, last", [(LOOPBACK, "a-server"), (SIGNED, "sign-in")], ids=["without a sign-in", "with one"])
@pytest.mark.parametrize("without", [[], [A_DRIVER]], ids=["every driver", "one left out"])
def test_STK_31_the_published_container_starts_after_every_other_that_there_is_ready_or_not(world, how, last, without):
    """A list that named one that is not there would have Compose take none of the file."""
    world.stack().up(**{**OPTIONS, "without": without}, **{SHOWN: how})
    its = world.told()
    assert set(its[last]["depends_on"]) == set(its) - {last} and isinstance(its[last]["depends_on"], list) and not [n for n in its if last in (its[n].get("depends_on") or [])]


def test_a_renewed_certificate_makes_the_sign_in_anew_and_nothing_changed_makes_none(world):
    marks = []
    for cert in ("a", "a", "b"):
        world.stack().up(**OPTIONS, **{SHOWN: {"sign_in": {**SIGNED["sign_in"], "tls_cert": cert}}})
        marks.append(world.mounted())
    first, same, renewed = marks
    assert first == same and {n for n in same if same[n] != renewed[n]} == {"sign-in"}


@pytest.mark.parametrize("without, gone", [([SHOWN], {SHOWN, "a-server", "sign-in"}), ([A_DRIVER], {A_DRIVER, "sign-in"}), ([SHOWN, A_DRIVER], {SHOWN, "a-server", "sign-in", A_DRIVER})])
def test_INST_26_INST_54_a_skipped_drivers_containers_are_none_of_the_files(world, without, gone):
    import yaml
    world.stack().up(**{**OPTIONS, "without": without}, **({} if SHOWN in without else {SHOWN: LOOPBACK}))
    every = set(yaml.safe_load(world.template.read_text())["services"])
    assert set(world.told()) == every - gone == set(world.stack().status()["containers"])
    assert "no container" in refused(lambda: world.stack().restart(without[0]))


WRONG_WEB = {"no address": {"address": "vpn.box"}, "another machine's": {"address": "192.0.2.10"}, "not as it is written": {"address": "127.0.0.01"}, "a port of the kernel's": {"port": 80}, "past the last": {"port": 65536}, "a service's": {"port": 17810},
             "a demo's": {"port": 17843}, "a text": {"port": "8787"}, "a switch": {"port": True}, "a name with a space": {"names": ["a b"]}, "a line break": {"names": ["x\ny"]}, "an option": {"names": ["--x"]}, "no list": {"names": "x"}, "no switch": {"demo_ports": 1},
             "a field more": {"volumes": []}, "both ways": {"sign_in": {}}}
WRONG_SIGN_IN = {"a flag that says who may": {"flags": ["--email-domain=*"]}, "one without a value": {"flags": ["--cookie-expire"]}, "one with a line break": {"flags": ["--banner=a\nb"]}, "no flag": {"flags": ["cookie-expire=1h"]}, "no text": {"flags": [1]}, "every domain": {"domain": "*"},
                 "an address for a name": {"host": "https://x"}, "a port of the kernel's": {"port": 443}, "a secret with a line break": {"cookie_secret": "a\nb"}, "an empty one": {"client_id": ""}, "no file": {"tls_key": 1}, "one too long": {"tls_cert": "x" * (stack.BIG + 1)}, "a field more": {"upstream": "x"}}


@pytest.mark.parametrize("reached", [*({**LOOPBACK, **w} for w in WRONG_WEB.values()), *({"sign_in": {**SIGNED["sign_in"], **w}} for w in WRONG_SIGN_IN.values()), {"sign_in": {k: v for k, v in SIGNED["sign_in"].items() if k != "tls_key"}}, {"address": "127.0.0.1"}, {}],
                         ids=[*WRONG_WEB, *(f"sign-in, {w}" for w in WRONG_SIGN_IN), "a certificate without its key", "fields missing", "nothing"])
def test_SEC_122_SEC_77_a_web_option_that_is_not_to_be_is_refused_and_nothing_is_another(world, reached):
    world.stack().up(**OPTIONS, **{SHOWN: LOOPBACK})
    before = kept(world)
    said = refused(lambda: world.stack().up(**OPTIONS, **{SHOWN: reached}))
    assert f"the option {SHOWN}: " in said and not [s for s in ("of-the-cookie", "of-the-key") if s in said], said
    assert kept(world) == before and len(world.calls()) == 1


@pytest.mark.parametrize("flags", [["--shown-port"], [["--shown-port"]], [["--shown-port", "1", "2"]], [["--yes", "1"]], [["--upstream", "x"]], [["--shown-port", 1]], [["--shown-port", "a\nb"]], [["--mount", "/a\x1b[2J"]], [["--mount", "/a\x7f"]], [["--mount", "/" + "x" * 20_000]], [["--shown-port", "1"]] * 201, [[["--shown-port"], "1"]]], ids=lambda f: json.dumps(f)[:40])
def test_SEC_122_flags_that_are_none_of_install_shs_are_refused(world, flags):
    assert "the option flags: " in refused(lambda: world.stack().up(**{**OPTIONS, "flags": flags}, **{SHOWN: LOOPBACK})) and world.calls() == []


@pytest.mark.parametrize("without", [["agent"], ["a-server"], ["nobodys"], [[SHOWN]]])
def test_SEC_122_nothing_but_a_drivers_containers_is_left_out(world, without):
    assert "the option without: " in refused(lambda: world.stack().up(**{**OPTIONS, "without": without}, **{SHOWN: LOOPBACK})) and world.calls() == []


# --- the images and the authorities (STK-05, STK-16, STK-40, SEC-122) ------------------------------------------------

@pytest.mark.parametrize("images", [{"claude-sandbox-services": "sha256:" + "0" * 64}, {}, {"claude-sandbox-runs": "ghcr.io/ssvenb/claude-sandbox-runs:0.0"}], ids=str)
def test_SEC_122_an_option_that_says_which_image_runs_is_refused(world, images):
    assert "there is no option images" in refused(lambda: world.stack().up(**OPTIONS, **{SHOWN: LOOPBACK}, images=images)) and world.calls() == []


@pytest.mark.parametrize("bundle", ["a\0b", "\ud800", "x" * (stack.BUNDLE + 1)], ids=["a NUL", "no text", "too long"])
def test_SEC_122_authorities_that_are_no_bundle_are_refused(world, bundle):
    assert "the option authorities: " in refused(lambda: world.stack().up(**{**OPTIONS, "authorities": bundle}, **{SHOWN: LOOPBACK})) and world.calls() == []


def test_STK_40_STK_16_root_keeps_the_account_and_the_authorities_that_each_container_is_handed(world):
    world.stack().up(**OPTIONS, **{SHOWN: SIGNED})
    assert (world.kept / "passwd").read_text().splitlines()[1:] == [f"sandbox:x:{ME}:{os.getgid()}::/home/sandbox:/bin/sh"]
    assert {(world.kept / name).read_text() for name in ("authorities.crt", "sign-in/authorities")} == {OPTIONS["authorities"]}


def test_STK_16_where_the_host_has_no_store_debians_authorities_hold_and_every_other_mount_stays(world):
    def targets():
        return {name: [v["target"] for v in its.get("volumes") or []] for name, its in world.told().items()}
    world.stack().up(**OPTIONS, **{SHOWN: SIGNED})
    before = targets()
    world.stack().up(**{**OPTIONS, "authorities": ""}, **{SHOWN: SIGNED})
    assert {name for name, its in before.items() if "/etc/ssl/certs/ca-certificates.crt" in its} == {*api.SERVICES, "jobs", "sweep", SHOWN, A_DRIVER}
    assert targets() == {name: [at for at in its if not at.startswith("/etc/ssl/")] for name, its in before.items()}


def test_STK_28_an_option_kept_that_is_none_any_more_is_no_matter(world):
    (world.kept / "options.json").write_text(json.dumps({"certificates": {}, **OTHERS, "images": {"claude-sandbox-runs": "sha256:" + "0" * 64}}))
    world.stack().up()
    assert "sha256:" not in json.dumps(world.told()["jobs"])


def test_STK_28_a_stack_with_the_web_driver_is_told_how_it_is_reached(world):
    assert f"the option {SHOWN} is missing" in refused(lambda: world.stack().up(**OPTIONS)) and world.calls() == []


# --- the file as install-host.sh has it made (STK-02, STK-27) ---------------------------------------------------------------

def file_of(world, monkeypatch, capsys):
    """What `stack.py file` prints for the template, and what it says besides."""
    import io
    made = world.stack(uid=None)
    monkeypatch.setattr(stack, "Stack", lambda: made)
    monkeypatch.setattr(stack.sys, "stdin", io.StringIO(world.template.read_text()))
    stack.main(["file"])
    return capsys.readouterr()


@pytest.mark.parametrize("how", [LOOPBACK, SIGNED], ids=["without a sign-in", "with one"])
def test_STK_02_INST_18_install_host_makes_the_very_file_that_the_options_made(world, monkeypatch, capsys, how):
    world.stack().up(**OPTIONS, **{SHOWN: how})
    assert file_of(world, monkeypatch, capsys).out == world.file.read_text()


def test_STK_27_STK_02_before_the_first_options_it_has_every_container_but_the_sign_in_and_nothing_is_made(world, monkeypatch, capsys):
    (world.kept / "options.json").unlink()
    text = file_of(world, monkeypatch, capsys).out
    world.file.write_text(text)
    assert set(world.told()) == {*api.SERVICES, "jobs", "sweep", SHOWN, "a-server", A_DRIVER} and set(world.mounted().values()) == {""}
    assert not (world.docker.parent / "calls").exists() and not (world.kept / "driver.token").exists()


def test_INST_166_a_docker_that_does_not_run_holds_the_file_up_as_little(world, monkeypatch, capsys):
    """Regression: a newer minor's file was not written, and the command that brings the stack up again went by the older one."""
    monkeypatch.setattr(stack.Stack, "volume", lambda self, user: (_ for _ in ()).throw(api.DockerFailed("Cannot connect to the Docker daemon")))
    said = file_of(world, monkeypatch, capsys)
    assert "\nservices:\n" in said.out and "Cannot connect to the Docker daemon" in said.err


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
