"""What a run's code may ask of the runtime port (REQUIREMENTS.md › Services › The sandbox service, SBX-08, SBX-46, SBX-51; › Runtime port, RTM-02, RTM-19), for part 4.3b1 of stage 4 and, of Docker Compose's label, step 1 of part 4.3b2
and, of the host's paths and ports, step 6 of part 4.4 (ARCHITECTURE.md, What a plugin may ask): no path and no port of the host, no name of a container, an image or a label by which the sandbox finds its own, no image built from a directory or
removed, and no backend of its choice. Asked at the service's address as a plugin and as the agent of a run (runtime.py's Port), over a stand-in docker whose calls say what it was asked, and tried as whoever
wants past it would: by `..`, a link, another spelling, a second field, two calls at once, a service started again. A refusal says no more of what is there than of what is not."""
import json
import os
import re
import threading
import time
from pathlib import Path

import pytest


from acceptance.services import KEY, PORTS, SANDBOX, STATE, Hold, address_of, close_run, greeted, open_run, token, until
from acceptance.stack_stub import DRIVERS

from acceptance import runtime_port as rt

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
    calls = port.since(before)
    assert calls == [], f"{what}: docker was asked {calls}"


# --- RTM-19, SBX-08: a path of the host -------------------------------------------------------------------------------------------------------------

