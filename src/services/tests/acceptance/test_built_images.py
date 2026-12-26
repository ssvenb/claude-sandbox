"""The images a run's plugin or agent has built, looked at once they are there (REQUIREMENTS.md › Services › The sandbox service: SBX-53, SBX-54, and SBX-51 for Docker Compose's label; › Image build: INST-135; ARCHITECTURE.md, What a plugin may ask), on a real Docker:
what an image carries is Docker's to say, whatever the recipe looks like. Asked at the service's address as a plugin and as the agent of a run, the service's daemon a process of its own over this machine's Docker without a broker. What the service refuses by
the request alone, with Docker asked nothing, is test_plugin_reach.py's.

With a label of the sandbox's own ("the sandbox's") they hold since part 4.3b1, as does what is the plugin's to have; with Docker Compose's from step 1 of part 4.3b2 on.

Each test's images have names and labels of its own and go with it; a container is started here of an image that the service took alone."""
import json
import os
import secrets
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest

from acceptance import real_docker
from acceptance.services import SANDBOX, Daemon, ask, close_run, open_run, prepare, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
docker = real_docker.docker

RUN = "0a1b2c-1a2b3c4d"
WHO = ["plugin:p", "agent:mine"]
STARTS = ["register_container", "workload.run"]
COMPOSE = "com.docker.compose.project"
# A label the sandbox keeps for itself, as a recipe gives it, and its name: of the sandbox's own, and Docker Compose's with the stack's project (from step 1 of part 4.3b2 on).
KEPT = {"the sandbox's": ("claude-sandbox.service=agent", "claude-sandbox.service"), "Compose's": (f"{COMPOSE}=claude-sandbox", COMPOSE)}


ALPINE = "python:3.13-alpine"  # what real_docker.IMAGE is built on: that one has a label of the sandbox's itself
RUNS = {"command": "sleep", "args": ["600"], "reaper": True}


class Port:
    """The sandbox service over this machine's Docker with the run RUN open: `.build(recipe)`, `.start(image)`, `.name` this test's image, `.base(what, *lines)` an image somebody else made."""

    def __init__(self):
        real_docker.needed()
        self.home = Path(tempfile.mkdtemp(prefix="bi-", dir="/tmp"))
        self.mark = secrets.token_hex(4)
        self.name = f"claude-sandbox-t{self.mark}"
        env = {"PATH": os.environ["PATH"], "HOME": str(self.home), "CLAUDE_SANDBOX_BROKER": "", "BUILDX_BUILDER": "default"}
        prepare(self.home, env)
        self.daemon = Daemon(self.home, env, name=SANDBOX[1], folder=SANDBOX[0]).start()
        said = open_run(self.home, RUN, {**env, "RUN_ID": RUN[:6], "RUN_DATE": "20261226", "REPO_URL": "https://github.com/o/widget.git", "AGENT": "mine"}, SANDBOX[1], agent="mine", plugins=[{"name": "p", "sibling": False}])
        assert "ok" in said, said

    def ask(self, op: str, args: dict, who: str = "plugin:p") -> dict:
        return ask(self.home, op, args, f"{who}@{RUN}", name=SANDBOX[1])

    def build(self, recipe: str, tag: str = "", who: str = "plugin:p", **more) -> dict:
        return self.ask("runtime", {"op": "image.build", "args": {"name": self.name + tag, "recipe": recipe, **more}}, who)

    def start(self, image: str, via: str = "workload.run", who: str = "plugin:p", what: str = "c", **more) -> dict:
        spec = {"name": f"{self.name}-{what}", "image": image, **more}
        return self.ask("register_container", {"spec": spec}, who) if via == "register_container" else self.ask("runtime", {"op": "workload.run", "args": spec}, who)

    def base(self, what: str, *lines: str, of: str = "scratch") -> str:
        name = f"claude-sandbox-b{self.mark}-{what}"
        docker("build", "--quiet", "--tag", name, "-", input="\n".join([f"FROM {of}", f"LABEL of-base={self.mark}-{what}", *lines]) + "\n")
        return name

    def images(self) -> dict:
        """{ID: its names} of every image with this test's mark in its names or its labels."""
        listed = docker("images", "--all", "--quiet", "--no-trunc").split()
        found = json.loads(docker("image", "inspect", *dict.fromkeys(listed), check=False) or "[]") if listed else []
        return {i["Id"]: i["RepoTags"] or [] for i in found if self.mark in json.dumps([i["RepoTags"], (i["Config"] or {}).get("Labels")])}

    def containers(self) -> list:
        return docker("ps", "--all", "--filter", f"name={self.mark}", "--format", "{{.Names}}").split()

    def close(self) -> None:
        close_run(self.home, RUN, SANDBOX[1])
        self.daemon.stop()
        for name in self.containers():
            docker("rm", "--force", name, check=False)
        for _ in range(3):  # one that another is built on goes after it
            for cid in self.images():
                docker("rmi", "--force", cid, check=False)
        shutil.rmtree(self.home, ignore_errors=True)


