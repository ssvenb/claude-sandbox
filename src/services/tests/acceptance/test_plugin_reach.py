"""What a run's code may ask of the runtime port (REQUIREMENTS.md › Services › The sandbox service, SBX-46, SBX-50, SBX-51; › Runtime port, RTM-02), for part 4.3b1 of stage 4 and, of Docker Compose's label, step 1 of part 4.3b2
(ARCHITECTURE.md, What a plugin may ask): no path of the host but its run's sockets, no name of a container, an image or a label by which the sandbox finds its own, no image built from a directory or
removed, and no backend of its choice. Asked at the service's address as a plugin and as the agent of a run (runtime.py's Port), over a stand-in docker whose calls say what it was asked, and tried as whoever
wants past it would: by `..`, a link, another spelling, a second field, two calls at once, a service started again. A refusal says no more of what is there than of what is not."""
import json
import os
import re
import shutil
import tempfile
import threading
import time
from pathlib import Path

import pytest

from support.harness import load

from acceptance.services import KEY, PORTS, SANDBOX, STATE, Executor, Hold, address_of, ask, close_run, greeted, open_run, token, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID, OTHER_ID = "0a1b2c", "0d1e2f"
OTHER = f"{OTHER_ID}-1a2b3c4d"
IMAGE = "claude-sandbox-probe"
WHO = ["plugin:p", "agent:mine"]
STARTS = ["register_container", "workload.run"]


@pytest.fixture
def make(tmp_path):
    made = []

    def go(**how):
        made.append(rt.Port(tmp_path, open_=False, **how))
        return made[-1]
    yield go
    for port in made:
        port.close()


@pytest.fixture
def port(make):
    """Two runs open: rt.RUN, whose plugins and agent ask, and OTHER."""
    port = make()
    port.open()
    port.open(OTHER)
    return port


def started(port, via: str, spec: dict, who: str = "plugin:p", run: str = rt.RUN):
    """A container asked for by `register_container` or by runtime("workload.run"): the service's answer."""
    return port.call("register_container", {"spec": spec}, who, run) if via == "register_container" else \
        port.call("runtime", {"op": "workload.run", "args": spec}, who, run)


def refused(said, *named) -> bool:
    err = said.get("error") or {} if isinstance(said, dict) else {}
    return err.get("kind") == "refused" and all(n in err.get("message", "") for n in named)


def again(port) -> list:
    """The service killed and started again, both runs held anew."""
    port.daemon.kill()
    for run in (rt.RUN, OTHER):
        port.let_go(run)
    port.daemon.start()
    return [Hold(port.sb.home, run, SANDBOX[1]).ok() for run in (rt.RUN, OTHER)]


def untouched(port, before: int, what: str) -> None:
    calls = port.docker.calls()[before:]
    assert calls == [], f"{what}: docker was asked {calls}"


# --- SBX-50: a path of the host ----------------------------------------------------------------------------------------------------------------

