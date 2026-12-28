"""What a plugin has built, looked at once it is there (SBX-51), on a real Docker: whatever became of its recipe on the way, no image with a label the sandbox keeps for itself is left under the name it asked for, and nobody starts a container of one in
between. The service's reading of the recipe is switched off here on purpose (`blind`), in place of whatever that reading may miss one day."""
import json
import secrets
import threading
import time

import pytest


from acceptance import real_docker
from acceptance.services import token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import RunSandbox
from orchestration.host.image import REPOSITORY
from services.sandbox.host import daemon as sandbox_daemon, reach

from support import daemons as fixtures  # noqa: E402
home, env, serve, ports = fixtures.home, fixtures.env, fixtures.serve, fixtures.ports
docker = real_docker.docker
RUN = "0a1b2c-0f0f0f0f"
KEPT = "claude-sandbox.service"


@pytest.fixture
def plugin(home, env, serve, monkeypatch):
    """A run's plugin, as the service hears it: `.build(recipe, tag="", **more)`, `.start(image)`, `.refused(call)`; `.name` its image's name, no other test's; `.svc` the service."""
    real_docker.needed()
    monkeypatch.setenv("CLAUDE_SANDBOX_BROKER", "")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    svc = serve(sandbox_daemon.Sandbox(), fake=False)
    RunSandbox(None, env).open_run(RUN, {**env, "RUN_ID": "0a1b2c"}, plugins=[{"name": "p", "sibling": False}], agent="a")
    p = RunSandbox(token(home, f"plugin:p@{RUN}"), env)
    p.svc, p.name = svc, f"claude-sandbox-t{secrets.token_hex(6)}"
    p.build = lambda recipe, tag="", **more: p.runtime("image.build", {"name": p.name + tag, "recipe": recipe, **more})
    p.start = lambda image: p.runtime("workload.run", {"name": f"{p.name}-c", "image": image, "command": "/none"})

    def refused(call) -> str:
        with pytest.raises(Error) as e:
            call()
        assert e.value.kind == "refused", e.value
        return e.value.message
    p.refused = refused
    before = {i["Id"] for i in images()}
    yield p
    for i in images():
        if i["Id"] not in before and (any(p.name in t for t in i["RepoTags"] or []) or p.name in json.dumps(i["Config"].get("Labels") or {})):
            docker("rmi", "--force", i["Id"], check=False)


@pytest.fixture
def blind(monkeypatch):
    """The recipe is taken as it is."""
    monkeypatch.setattr(reach, "labelled", lambda recipe: None)
    monkeypatch.setattr(reach, "another_reader", lambda recipe: False)


def images() -> list:
    ids = docker("images", "--all", "--quiet", "--no-trunc").split()
    return json.loads(docker("image", "inspect", *dict.fromkeys(ids), check=False) or "[]") if ids else []


def left(of: str) -> list:
    """The images that have that in their names or their labels."""
    return [(i["RepoTags"], i["Config"].get("Labels")) for i in images() if of in json.dumps([i["RepoTags"], i["Config"].get("Labels")])]


def base(name: str, *lines: str) -> str:
    """An image somebody else made, with those lines in its recipe: its name."""
    docker("build", "--quiet", "--tag", name, "-", input="\n".join(["FROM scratch", f"LABEL of-base={name}", *lines]) + "\n")  # no other test's by its content either
    return name


def recipes(p) -> dict:
    mark = f"LABEL of={p.name}\n"
    return {
        "in plain text": f"FROM scratch\n{mark}LABEL {KEPT}=x\n",
        "by a build argument": f"FROM scratch\n{mark}ARG WHICH\nLABEL $WHICH=x\n",
        "after what ends an instruction's flags": f"FROM scratch\n{mark}LABEL -- {KEPT} x\n",
        "of the image it is built on": f"FROM {base(p.name + '-b1', f'LABEL {KEPT}=x')}\n{mark}",
        "by what that has done as something is built on it": f"FROM {base(p.name + '-b2', f'ONBUILD LABEL {KEPT}=x')}\n{mark}",
    }


@pytest.mark.parametrize("how", ["in plain text", "by a build argument", "after what ends an instruction's flags", "of the image it is built on", "by what that has done as something is built on it"])
def test_SBX_51_an_image_that_came_out_with_a_label_of_the_sandboxs_is_removed_whatever_its_recipe(plugin, blind, how):
    """The answer names the operation and the label; nothing has the name, and the image is gone, not only its name; the next build under it is as any other."""
    recipe = recipes(plugin)[how]
    said = plugin.refused(lambda: plugin.build(recipe, args={"WHICH": KEPT}))
    assert "image.build" in said and "labels" in said and KEPT in said
    assert [i for i in left(plugin.name) if f"{plugin.name}:latest" in i[0] or (i[1] or {}).get("of")] == [], how
    assert plugin.runtime("image.list", {"name": plugin.name}) == []
    assert plugin.build(f"FROM scratch\nLABEL of={plugin.name} claude-sandbox.probe=x\n")["exit"] == 0
    [made] = plugin.runtime("image.list", {"name": plugin.name})
    assert made["labels"]["claude-sandbox.probe"] == "x" and KEPT not in made["labels"]