@pytest.fixture
def port():
    p = Port()
    yield p
    p.close()


def is_building(name: str) -> bool:
    """Whether a `docker build` of that name runs."""
    for file in Path("/proc").glob("[0-9]*/cmdline"):
        try:
            words = file.read_bytes().split(b"\0")
        except OSError:
            continue
        if b"build" in words and any(w.startswith(name.encode()) for w in words):
            return True
    return False


def refused(said, *named) -> bool:
    err = said.get("error") or {} if isinstance(said, dict) else {}
    return err.get("kind") == "refused" and all(n in err.get("message", "") for n in named)


def recipes(port, which: str) -> dict:
    """Recipes whose image has the label though their text does not say so, as `<name>=<value>` in a LABEL of its own: how it comes to it."""
    given, label = KEPT[which]
    value = given.partition("=")[2]
    first = port.base("first", f"LABEL {given}")
    mine = f"LABEL of={port.mark}\n"
    return {"inherited from its base": (f"FROM {first}\n{mine}", {}),
            "inherited from its base's base": (f"FROM {port.base('second', of=first)}\n{mine}", {}),
            "by an ONBUILD of its base": (f"FROM {port.base('on', f'ONBUILD LABEL {given}')}\n{mine}", {}),
            "from an earlier stage": (f"FROM {first} AS one\n{mine}FROM one\nLABEL more=1\n", {}),
            "its value a build argument's": (f"FROM scratch\n{mine}ARG VALUE\nLABEL {label}=$VALUE\n", {"args": {"VALUE": value}}),
            "its value an argument's default": (f"FROM scratch\n{mine}ARG VALUE={value}\nLABEL {label}=${{VALUE}}\n", {})}


@pytest.mark.parametrize("which", KEPT)
def test_SBX_53_INST_135_an_image_that_came_out_with_a_label_of_the_sandboxs_is_removed_and_the_build_refused(port, which):
    """SBX-53, SBX-51, INST-135: the label inherited from the image it is built on or from that one's, by an ONBUILD of it, from an earlier stage, and with a value that a build argument gives: `refused`, naming `image.build` and the label, for a plugin and for the agent; no
    image is left under the name, nor without one, and those it was built on are there still: the service removes the image it had built for them and no other. The next build under the name is as any other."""
    asked = recipes(port, which)
    there = port.images()
    for n, (how, (recipe, more)) in enumerate(asked.items()):
        said = port.build(recipe, who=WHO[n % 2], **more)
        assert refused(said, "image.build", KEPT[which][1]), f"SBX-53: {how}: {str(said)[:600]}"
        assert port.images() == there, f"SBX-53, INST-135: {how}: the images are not those of before: {port.images()}, not {there}"
    assert port.build(f"FROM scratch\nLABEL of={port.mark}\n").get("ok", {}).get("exit") == 0
    assert [f"{port.name}:latest"] in port.images().values()


def test_SBX_51_SBX_53_SBX_54_an_image_of_another_compose_project_is_the_plugins_to_build_on_and_to_run(port):
    """SBX-51, SBX-53, SBX-54: Compose's label with another project's value, in the recipe and from the base image, as images built with Docker Compose elsewhere have it: built, listed, and a container of it runs; so with a value that only begins like the stack's."""
    image = ALPINE
    base = port.base("theirs", f"LABEL {COMPOSE}=widget com.docker.compose.service=agent com.docker.compose.version=5.8.1", of=image)
    for n, recipe in enumerate((f"FROM {base}\nLABEL of={port.mark}\n", f"FROM {image}\nLABEL of={port.mark} {COMPOSE}=claude-sandbox-widget\n")):
        said = port.build(recipe)
        assert said.get("ok", {}).get("exit") == 0, f"SBX-51: {recipe}: {said}"
        said = port.start(port.name, STARTS[n], what=f"c{n}", **RUNS)
        assert "ok" in said and real_docker.container(f"{port.name}-c{n}")["State"]["Running"], f"SBX-54: {said}"