def made(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def own_sockets(port, run: str = rt.RUN) -> dict:
    """The directories that hold the run's sockets (ARCHITECTURE.md, What a plugin may ask): one of the sandbox service's, made by `pass_socket`, and where the credential proxy and the delegation service, which
    do not run here, make theirs."""
    said = port.call("pass_socket", {"name": "s", "container_dir": f"/run/of-{run[:6]}"}, "plugin:q", run)
    assert set(said) == {"ok"}, f"SBX-06: pass_socket answered {said}"
    state = port.sb.home / STATE
    return {"its socket's": Path(said["ok"]["dir"]), "a route set's": made(state / f"credproxy/runs/{run}/net/siblings"), "a route set's for the agent": made(state / f"credproxy/runs/{run}/net/sandbox"),
            "the delegation service's": made(state / f"delegation/run-{run}")}


def not_its_own(port) -> dict:
    """Paths of the host a plugin might want, by what they are."""
    home, state = port.sb.home, port.sb.home / STATE
    own, others = own_sockets(port), own_sockets(port, OTHER)
    sockets, run = own["its socket's"], state / "sessions/runs" / rt.RUN
    volume = port.have("plugin_volume", {"name": "data"})
    assert volume == f"plugin/p/{RUN_ID}/data"
    inside, outside = sockets / "way-out", home / "way-in"  # links, both of the plugin's making, as its hook could make the first
    inside.symlink_to(home)
    outside.symlink_to(sockets)
    routes = state / f"credproxy/runs/{rt.RUN}"  # of a route set `sandbox` and `siblings` alone are the run's to have
    (routes / "net/routes.json").write_text("{}")
    page = made(run / "pages/p/socket")
    (page.parent / "log").write_text("")
    logs = made(run / "page-logs/p")  # where a page server's log lies: beside `pages`, which the run's code can write to
    made(state / f"credproxy/runs/{rt.RUN}/net/of-mine")
    beside = {"the directory of its sockets' directories": sockets.parent, "that of its page servers": run / "pages", "the directory of a page server's": page.parent, "a file beside a page server's socket's directory": page.parent / "log", "the page servers' logs": logs,
              "its route sets' own": routes, "a route set's own": routes / "net", "the proxy's file of its routes": routes / "net/routes.json", "another directory of a route set": routes / "net/of-mine",
              "beside its sockets": made(run / "sockets-of-mine"), "beside its route sets": made(state / f"credproxy/runs/{rt.RUN}-2"), "beside its delegation directory": made(state / f"delegation/run-{rt.RUN}0")}
    return {
        "the root": "/", "/etc": "/etc", "a file": "/etc/passwd", "the user's home": home, "Docker's socket": "/var/run/docker.sock", "the broker's directory": "/run/claude-sandbox",
        "a directory in /tmp": made(port.sb.tmp / "shared"), "the service key": home / KEY, "the state directory": state, "the service's directory": state / "sessions",
        "the run's own directory, whose records are the service's": run, "every route set's": state / "credproxy/runs", "the delegation service's own": state / "delegation",
        "a volume of its own by its place": home / f".local/share/claude-sandbox/plugins/p/{RUN_ID}/data", "the run's credentials by their place": made(state / f"credentials/runs/{rt.RUN}/credentials"),
        **{f"another run's: {what}": path for what, path in others.items()}, **beside,
        "up by ..": f"{sockets}/..", "far up by ..": f"{sockets}/../../../../..", "up and down again": f"{sockets}/../../../{OTHER}/sockets", "with a double slash": f"/{home}",
        "up from a route set's": f"{own['a route set\'s']}/../../../{OTHER}", "up from the delegation service's": f"{own['the delegation service\'s']}/../run-{OTHER}",
        "a link in its sockets' directory that leads out": inside, "through that link": f"{inside}/{KEY}", "a link elsewhere that leads to its sockets, for now": outside,
        "nothing there": home / "never-made", "nothing there, up by ..": f"{sockets}/../../never-made",
    }


def handed(port, path, who: str) -> dict:
    """The path named in each way there is to mount one: what the service answered, {way: the answer}. sibling_pass is a plugin's, in its turn."""
    mount = [{"source": {"host_path": str(path)}, "target": "/m", "readonly": True}]
    said = {via: started(port, via, {"name": "claude-sandbox-reach", "image": IMAGE, "mounts": mount}, who) for via in STARTS}
    for mode in ("ro", "rw"):
        said[f"pass_mount {mode}"] = port.call("pass_mount", {"host_path": str(path), "container_path": "/m", "mode": mode}, who)
    if who.startswith("plugin:"):
        said["sibling_pass"] = port.call("sibling_pass", {"helper": "pass_mount", "args": [str(path), "/m", "ro"]}, who)
    return said


def turn(port, plugin: str = "") -> None:
    """The run's job says whose hook runs now (`turn`)."""
    said = port.call("turn", {"owner": plugin} if plugin else {}, "agent:mine")
    assert "ok" in said, said


@pytest.mark.parametrize("who", WHO)
def test_SBX_50_a_path_of_the_host_that_is_none_of_the_runs_sockets_is_refused_by_name_in_every_way_to_mount_one(port, who):
    """SBX-50: the host's root, the user's home, the service key, Docker's socket, another run's sockets, a volume by its place, the run's own directory, a directory whose name only begins like the run's, a way out of
    its sockets' directory by `..` or by a link put in it, a link elsewhere that leads there for now, and paths where nothing is: with pass_mount, sibling_pass, register_container and workload.run each time
    `refused`, naming the path; docker is asked nothing, and nothing of it is in what the plugin handed (`plugin_spec`). The service started again refuses them as before."""
    paths = {what: str(path) for what, path in not_its_own(port).items()}
    plugin = who.removeprefix("plugin:") if who.startswith("plugin:") else ""
    turn(port, plugin)

    def wrong() -> dict:
        return {f"{what} ({path}), {way}": said for what, path in paths.items() for way, said in handed(port, path, who).items() if not refused(said, path)}
    before = port.asked()
    assert not (found := wrong()), f"SBX-50: {len(found)} not refused naming the path: {dict(list(found.items())[:6])}"
    untouched(port, before, "SBX-50")
    if plugin:
        turn(port)
        spec = port.call("plugin_spec", {"names": [plugin]}, "plugin:q")
        assert "ok" in spec and not [e for e in spec["ok"] if e.startswith("mount:")], f"SBX-50: a refused path was kept as handed: {spec}"
        turn(port, plugin)
    held = again(port)
    before = port.asked()
    assert not (found := wrong()), f"SBX-50: after a restart, not refused: {dict(list(found.items())[:6])}"
    untouched(port, before, "SBX-50, after a restart")
    for h in held:
        h.let_go()


def test_SBX_50_a_refusal_says_nothing_of_whether_something_is_there(port):
    """SBX-50: a file that is there, one that is not, and one in a directory that is not: in each way the same answer but for the path, so that no plugin finds out by asking what the user has."""
    home = port.sb.home
    (home / ".ssh").mkdir()
    (home / ".ssh/id_there").write_text("a key")
    turn(port, "p")
    answers = {}
    for path in (home / ".ssh/id_there", home / ".ssh/id_never", home / ".aws/id_never"):
        for way, said in handed(port, path, "plugin:p").items():
            assert refused(said, str(path)), f"SBX-50: {path}, {way}: {said}"
            answers.setdefault(way, set()).add(json.dumps(said).replace(str(path), "<path>"))
    assert all(len(said) == 1 for said in answers.values()), f"SBX-50: what is there is told from what is not: {answers}"


def binds(body: dict) -> dict:
    return {b.split(":")[1]: b.split(":")[0] for b in body["HostConfig"].get("Binds") or []}


@pytest.mark.parametrize("who", WHO)
def test_SBX_50_the_runs_own_sockets_are_mounted_as_before(port, who):
    """SBX-50, until part 4.4: the directories that the sandbox service, the credential proxy and the delegation service made for the run's sockets: taken in every way, and mounted, before and after a restart."""
    own = own_sockets(port)
    held = []
    for n, when in enumerate(("before", "after")):
        if when == "after":
            held = again(port)
        for m, (what, path) in enumerate(own.items()):
            for via in STARTS:
                name = f"claude-sandbox-socket-{n}{m}-{via[0]}"
                said = started(port, via, {"name": name, "image": IMAGE, "mounts": [{"source": {"host_path": str(path)}, "target": "/m", "readonly": True}]}, who)
                assert said == {"ok": name}, f"SBX-50: {what}, {via}, {when} a restart: {said}"
                [body] = [b for b in port.docker.created() if b["name"] == name]
                assert binds(body) == {"/m": str(path)}, f"SBX-50: {what}: {binds(body)}"
            said = port.call("pass_mount", {"host_path": str(path), "container_path": f"/m{n}{m}", "mode": "ro"}, who)
            assert "ok" in said, f"SBX-50: {what}, pass_mount: {said}"
    for h in held:
        h.let_go()


def test_SBX_50_what_plugin_spec_answered_is_mounted_and_nothing_beside_it(port):
    """SBX-50, SBX-42: a plugin passes its route sockets on (`sibling_pass`): another mounts what `plugin_spec` answered it, and is refused a way out of it by `..`."""
    path = own_sockets(port)["a route set's"]
    turn(port, "q")
    said = port.call("sibling_pass", {"helper": "pass_mount", "args": [str(path), "/routes", "ro"]}, "plugin:q")
    assert "ok" in said, f"PLG-71: {said}"
    turn(port)
    turn(port, "p")
    answered = port.call("plugin_spec", {"names": ["q"]}, "plugin:p")
    assert answered.get("ok") == [f"mount:ro:/routes:{path}"], answered

    def asked(source: str, name: str):
        return started(port, "register_container", {"name": name, "image": IMAGE, "mounts": [{"source": {"host_path": source}, "target": "/routes", "readonly": True}]})
    assert asked(str(path), "claude-sandbox-given") == {"ok": "claude-sandbox-given"}
    before, out = port.asked(), f"{path}/../../../.."
    assert refused(said := asked(out, "claude-sandbox-out"), out), f"SBX-50: {said}"
    untouched(port, before, "SBX-50")


def test_SBX_50_a_route_sets_and_the_delegation_services_directories_go_by_the_path_as_written_alone(port):
    """SBX-50, from part 4.3b2 on: the sandbox service's container has neither the credential proxy's directory nor the delegation service's: a container with `sandbox` or `siblings` of a route set of the run mounted, or the run's directory of the delegation service, is asked of Docker though the service finds nothing
    there (what is not there the broker refuses, SEC-118); of another run's, of a neighbour or by `..` it is refused as ever; and one of the run's own sockets' directories, which it does have, only where it is there."""
    state = port.sb.home / STATE
    port.call("pass_socket", {"name": "s", "container_dir": "/run/s"}, "plugin:q")
    for n, path in enumerate((f"credproxy/runs/{rt.RUN}/net/sandbox", f"credproxy/runs/{rt.RUN}/net/siblings", f"delegation/run-{rt.RUN}")):
        assert not (state / path).exists(), "the check itself: it is there"
        name = f"claude-sandbox-written-{n}"
        started(port, "register_container", {"name": name, "image": IMAGE, "mounts": [{"source": {"host_path": str(state / path)}, "target": "/m", "readonly": True}]})
        made_ = [c for c in port.docker.calls("create") if c[1] == name]
        assert made_ and f"{state / path}:/m:ro" in made_[0][2]["HostConfig"]["Binds"], f"SBX-50: {path}, which the service does not see, was not asked of Docker"
    before = port.asked()
    for path in (f"credproxy/runs/{OTHER}/net/sandbox", f"credproxy/runs/{rt.RUN}/net/routes.json", f"credproxy/runs/{rt.RUN}/net", f"credproxy/runs/{rt.RUN}/net/sandbox/../../../{OTHER}/net/sandbox", f"delegation/run-{OTHER}", f"delegation/run-{rt.RUN}0",
                 f"sessions/runs/{rt.RUN}/sockets/99"):
        said = started(port, "register_container", {"name": "claude-sandbox-written", "image": IMAGE, "mounts": [{"source": {"host_path": str(state / path) if ".." not in path else f"{state}/{path}"}, "target": "/m", "readonly": True}]})
        assert refused(said, path), f"SBX-50: {path}: {said}"
    untouched(port, before, "SBX-50")


@pytest.mark.parametrize("home", ["a short HOME", "a long HOME"])
def test_SBX_50_SBX_23_a_page_server_mounts_its_sockets_directory_and_not_what_holds_it(tmp_path, home):
    """SBX-50, SBX-23: a page server's socket lies in the run's `…/pages`, also where that path is too long for a socket's address, and never in /tmp, which another container has not (ARCHITECTURE.md, Between 4.3b2 and 4.4): its plugin registers a container with
    the directory mounted, as VS Code's does, and is refused the directory above, and another in /tmp."""
    folder = Path(tempfile.mkdtemp(prefix="ph-", dir="/tmp")) if home == "a short HOME" else made(tmp_path / ("a-long-way-" * 9))
    port = rt.Port(folder)
    try:
        with Executor(port.sb.home, SANDBOX[1], f"executor@{rt.RUN}") as executor:
            answers = []
            asking = threading.Thread(target=lambda: answers.append(ask(port.sb.home, "page_server", {"run": rt.RUN, "plugin": "p"}, None, SANDBOX[1])), daemon=True)
            asking.start()
            job = executor.job()
            assert job["kind"] == "page-server", job
            directory = os.path.dirname(json.loads(job["input"])["socket"])
            assert os.path.isdir(directory) and Path(directory).is_relative_to(port.sb.home / STATE / "sessions/runs" / rt.RUN / "pages"), f"SBX-50: with {home} the socket lies in {directory}"

            def asked(source: str):
                return started(port, "register_container", {"name": "claude-sandbox-page", "image": IMAGE, "mounts": [{"source": {"host_path": source}, "target": source, "readonly": False}]})
            assert asked(directory) == {"ok": "claude-sandbox-page"}, "SBX-50: a page server's own directory is refused"
            before = port.asked()
            for other in (f"{directory}/../..", "/tmp", str(made(tmp_path / "sandbox-page-other"))):
                assert refused(said := asked(other), other), f"SBX-50: {other}: {said}"
            untouched(port, before, "SBX-50")
            executor.tell(job, exit=1, last=True)
            asking.join(30)
    finally:
        port.close()
        if home == "a short HOME":
            shutil.rmtree(folder, ignore_errors=True)


# --- SBX-51: images and labels -------------------------------------------------------------------------------------------------------------------

DIGEST = "sha256:" + "a" * 64
THE_SANDBOXS = [name for base in ("claude-sandbox-host", "claude-agent") for name in (
    base, f"{base}:latest", f"{base}:claude-project-widget", f"docker.io/{base}", f"docker.io/library/{base}:latest", f"index.docker.io/library/{base}", f"library/{base}", f"{base}@{DIGEST}", f"{base}:x@{DIGEST}")]
# ARCHITECTURE.md, What a plugin may ask: each after `claude-sandbox.`
LABELS = ["owner", "kind", "service", "session", "run", "home", "container", "tied", "log", "mounted", "inputs", "agent", "name", "file", "host-image", "arg.agent_version", "arg.x"]
COMPOSE = "com.docker.compose.project"  # by which Docker Compose finds the stack's containers, where its value is the stack's project, claude-sandbox
RECIPES = {
    "a LABEL": "FROM scratch\nLABEL claude-sandbox.inputs=x\n",
    "in small letters": "FROM scratch\nlabel claude-sandbox.owner=0\n",
    "quoted": 'FROM scratch\nLABEL "claude-sandbox.run"="x"\n',
    "the second of one LABEL, on a line of its own": "FROM scratch\nLABEL mine=1 \\\n      claude-sandbox.tied=x\n",
    "in the older form": "FROM scratch\nLABEL claude-sandbox.home x\n",
    "for whoever builds on it": "FROM scratch\nONBUILD LABEL claude-sandbox.session=x\n",
    "put together from a build argument": "FROM scratch\nARG WHICH=claude-sandbox.service\nLABEL ${WHICH}=agent\n",
    "Compose's, with the stack's project": f"FROM scratch\nLABEL {COMPOSE}=claude-sandbox\n",
    "Compose's, quoted": f'FROM scratch\nLABEL "{COMPOSE}"="claude-sandbox"\n',
    "Compose's, after one of the plugin's own": f"FROM scratch\nlabel mine=1 \\\n  {COMPOSE}='claude-sandbox'\n",
    "Compose's, in the older form": f"FROM scratch\nLABEL {COMPOSE} claude-sandbox\n",
    "Compose's, for whoever builds on it": f"FROM scratch\nONBUILD LABEL {COMPOSE}=claude-sandbox\n",
    "another reader": "# syntax=example.com/a-reader\nFROM scratch\n",
}


@pytest.mark.parametrize("who", WHO)
def test_SBX_51_no_image_is_built_under_a_name_of_the_sandboxs_or_from_a_directory_and_none_is_removed(port, tmp_path, who):
    """SBX-51: image.build named `claude-sandbox-host`, which the services would run after the next boot, or `claude-agent`, with any tag, by digest, and in each spelling Docker takes for the same name; under one that is not of the form `claude-sandbox-<name>[:<tag>]`; read by another reader than Docker's own; from a `context`,
    also under a name that is the plugin's to use, whether the directory is there or not; image.remove of an image of the sandbox's, of the plugin's own and of none: `refused`, naming the operation and the field, docker asked
    nothing, also once the service has started again."""
    (tmp_path / "context").mkdir()
    (tmp_path / "context/Dockerfile").write_text("FROM scratch\n")
    asked = [("image.build", "name", {"name": name, "recipe": "FROM scratch\n"}) for name in THE_SANDBOXS]
    asked += [("image.build", "name", {"name": name, "recipe": "FROM scratch\n"}) for name in ("alpine", "claude-sandbox", "claude-sandbox-", "registry.example.com/claude-sandbox-probe", f"{IMAGE}@{DIGEST}", f"{IMAGE}:")]
    asked += [("image.build", "args", {"name": IMAGE, "recipe": "FROM scratch\n", "args": {"BUILDKIT_SYNTAX": "example.com/a-reader"}})]
    asked += [("image.build", "context", {"name": IMAGE, "context": path}) for path in (str(tmp_path / "context"), str(port.sb.home / STATE), "/never-made")]
    asked += [("image.remove", "ids", {"ids": ids}) for ids in ([DIGEST], ["claude-sandbox-host"], [IMAGE], [])]

    def wrong() -> list:
        return [(op, args, said) for op, field, args in asked if not refused(said := port.call("runtime", {"op": op, "args": args}, who), op, *([field] if op == "image.build" else []))]
    for when in ("before", "after"):
        held = again(port) if when == "after" else []
        before = port.asked()
        assert not (found := wrong()), f"SBX-51: {when} a restart, not refused naming the operation and the field: {found[:5]}"
        untouched(port, before, f"SBX-51, {when} a restart")
        for h in held:
            h.let_go()


@pytest.mark.parametrize("who", WHO)
def test_SBX_51_no_container_and_no_image_gets_a_label_by_which_the_sandbox_finds_its_own(port, who):
    """SBX-51: each label ARCHITECTURE.md lists, alone and beside one that is the plugin's to give, on a container (register_container, workload.run) and on an image: `refused`, naming the operation and `labels`, docker
    asked nothing; and the container of that name the plugin registered before runs on (SBX-13 would have removed it first)."""
    assert port.register({"name": "claude-sandbox-mine", "image": IMAGE}, who=who) == "claude-sandbox-mine"
    before, wrong = port.asked(), {}
    for label, value in ({f"claude-sandbox.{label}": str(os.getuid()) for label in LABELS} | {COMPOSE: "claude-sandbox"}).items():
        for more in ({}, {"claude-sandbox.probe": "x"}):
            labels = {**more, label: value}
            spec = {"name": "claude-sandbox-mine", "image": IMAGE, "labels": labels}
            for op, said in {**{via: started(port, via, spec, who) for via in STARTS},
                             "image.build": port.call("runtime", {"op": "image.build", "args": {"name": IMAGE, "recipe": "FROM scratch\n", "labels": labels}}, who)}.items():
                if not refused(said, op, "labels"):
                    wrong[f"{label}, {op}{', beside its own' if more else ''}"] = said
    assert not wrong, f"SBX-51: {len(wrong)} not refused naming the operation and the field: {dict(list(wrong.items())[:5])}"
    untouched(port, before, "SBX-51")
    assert port.containers() == ["claude-sandbox-mine"], port.containers()


@pytest.mark.parametrize("how", RECIPES)
def test_SBX_51_a_recipe_gives_an_image_no_such_label_either(port, how):
    """SBX-51: the label set by the recipe's own text in place of the field `labels`: every container of the image would have it; Docker Compose's too, where its value is the stack's project. `refused`, naming `image.build` and `recipe`, docker asked nothing."""
    before = port.asked()
    said = port.call("runtime", {"op": "image.build", "args": {"name": IMAGE, "recipe": RECIPES[how]}})
    assert refused(said, "image.build", "recipe"), f"SBX-51: {how}: {said}"
    untouched(port, before, "SBX-51")


@pytest.mark.parametrize("who", WHO)
def test_SBX_51_an_image_of_the_plugins_own_is_built_from_a_recipe_and_listed_as_before(port, who):
    """SBX-51: what is the plugin's to use: a name that is only like one of the sandbox's, labels of its own, in the field and in the recipe, Docker Compose's with another project's value among them, and a recipe that has the sandbox's words elsewhere."""
    recipe = f"FROM scratch\n# LABEL claude-sandbox.inputs=x\nLABEL claude-sandbox.probe=x mine=y {COMPOSE}=widget com.docker.compose.service=agent\nLABEL {COMPOSE} claude-sandbox-widget\nENV OF=claude-sandbox.run\n"
    for name in ("claude-sandbox-vscode", "claude-sandbox-host-tools", "claude-sandbox-claude-agent"):
        said = port.call("runtime", {"op": "image.build", "args": {"name": name, "recipe": recipe, "labels": {"claude-sandbox.probe": "x"}}}, who)
        assert said.get("ok", {}).get("exit") == 0, f"SBX-51: {name}: {said}"
        [asked] = [c for c in port.docker.calls("build") if name in c]
        assert "claude-sandbox.probe=x" in asked, asked
    assert "ok" in port.call("runtime", {"op": "image.list", "args": {"name": "claude-sandbox-vscode"}}, who)


# --- SBX-46: a container's name -------------------------------------------------------------------------------------------------------------------

NAMES = {"its own agent's": f"sandbox-{RUN_ID}", "another run's agent's": f"sandbox-{OTHER_ID}", "the agent's of a run there is not": "sandbox-ffffff",
         "a run's own": "claude-sandbox-run-1a2b3c4d", "a run's executor's": "claude-sandbox-executor-1a2b3c4d", "a plugin's process's": "claude-sandbox-plugin-1a2b3c4d-broker",
         **{f"the {name} service's": f"claude-sandbox-{name}-1" for name in PORTS}, "a service's second": "claude-sandbox-agent-2", "a service's tenth": "claude-sandbox-credentials-10"}
SAYS = re.compile(r"not the plugin's to use")  # SBX-46: the message says so


@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("via", STARTS)
def test_SBX_46_a_name_of_the_sandboxs_own_is_refused_whether_or_not_there_is_such_a_container(port, via, who):
    """SBX-46: an agent's container's name, the run's own agent's among them, one of a run's own containers, a service's, the first of its kind or a later one: `refused`, naming the container and saying that the name is
    not the plugin's to use; docker is asked nothing. With a container of each name there the answers are the same, byte for byte, and each container is as it was; once the run has closed too. The service started again refuses as before."""
    def answers() -> dict:
        before = port.asked()
        said = {what: started(port, via, {"name": name, "image": IMAGE}, who) for what, name in NAMES.items()}
        untouched(port, before, "SBX-46")
        return said
    first = answers()
    wrong = {what: said for what, said in first.items() if not refused(said, NAMES[what]) or not SAYS.search(said["error"]["message"])}
    assert not wrong, f"SBX-46: not refused, naming the container and that its name is not the plugin's to use: {wrong}"
    assert port.containers() == [], port.containers()
    for name in NAMES.values():
        port.add(name)
    file = port.docker.dir / "containers.json"
    there = json.loads(file.read_text())
    assert answers() == first, "SBX-46: the refusal says whether there is such a container"
    held = again(port)
    assert answers() == first, "SBX-46: not refused as before once the service has started again"
    close_run(port.sb.home, rt.RUN, SANDBOX[1])
    time.sleep(1)  # what the run's end has removed (SBX-14) is gone by then
    own_agents = f"/sandbox-{RUN_ID}"
    assert [c for c in json.loads(file.read_text()) if c["Name"] != own_agents] == [c for c in there if c["Name"] != own_agents], "SBX-46: a container was removed with the run"
    for h in held:
        h.let_go()


def test_SBX_46_names_that_are_only_like_the_sandboxs_are_the_plugins_to_use(port):
    """SBX-46: today's plugins' names among them (ARCHITECTURE.md: six hexadecimal digits and nothing after them; a service's name and a number)."""
    for name in (f"sandbox-demo-{RUN_ID}", f"sandbox-{RUN_ID}-demo", f"claude-sandbox-vscode-1000-{RUN_ID}", "claude-sandbox-agent-status", "claude-sandbox-runner-1", "sandbox-agent"):
        assert port.register({"name": name, "image": IMAGE}) == name


@pytest.mark.parametrize("via", STARTS)
def test_SBX_46_a_name_tied_to_another_open_run_is_refused_and_its_container_runs_on(port, via):
    """SBX-46, SBX-14: a container one run's plugin registered: another run's plugin and agent are refused its name; it is the first run's still, and ends with that one and not with the other."""
    name = "claude-sandbox-shared"
    port.register({"name": name, "image": IMAGE}, run=OTHER)
    there, before = port.docker.dir.joinpath("containers.json").read_text(), port.asked()
    for who in WHO:
        said = started(port, via, {"name": name, "image": IMAGE}, who)
        assert refused(said, name) and SAYS.search(said["error"]["message"]), f"SBX-46: {who}: {said}"
    untouched(port, before, "SBX-46")
    close_run(port.sb.home, rt.RUN, SANDBOX[1])
    time.sleep(1)
    assert port.docker.dir.joinpath("containers.json").read_text() == there, "SBX-46: the other run's container went with this one"
    close_run(port.sb.home, OTHER, SANDBOX[1])
    assert until(lambda: port.containers() == [], 10), f"SBX-14: {port.containers()}"


def test_SBX_46_of_two_runs_that_ask_for_one_name_at_once_one_has_it_and_the_other_ties_nothing(make):
    """SBX-46: two runs' plugins register one name side by side, ten times over: one is answered its name, the other `refused`, and the end of the refused one's run leaves the container."""
    port = make()
    for n in range(10):
        runs = [f"{n:06x}-aaaaaaaa", f"{n + 100:06x}-bbbbbbbb"]
        for run in runs:
            port.open(run)
        name, said, go = f"claude-sandbox-both-{n}x", {}, threading.Barrier(2)

        def register(run):
            go.wait()
            said[run] = started(port, "register_container", {"name": name, "image": IMAGE}, run=run)
        threads = [threading.Thread(target=register, args=(run,)) for run in runs]
        for t in threads:
            t.start()
        for t in threads:
            t.join(60)
        [won] = [run for run in runs if said[run] == {"ok": name}] or [None]
        assert won, f"SBX-46: neither run has it: {said}"
        [lost] = [run for run in runs if run != won]
        assert refused(said[lost], name), f"SBX-46: {said}"
        close_run(port.sb.home, lost, SANDBOX[1])
        time.sleep(0.3)
        assert name in port.containers(), "SBX-46: the refused run's end removed the other's container"
        close_run(port.sb.home, won, SANDBOX[1])
        assert until(lambda: name not in port.containers(), 10), "SBX-14"


def slow_removal(port, seconds: float) -> Path:
    """Docker takes that long to remove a container from now on: the file that is there once it was asked to."""
    asked = port.sb.tmp / "removal-asked"
    docker = port.sb.bin / "docker"
    docker.write_text(docker.read_text().replace("\nexec ", f'\n[ "$1" != rm ] || {{ touch "{asked}"; sleep {seconds:g}; }}\nexec ', 1))
    return asked


@pytest.mark.parametrize("via", STARTS)
def test_SBX_46_a_name_of_a_run_that_has_closed_is_waited_for_until_its_container_is_gone(port, via):
    """SBX-46: a run closes, and Docker takes 5 s to remove its container: another run's plugin that asks for the name meanwhile is answered it once the container is gone, no sooner; the new one runs, and is not removed by the first run's end."""
    name = "claude-sandbox-shared"
    port.register({"name": name, "image": IMAGE, "env": {"N": "1"}}, run=OTHER)
    removing = slow_removal(port, 5)
    closing = threading.Thread(target=close_run, args=(port.sb.home, OTHER, SANDBOX[1]), daemon=True)
    closing.start()
    assert until(removing.exists, 20, 0.05), "SBX-14: the closed run's container is not removed"
    said = started(port, via, {"name": name, "image": IMAGE, "env": {"N": "2"}})
    assert said == {"ok": name}, f"SBX-46: {said}"
    calls = [c[0] for c in port.docker.calls() if c[0] in ("create", "rm")]
    assert calls[:3] == ["create", "rm", "create"], f"SBX-46: {calls}"
    closing.join(30)
    time.sleep(6)
    assert port.containers() == [name] and "N=2" in port.docker.created()[-1]["Env"], f"SBX-46: the new container is gone: {port.containers()}"


def test_SBX_46_a_name_whose_container_does_not_go_is_refused_after_30_s(port):
    """SBX-46: Docker does not remove the closed run's container at all: the wait ends after 30 s, `refused`, and the container is left as it is."""
    name = "claude-sandbox-shared"
    port.register({"name": name, "image": IMAGE}, run=OTHER)
    removing = slow_removal(port, 600)
    closing = threading.Thread(target=close_run, args=(port.sb.home, OTHER, SANDBOX[1]), daemon=True)
    closing.start()
    assert until(removing.exists, 20, 0.05), "SBX-14: the closed run's container is not removed"
    began = time.monotonic()
    with greeted(address_of(port.sb.home, SANDBOX[1]), token(port.sb.home, f"plugin:p@{rt.RUN}"), timeout=90) as w:
        said = w.call("register_container", {"spec": {"name": name, "image": IMAGE}})
    took = time.monotonic() - began
    assert refused(said, name), f"SBX-46: {said}"
    assert 25 <= took < 60, f"SBX-46: refused after {took:.0f} s"
    assert port.containers() == [name] and len(port.docker.created()) == 1


SQUATTER = '''
import json, os

def register(api):
    api.on_start(start)

def start(run):
    name = "sandbox-" + run.env["RUN_ID"]
    for ask in (lambda: run.register_container({"name": name, "image": "claude-agent:x"}), lambda: run.runtime("workload.run", {"name": name, "image": "claude-agent:x"})):
        try:
            said = {"ok": ask()}
        except Exception as e:
            said = {"kind": getattr(e, "kind", None), "text": str(e)}
        with open(os.environ["LOG"], "a") as f:
            f.write(json.dumps(said) + "\\n")
'''


def test_SBX_46_a_hook_that_asks_for_its_agents_name_is_refused_and_the_run_starts_all_the_same(cred):
    """SBX-46 in a run end to end: a plugin's hook registers and starts a container under the name of the run's own agent's: both refused, and the agent's container is started under it and runs: the run ends with exit status 0."""
    cred.plugin("squatter", SQUATTER)
    done = cred("squatter")
    name = f"sandbox-{cred.sb.env['RUN_ID']}"
    assert len(done.log) == 2 and all(e.get("kind") == "refused" and name in e["text"] for e in done.log), f"SBX-46: {done.log}\n{done.said[-1500:]}"
    assert done.returncode == 0, f"SBX-46: the run failed for it: exit {done.returncode}\n{done.said[-2500:]}"
    created = [b["name"] for b in rt.FakeDocker(cred.sb.tmp / "fake-docker").created() if not b["name"].startswith("claude-sandbox-executor-")]
    assert created == [name], f"SBX-46: {created}"


# --- RTM-02: whose Docker ----------------------------------------------------------------------------------------------------------------------------

def test_RTM_02_a_runs_environment_does_not_choose_the_backend(make, tmp_path):
    """RTM-02: a run opened with another broker's socket, another DOCKER_HOST and a `docker` of its own first on its PATH: every request of its plugin, and what the service does for the run itself (a network, a removal as
    the run closes), goes to the backend that the service's own environment gives; neither of the run's is asked anything."""
    port, broker = make(), rt.Broker()
    theirs = made(tmp_path / "theirs")
    (theirs / "docker").write_text(f'#!/bin/sh\necho "$*" >>"{theirs}/asked"\nexit 1\n')
    (theirs / "docker").chmod(0o755)
    env = {**port.env, "PATH": f"{theirs}:{port.env['PATH']}", "CLAUDE_SANDBOX_BROKER": str(broker.path), "DOCKER_HOST": f"unix://{theirs}/none.sock", "DOCKER_CONTEXT": "theirs",
           "RUN_ID": RUN_ID, "RUN_DATE": "20261224", "AGENT": "mine"}
    try:
        said = open_run(port.sb.home, rt.RUN, env, SANDBOX[1], agent="mine", plugins=[{"name": "p", "sibling": False}])
        assert "ok" in said, said
        assert port.register({"name": "claude-sandbox-mine", "image": IMAGE, "outbound": True}) == "claude-sandbox-mine"
        assert [w["name"] for w in port.ok("workload.list")] == ["claude-sandbox-mine"]
        assert port.ok("image.build", name=IMAGE, recipe="FROM scratch\n")["exit"] == 0
        close_run(port.sb.home, rt.RUN, SANDBOX[1])
        assert until(lambda: port.containers() == [], 10), f"RTM-02, SBX-14: {port.containers()}"
        assert broker.asked == [], f"RTM-02: the run's broker was asked {broker.asked}"
        assert not (theirs / "asked").exists(), f"RTM-02: the run's docker was run: {(theirs / 'asked').read_text()}"
    finally:
        broker.close()


def test_RTM_02_no_caller_names_a_backend(port):
    """RTM-02: `runtime_ready` takes no environment (ARCHITECTURE.md, its row): it answers for the runtime of the service's own; and `remove_container`, handed another's, does not go by it."""
    with port.daemon.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert ops["runtime_ready"]["args"] == {}, f"RTM-02: runtime_ready takes {ops['runtime_ready']['args']}"
    assert port.drive("runtime_ready") is True
    port.add("sandbox-ffffff")
    broker = rt.Broker()
    try:
        more = {"env": {**port.env, "CLAUDE_SANDBOX_BROKER": str(broker.path)}} if "env" in ops["remove_container"]["args"] else {}
        port.drive("remove_container", container="sandbox-ffffff", **more)
        assert broker.asked == [] and port.containers() == [], f"RTM-02: {broker.asked}, {port.containers()}"
    finally:
        broker.close()