def made(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def not_its_own(port) -> dict:
    """Paths of the host a plugin might want, by what they are."""
    home, state = port.sb.home, port.sb.home / STATE
    volume = port.have("plugin_volume", {"name": "data"})
    assert volume == f"plugin/p/{RUN_ID}/data"
    sockets = made(state / f"sessions/runs/{rt.RUN}/sockets/1a2b3c4d")  # where a service of before part 4.4 made one for a socket of the run's
    outside = home / "way-in"  # a link of the plugin's making
    outside.symlink_to(state)
    return {
        "the root": "/", "a file": "/etc/passwd", "the user's home": home, "Docker's socket": "/var/run/docker.sock", "the broker's directory": "/run/claude-sandbox", "a directory in /tmp": made(port.sb.tmp / "shared"),
        "the service key": home / KEY, "the service's directory": state / "sessions", "the run's own directory": state / "sessions/runs" / rt.RUN, "where its sockets were": sockets,
        "the credential proxy's of the run": made(state / f"credproxy/runs/{rt.RUN}"), "the delegation service's of the run": made(state / f"delegation/run-{rt.RUN}"), "another run's": made(state / f"sessions/runs/{OTHER}"),
        "a volume of its own by its place": home / f".local/share/claude-sandbox/plugins/p/{RUN_ID}/data", "the run's credentials by their place": made(state / f"credentials/runs/{rt.RUN}/credentials"),
        "up by ..": f"{sockets}/../../../../..", "a link": outside, "nothing there": home / "never-made",
    }


SOURCES = {"by the field of before": lambda path: {"host_path": path}, "as the source itself": lambda path: path, "as a volume's name": lambda path: {"volume": path}, "as a secret's name": lambda path: {"secret": path},
           "beside its own volume": lambda path: {"volume": f"plugin/p/{RUN_ID}/data", "host_path": path}}


@pytest.mark.parametrize("who", WHO)
def test_RTM_19_SBX_08_a_path_of_the_host_is_no_mounts_source_in_any_container_a_runs_code_starts(port, who):
    """RTM-19, RTM-03: the host's root, the user's home, the service key, Docker's socket, another run's directory, the run's own, a volume by its place, a way out by `..`, a link and paths where nothing is, each as a mount's source in every way a
    request may hold it, with register_container and workload.run: `refused`, naming the field `mounts`, in the same words but for the path, so that no plugin finds out by asking what the user has; docker is asked nothing. The service started again refuses them as before."""
    paths = {what: str(path) for what, path in not_its_own(port).items()}

    def wrong() -> dict:
        found, words = {}, {}
        for what, path in paths.items():
            for how, source in SOURCES.items():
                for via in STARTS:
                    said = started(port, via, {"name": "claude-sandbox-reach", "image": IMAGE, "mounts": [{"source": source(path), "target": "/m", "readonly": True}]}, who)
                    words.setdefault((how, via), {})[what] = json.dumps(said).replace(json.dumps(path)[1:-1], "<path>") if len(path) > 1 else None
                    if not refused(said, "mounts"):
                        found[f"{what} ({path}), {how}, {via}"] = said
        return found or {f"{way}: not in the same words": said for way, said in words.items() if len(set(filter(None, said.values()))) != 1}
    before = port.asked()
    assert not (found := wrong()), f"RTM-19: {len(found)}: {dict(list(found.items())[:6])}"
    untouched(port, before, "RTM-19")
    held = again(port)
    before = port.asked()
    assert not (found := wrong()), f"RTM-19: after a restart: {dict(list(found.items())[:6])}"
    untouched(port, before, "RTM-19, after a restart")
    for h in held:
        h.let_go()


def turn(port, plugin: str = "") -> None:
    """The run's job says whose hook runs now (`turn`)."""
    said = port.call("turn", {"owner": plugin} if plugin else {}, "agent:mine")
    assert "ok" in said, said


@pytest.mark.parametrize("gone, args", [("pass_mount", {"host_path": "/etc", "container_path": "/m", "mode": "ro"}), ("pass_port", {"container_port": "5173", "host_port": "", "host_ip": ""})], ids=["pass_mount", "pass_port"])
def test_SBX_08_a_helper_for_a_path_or_a_port_of_the_host_is_there_no_more_than_one_that_never_was(port, gone, args):
    """SBX-08: `pass_mount` and `pass_port`, asked as ops by a plugin and by the agent of the run, and named to `sibling_pass` in the plugin's turn: answered as a helper that never was, word for word but its name (`unknown_op`, and what sibling_pass says of any
    other text); docker is asked nothing, and nothing of either is in what the plugin hands the containers beside the sandbox (`plugin_spec`)."""
    never = "pass_nothing"

    def asked(name: str, op: str, given: dict, who: str) -> str:
        return json.dumps(port.call(op, given, who)).replace(name, "<helper>")
    before = port.asked()
    for who in WHO:
        turn(port, "p" if who.startswith("plugin:") else "")
        said = asked(gone, gone, args, who)
        assert json.loads(said).get("error", {}).get("kind") == "unknown_op" and said == asked(never, never, args, who), f"SBX-08: {gone} as {who}: {said}"
    turn(port, "p")
    said, others = (asked(name, "sibling_pass", {"helper": name, "args": list(map(str, args.values()))}, "plugin:p") for name in (gone, never))
    assert "error" in json.loads(said) and said == others, f"SBX-08: sibling_pass of {gone}: {said}, and of one that never was: {others}"
    untouched(port, before, "SBX-08")
    turn(port)
    spec = port.call("plugin_spec", {"names": ["p"]}, "plugin:q")
    assert "ok" in spec and not [e for e in spec["ok"] if not e.startswith("volume:")], f"SBX-08: something of it was kept as handed: {spec}"


# --- SBX-51: images and labels -------------------------------------------------------------------------------------------------------------------

DIGEST = "sha256:" + "a" * 64
THE_SANDBOXS = [name for base in ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server", "claude-agent") for name in (
    base, f"{base}:latest", f"{base}:an-agent-project-widget", f"docker.io/{base}", f"ghcr.io/an-owner/{base}@{DIGEST}", f"docker.io/library/{base}:latest", f"index.docker.io/library/{base}", f"library/{base}", f"{base}@{DIGEST}", f"{base}:x@{DIGEST}")]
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
    """SBX-51: image.build named as one of the three images of STK-38 or `claude-sandbox-web-server`, which the stack would run after the next boot, or `claude-agent`, with any tag, by digest, and in each spelling Docker takes for the same name; under one that is not of the form `claude-sandbox-<name>[:<tag>]`; read by another reader than Docker's own; from a `context`,
    also under a name that is the plugin's to use, whether the directory is there or not; image.remove of an image of the sandbox's, of the plugin's own and of none: `refused`, naming the operation and the field, docker asked
    nothing, also once the service has started again."""
    (tmp_path / "context").mkdir()
    (tmp_path / "context/Dockerfile").write_text("FROM scratch\n")
    asked = [("image.build", "name", {"name": name, "recipe": "FROM scratch\n"}) for name in THE_SANDBOXS]
    asked += [("image.build", "name", {"name": name, "recipe": "FROM scratch\n"}) for name in ("alpine", "claude-sandbox", "claude-sandbox-", "registry.example.com/claude-sandbox-probe", f"{IMAGE}@{DIGEST}", f"{IMAGE}:")]
    asked += [("image.build", "args", {"name": IMAGE, "recipe": "FROM scratch\n", "args": {"BUILDKIT_SYNTAX": "example.com/a-reader"}})]
    asked += [("image.build", "context", {"name": IMAGE, "context": path}) for path in (str(tmp_path / "context"), str(port.sb.home / STATE), "/never-made")]
    asked += [("image.remove", "ids", {"ids": ids}) for ids in ([DIGEST], ["claude-sandbox-runs"], [IMAGE], [])]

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
    for name in ("claude-sandbox-vscode", "claude-sandbox-runs-tools", "claude-sandbox-web-server-tools", "claude-sandbox-claude-agent"):
        said = port.call("runtime", {"op": "image.build", "args": {"name": name, "recipe": recipe, "labels": {"claude-sandbox.probe": "x"}}}, who)
        assert said.get("ok", {}).get("exit") == 0, f"SBX-51: {name}: {said}"
        [asked] = [c for c in port.docker.calls("build") if name in c]
        assert "claude-sandbox.probe=x" in asked, asked
    assert "ok" in port.call("runtime", {"op": "image.list", "args": {"name": "claude-sandbox-vscode"}}, who)