def test_SBX_51_what_an_image_inherits_is_found_though_the_recipe_is_read(plugin):
    """No reading of a recipe says what the image it begins with carries."""
    name = base(plugin.name + "-b", f"LABEL {KEPT}=agent")
    assert KEPT in plugin.refused(lambda: plugin.build(f"FROM {name}\n"))
    assert plugin.runtime("image.list", {"name": plugin.name}) == [] and left(f"{plugin.name}-b:latest")  # what it was built on is somebody else's


def test_SBX_51_one_built_on_an_image_of_the_sandboxs_own_goes_and_that_one_stays(plugin):
    own = base(f"{REPOSITORY}:{plugin.name}", "LABEL claude-sandbox.inputs=digest")
    said = plugin.refused(lambda: plugin.build(f"FROM {own}\n"))
    assert "claude-sandbox.inputs" in said and plugin.runtime("image.list", {"name": plugin.name}) == []
    assert [names for names, _ in left(own)] == [[own]]


def test_SBX_51_nobody_starts_a_container_of_it_before_it_was_looked_at(plugin, blind, monkeypatch):
    """The window: Docker gives the image its name as it ends the build, before the service can look. Whoever asks for a container of that name then waits, and is told that there is no such image."""
    built, look, ask = threading.Event(), threading.Event(), plugin.svc._ask

    def slow(op, args, **how):
        if op == "image.list" and args.get("name") == plugin.name and not built.is_set():
            assert left(f"{plugin.name}:latest"), "the check itself: Docker has not named it yet"
            built.set()
            assert look.wait(30)
        return ask(op, args, **how)
    monkeypatch.setattr(plugin.svc, "_ask", slow)
    said = {}

    def asks(what, call):
        try:
            said[what] = call()
        except Error as e:
            said[what] = e
    building = threading.Thread(target=asks, args=("build", lambda: plugin.build(f"FROM scratch\nLABEL of={plugin.name}\nLABEL {KEPT}=x\n")), daemon=True)
    building.start()
    assert built.wait(30)
    starting = [threading.Thread(target=asks, args=(what, call), daemon=True) for what, call in (
        ("workload.run", lambda: plugin.start(f"{plugin.name}:latest")),
        ("register_container", lambda: plugin.register_container({"name": f"{plugin.name}-r", "image": plugin.name, "command": "/none"})))]
    for t in starting:
        t.start()
    time.sleep(1)
    assert said == {}, f"answered before the image was looked at: {said}"
    assert "refused" == pytest.raises(Error, plugin.start, docker("images", "--quiet", "--no-trunc", plugin.name).strip()).value.kind  # by its ID, which no name keeps
    look.set()
    for t in (building, *starting):
        t.join(60)
    assert said["build"].kind == "refused" and {said["workload.run"].kind, said["register_container"].kind} == {"failed"}, said
    assert docker("ps", "--all", "--quiet", "--filter", f"name={plugin.name}").strip() == "" and left(f"{plugin.name}:latest") == []


def test_SBX_51_one_that_a_service_that_was_killed_in_between_left_is_started_by_nobody(plugin):
    """It never looked: whoever asks for a container of it has it looked at, by its name and by its ID."""
    base(plugin.name, f"LABEL {KEPT}=x")
    [found] = plugin.runtime("image.list", {"name": plugin.name})
    for image in (plugin.name, f"{plugin.name}:latest", found["id"], found["id"].removeprefix("sha256:")[:12]):
        assert plugin.name in (said := plugin.refused(lambda: plugin.start(image))) or image in said
        plugin.refused(lambda: plugin.register_container({"name": f"{plugin.name}-r", "image": image}))
    assert docker("ps", "--all", "--quiet", "--filter", f"name={plugin.name}").strip() == ""


@pytest.mark.parametrize("tag", ["", ":v1.2_x-3", "-a.b_c:latest", f"-{REPOSITORY}:claude-sandbox-host"])
def test_SBX_51_an_image_has_the_name_that_was_asked_for_and_no_other(plugin, tag):
    """What the service lets a plugin call an image is a name that Docker takes for nothing else."""
    assert plugin.build(f"FROM scratch\nLABEL of={plugin.name}\n", tag)["exit"] == 0
    wanted = plugin.name + tag
    assert [names for names, _ in left(plugin.name)] == [[wanted if ":" in wanted else f"{wanted}:latest"]]