@pytest.mark.parametrize("which", KEPT)
def test_SBX_54_an_image_with_such_a_label_that_lies_there_starts_nothing_by_its_name_or_its_id(port, which):
    """SBX-54: an image with the label that nobody looked at, as one a build that failed or a service that was killed left, under a name the plugin may use: a container of it, by its name, with its tag, by its ID and the ID's first 12 characters, through register_container and
    workload.run, asked for by a plugin and by the agent: `refused`, naming the image, no container made, and the image stays; the service started again refuses as before."""
    base = port.base("left", f"LABEL {KEPT[which][0]}")
    cid = docker("image", "inspect", "--format", "{{.Id}}", base).strip()
    for when in ("before", "after a restart"):
        if when != "before":
            port.daemon.kill()
            port.daemon.start()
        for image in (base, f"{base}:latest", cid, cid.removeprefix("sha256:")[:12]):
            for n, via in enumerate(STARTS):
                said = port.start(image, via, WHO[n], command="/none")
                assert refused(said, image), f"SBX-54: {when}, {image}, {via}: {said}"
        assert port.containers() == [], f"SBX-54: {port.containers()}"
    assert cid in port.images(), "INST-135: an image that the service had not built was removed"


@pytest.mark.parametrize("which", KEPT)
def test_SBX_53_SBX_54_while_an_image_is_built_nobody_has_a_container_of_its_name_before_it_was_looked_at(port, which):
    """SBX-53, SBX-54: Docker names an image as its build ends, before anybody can look at it: a build that takes some seconds, of an image that inherits the label, and containers asked for by its name all the while, ten a second: none is answered with a container, none is there at any
    moment, and the build is refused."""
    base = port.base("slow", f"LABEL {KEPT[which][0]}", of=ALPINE)
    said, answers, over = {}, [], threading.Event()

    def building():
        said["build"] = port.build(f"FROM {base}\nLABEL of={port.mark}\nRUN sleep 3\n")
        over.set()

    def asking(n: int):
        while not over.is_set():
            answers.append(port.start(port.name, STARTS[n % 2], what=f"w{n}", **RUNS))
            time.sleep(0.1)
    threads = [threading.Thread(target=building, daemon=True), *(threading.Thread(target=asking, args=(n,), daemon=True) for n in range(4))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert refused(said.get("build"), "image.build", KEPT[which][1]), f"SBX-53: {str(said)[:600]}"
    assert answers and not [a for a in answers if "ok" in a] and port.containers() == [], f"SBX-54: a container of it was had: {[a for a in answers if 'ok' in a][:2]}, {port.containers()}"
    assert port.start(port.name, command="/none").get("error"), "SBX-53: there is an image of that name still"


def test_SBX_54_a_container_asked_for_while_a_harmless_image_is_built_waits_and_is_of_that_one(port):
    """SBX-54's other side: the image of the name is another before the build: a container asked for while the build runs waits until the new one was looked at, and is of that one."""
    image = ALPINE
    assert port.build(f"FROM {image}\nLABEL of={port.mark} which=old\n").get("ok", {}).get("exit") == 0
    said = {}
    building = threading.Thread(target=lambda: said.update(build=port.build(f"FROM {image}\nLABEL of={port.mark} which=new\nRUN sleep 6\n")), daemon=True)
    building.start()
    assert until(lambda: is_building(port.name) or "build" in said, 30, 0.02) and "build" not in said, f"the check itself: the build does not run: {said}"
    asked = port.start(port.name, **RUNS)
    assert "build" in said or until(lambda: "build" in said, 5), "SBX-54: the container was not waited for"
    building.join(60)
    assert said["build"].get("ok", {}).get("exit") == 0 and "ok" in asked, f"{said}, {asked}"
    assert real_docker.container(f"{port.name}-c")["Config"]["Labels"]["which"] == "new", "SBX-54: the container is of the image of before, not of the one that was being built"