# --- SBX-46: a container's name -------------------------------------------------------------------------------------------------------------------

NAMES = {"its own agent's": f"sandbox-{RUN_ID}", "another run's agent's": f"sandbox-{OTHER_ID}", "the agent's of a run there is not": "sandbox-ffffff",
         "a run's own": "claude-sandbox-run-1a2b3c4d", "a run's executor's": "claude-sandbox-executor-1a2b3c4d", "a plugin's process's": "claude-sandbox-plugin-1a2b3c4d-broker",
         **{f"the {name} service's": f"claude-sandbox-{name}-1" for name in PORTS}, "a service's second": "claude-sandbox-agent-2", "a service's tenth": "claude-sandbox-credentials-10",
         "an agent's sign-in's": "claude-sandbox-sign-in-1a2b3c4d", **{f"the stack's, {name}": f"claude-sandbox-{name}-1" for name in ("user-executor", "sweep", *(c for its in DRIVERS.values() for c in its.get("containers", {})))}}
SAYS = re.compile(r"not the plugin's to use")  # SBX-46: the message says so


@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("via", STARTS)
def test_SBX_46_a_name_of_the_sandboxs_own_is_refused_whether_or_not_there_is_such_a_container(port, via, who):
    """SBX-46: an agent's container's name, the run's own agent's among them, one of a run's own containers, a service's or another of the stack's (STK-30), the first of its kind or a later one, one of an agent's sign-in (SBX-57): `refused`, naming the container and saying that the name is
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
    """RTM-02: `runtime_ready` takes no environment (ARCHITECTURE.md, its row): it answers for the runtime of the service's own; and `remove_container` takes the container's name alone."""
    with port.daemon.wire() as w:
        ops = w.call("hello")["ok"]["ops"]
    assert ops["runtime_ready"]["args"] == {}, f"RTM-02: runtime_ready takes {ops['runtime_ready']['args']}"
    assert set(ops["remove_container"]["args"]) == {"container"}, f"RTM-02: remove_container takes {ops['remove_container']['args']}"
    assert port.drive("runtime_ready") is True
    port.add("sandbox-ffffff")
    port.drive("remove_container", container="sandbox-ffffff")
    assert port.containers() == [], port.containers()
