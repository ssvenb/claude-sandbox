"""src/services/sandbox/host/sandbox.py, the container program: a run's image and container, around a
stand-in for the runtime port; and the program itself: what it is handed, and on what."""
import json
import os
import signal
import sys

import pytest
from support.harness import REPO

from common.host import Die
from orchestration.host import Failed, Refused
from services.sandbox.host import sandbox

ARGS = ["--build-arg", "AGENT=claude", "--build-arg", "ENABLED_PLUGINS=demo"]


TAG = sandbox.image_tag("claude", "project", "app")


class Runtime:
    """The runtime port as sandbox.py asks it: what it was asked in .calls ((operation, fields)), an image
    labelled .label already there, .built the images the sandbox's run built (image.list's, built=True),
    .codes for the build, the container and the removal of old images."""

    def __init__(self, label="", build=0, run=0):
        self.calls, self.label, self.codes, self.built = [], label, {"build": build, "run": run}, []

    def describe(self):
        return "a stand-in"

    def images(self, name):
        return [{"id": "i", "names": [name], "labels": {sandbox.INPUTS_LABEL: self.label}}] if self.label else []

    def ask(self, op, args):
        self.calls.append(("built" if args.get("built") else op.split(".")[1], args))
        if op == "image.list":
            return self.built if args.get("built") else self.images(args["name"])
        assert op == "image.remove", op
        if self.codes.get("remove"):
            raise Failed("no daemon")
        return args["ids"]

    def attached(self, op, args):
        self.calls.append((op.split(".")[1], args))
        return self.codes[op.split(".")[1]]


@pytest.fixture
def host(monkeypatch, tmp_path):
    """A Container over a stand-in for the port (host.runtime), its build lock under tmp_path."""
    env = {"HOME": str(tmp_path), "XDG_STATE_HOME": str(tmp_path / "state")}
    asked = []
    monkeypatch.setattr(sandbox, "Runtime", lambda e: asked.append(e) or Runtime())
    made = sandbox.Container(env)
    assert asked == [env]  # chosen once, from its environment
    return made


def run(host, **kw):
    return host.run("0a1b2c", **{"agent": "claude", "kind": "project", "name": "app", "current": lambda owners: [True] * len(owners),
                                 "build_args": ARGS, "spec": [], "env": {}, "tty": True, **kw})


def names(host):
    return [c[0] for c in host.runtime.calls]


def test_a_run_says_which_docker_it_is_on(host, capsys):
    run(host)
    assert "🐳 Docker: a stand-in" in capsys.readouterr().out


def test_a_run_builds_the_sessions_image_and_starts_its_container_attached(host):
    assert run(host, spec=["env:FROM_STAGE=1", "feature:tun"], env={"RUN_ID": "0a1b2c"}) == 0
    image = TAG
    [(_, asked), (_, build), _, (_, workload), _] = host.runtime.calls
    assert asked == {"name": image}
    # INST-133: on the newest base images; labelled whose it is (INST-138).
    assert build == {"name": image, "context": str(REPO), "newest_bases": True,
                     "labels": {sandbox.INPUTS_LABEL: sandbox.image_inputs(REPO, ARGS), sandbox.AGENT_LABEL: "claude",
                                sandbox.KIND_LABEL: "project", sandbox.NAME_LABEL: "app"},
                     "args": {"AGENT": "claude", "ENABLED_PLUGINS": "demo"}}
    assert workload == {"name": "sandbox-0a1b2c", "image": image, "env": {"RUN_ID": "0a1b2c", "FROM_STAGE": "1"},
                        "mounts": [], "networks": [], "features": ["tun"], "ports": [], "input": True, "terminal": True,
                        "cleanup": True, "host_services": True, "reaper": True}  # AGT-89: an init process as PID 1


def test_what_the_stage_hands_over_wins_over_the_cores_own_environment(host):
    run(host, spec=["env:AGENT_UI=terminal"], env={"AGENT_UI": "chat", "RUN_ID": "0a1b2c"})
    create = next(c[1] for c in host.runtime.calls if c[0] == "run")
    assert create["env"] == {"AGENT_UI": "terminal", "RUN_ID": "0a1b2c"}


def test_a_chat_gets_no_terminal(host):
    run(host, tty=False)
    assert next(c[1] for c in host.runtime.calls if c[0] == "run")["terminal"] is False


def test_an_image_built_from_the_same_inputs_is_not_built_again(host, capsys):
    host.runtime.label = sandbox.image_inputs(REPO, ARGS)
    assert run(host) == 0
    assert names(host) == ["list", "built", "run", "built"]  # old images looked for all the same
    assert f"🧱 Image up to date: {TAG}" in capsys.readouterr().out


def test_a_run_says_as_its_build_and_its_container_begin_and_how_long_each_took(host, capsys):
    """LOG-04: a line as the image's build and the container's start begin; LOG-26: the build's end
    and the run's start (from `began`) each say how long they took, in seconds."""
    import re
    import time
    run(host, began=time.monotonic() - 7)
    out = capsys.readouterr().out
    assert f"🔨 Building the image {TAG}\n" in out and re.search(rf"🧱 Image built in \d+ s: {re.escape(TAG)}\n", out)
    assert re.search(r"📦 Starting the container sandbox-0a1b2c \(the run's start took ([7-9]|1\d) s\)\n", out), out


def test_an_image_built_from_other_inputs_is_built_again(host):
    host.runtime.label = "another digest"
    run(host)
    assert names(host) == ["list", "build", "built", "run", "built"]


def test_a_kept_build_arg_left_empty_takes_the_value_the_image_was_built_with(host, capsys):
    """SET-72: no version named (the registry unreachable): the image under its tag was built with
    9.9.9, which it records; the run takes that, and so needs no build."""
    pinned = ARGS + ["--build-arg", "AGENT_VERSION=9.9.9"]
    run(host, build_args=pinned, keep=("AGENT_VERSION",))
    build = next(c[1] for c in host.runtime.calls if c[0] == "build")
    assert build["labels"][sandbox.arg_label("AGENT_VERSION")] == "9.9.9"
    host.runtime.calls.clear()
    host.runtime.label = sandbox.image_inputs(REPO, pinned)
    original = host.runtime.images
    host.runtime.images = lambda name: [
        {**i, "labels": {**i["labels"], sandbox.arg_label("AGENT_VERSION"): "9.9.9"}} for i in original(name)]
    assert run(host, build_args=ARGS + ["--build-arg", "AGENT_VERSION="], keep=("AGENT_VERSION",)) == 0
    assert "build" not in names(host) and f"🧱 Image up to date: {TAG}" in capsys.readouterr().out


def test_a_kept_build_arg_left_empty_stays_empty_without_an_image_to_take_it_from(host):
    run(host, build_args=ARGS + ["--build-arg", "AGENT_VERSION="], keep=("AGENT_VERSION",))
    build = next(c[1] for c in host.runtime.calls if c[0] == "build")
    assert build["args"]["AGENT_VERSION"] == ""


def built(tags, agent="claude", kind="project", name="app", **labels):
    """An image the sandbox's run built, as image.list answers it."""
    owner = {sandbox.AGENT_LABEL: agent, sandbox.KIND_LABEL: kind, sandbox.NAME_LABEL: name} if agent else {}
    return {"id": f"sha256:{len(tags)}{agent}{kind}{name}", "names": tags,
            "labels": {sandbox.INPUTS_LABEL: "d", **owner, **labels}}


def test_old_images_are_removed_and_no_other(host):
    """INST-136, INST-138: untagged, or of a project or group no
    longer there; not the current tag's image of a project that is, nor another user's."""
    gone = []
    host.runtime.built = [
        current := built([TAG]),
        untagged := built([]),
        group := built([sandbox.image_tag("claude", "group", "team")], kind="group", name="team"),
        deleted := built([sandbox.image_tag("copilot", "project", "old")], agent="copilot", name="old"),
        built([], **{sandbox.OWNER: str(os.getuid() + 1)}),  # another user's
        mine := built([], **{sandbox.OWNER: str(os.getuid())}),
    ]
    run(host, current=lambda owners: gone.extend(owners) or [(k, n) in {("project", "app"), ("group", "team")} for k, n, _ in owners])
    removed = [c[1]["ids"] for c in host.runtime.calls if c[0] == "remove"]
    assert removed == [[i["id"] for i in (untagged, mine, deleted)]] * 2  # at the start, and once it ended
    assert current["id"] not in removed[0] and group["id"] not in removed[0]
    assert ("project", "old", "") in gone


def test_a_projects_image_names_its_file_and_is_asked_about_by_it(host):
    """INST-138: a project's file may be outside the projects' directory: its image names it."""
    run(host, file="/elsewhere/project.json")
    [build] = [c[1] for c in host.runtime.calls if c[0] == "build"]
    assert build["labels"][sandbox.FILE_LABEL] == "/elsewhere/project.json"
    asked = []
    host.runtime.built = [built([TAG], **{sandbox.FILE_LABEL: "/elsewhere/project.json"})]
    run(host, current=lambda owners: asked.extend(owners) or [True])
    assert asked == [("project", "app", "/elsewhere/project.json")] * 2 and "remove" not in names(host)


def test_old_images_left_in_place_do_not_stop_the_run(host, capsys):
    host.runtime.built, host.runtime.codes["remove"] = [built([])], 1
    assert run(host) == 0
    assert "⚠️  sandbox: old sandbox images not removed: no daemon" in capsys.readouterr().err


def test_a_failed_build_is_the_runs_exit_status_and_starts_nothing(host):
    """INST-130, INST-46: and old images go all the same."""
    host.runtime.codes["build"] = 5
    assert run(host) == 5
    assert names(host) == ["list", "build", "built"]


@pytest.mark.parametrize("code, status", [(3, 3), (-signal.SIGKILL, 128 + signal.SIGKILL)])
def test_the_exit_status_is_the_containers_and_a_signals_is_128_more(host, code, status):
    host.runtime.codes["run"] = code
    assert run(host) == status


def test_the_image_builds_and_old_images_go_under_the_hosts_build_lock_and_the_container_starts_outside_it(host, monkeypatch, tmp_path):
    held = []

    class Lock:
        def __init__(self, path, say=None, wait=True):
            self.path, self.wait = path, wait

        def __enter__(self):
            held.append(("taken", str(self.path), self.wait, names(host)))
            return not held_elsewhere

        def __exit__(self, *exc):
            held.append(("released", names(host)))
    monkeypatch.setattr(sandbox, "build_lock", Lock)
    held_elsewhere = False
    run(host)
    path = str(tmp_path / "state/claude-sandbox/build.lock")
    assert held == [("taken", path, True, []), ("released", ["list", "build", "built"]),
                    # INST-137: once the container ended, not waited for
                    ("taken", path, False, ["list", "build", "built", "run"]),
                    ("released", ["list", "build", "built", "run", "built"])]
    held.clear()
    host.runtime.calls.clear()
    held_elsewhere = True  # another session holds it then: its removal follows, none of this one's
    run(host)
    assert names(host)[-1] == "run"


@pytest.mark.parametrize("failure", [Refused("nothing more"), Failed("no daemon")])
@pytest.mark.parametrize("at", ["list", "build", "run"])
def test_a_refusal_of_the_runtimes_is_a_refusal_of_the_runs(host, monkeypatch, failure, at):
    ask, attached = host.runtime.ask, host.runtime.attached

    def asked(op, args):
        if at == "list" and op == "image.list" and not args.get("built"):  # the removal of old images says it, and goes on
            raise failure
        return ask(op, args)

    def refused(op, args):
        if op.endswith(at):
            raise failure
        return attached(op, args)
    monkeypatch.setattr(host.runtime, "ask", asked)
    monkeypatch.setattr(host.runtime, "attached", refused)
    with pytest.raises(Die, match=f"Docker: {failure}"):
        run(host)


def test_a_runs_container_is_named_by_its_run_id_and_removed_by_it(monkeypatch):
    removed = []

    class Removing:
        def ask(self, op, args):
            removed.append((op, args["name"]))
            if args["name"] == "sandbox-bad000":
                raise Refused("no")
            return args["name"] != "sandbox-gone00"
    monkeypatch.setattr(sandbox, "Runtime", Removing)
    assert sandbox.container_name("0a1b2c") == "sandbox-0a1b2c"
    assert sandbox.remove("0a1b2c") is True and sandbox.remove("gone00") is False  # whether there was one
    with pytest.raises(Die, match="no"):
        sandbox.remove("bad000")
    assert removed == [("workload.remove", f"sandbox-{r}") for r in ("0a1b2c", "gone00", "bad000")]


# --- the program (SBX-10, SEC-91) ----------------------------------------------------------------------

def test_which_projects_there_still_are_is_asked_with_the_command_named(tmp_path):
    """INST-136: the command gets the owners as JSON on its input; an answer that is none, or of another
    length, raises (then no image is removed), saying why."""
    there = [sys.executable, "-c", "import json, sys; print(json.dumps([k == 'group' for k, n, f in json.load(sys.stdin)]))"]
    assert sandbox.asking(there)([("project", "a", ""), ("group", "b", "")]) == [False, True]
    for argv, why in (([sys.executable, "-c", "print('[true]')"], "no answer"), ([sys.executable, "-c", "import sys; sys.exit('gone')"], "gone")):
        with pytest.raises(ValueError, match=why):
            sandbox.asking(argv)([("project", "a", ""), ("group", "b", "")])


def test_old_images_stay_where_nobody_can_say_which_projects_there_are(host, capsys):
    def failing(owners):
        raise ValueError("no answer")
    host.runtime.built = [built([]), built([TAG])]
    assert run(host, current=failing) == 0
    assert "remove" not in names(host) and "old sandbox images not removed: no answer" in capsys.readouterr().err


def test_the_program_reads_what_it_runs_from_the_descriptor_and_ends_with_the_containers_status(monkeypatch, capsys):
    handed = []

    class Container:
        def run(self, run_id, **asked):
            handed.append((run_id, asked))
            return 7
    monkeypatch.setattr(sandbox, "Container", Container)
    r, w = os.pipe()
    os.write(w, json.dumps({"run_id": "0a1b2c", "agent": "claude", "current": ["x"]}).encode())
    os.close(w)
    assert sandbox.main([str(r)]) == 7
    [(run_id, asked)] = handed
    assert run_id == "0a1b2c" and asked.pop("current") and asked == {"agent": "claude"}
    with pytest.raises(OSError):  # read to its end and closed: nothing the program starts inherits it
        os.fstat(r)


@pytest.mark.parametrize("argv, status", [([], 2), (["x"], 2), (["99"], 1)])
def test_the_program_handed_nothing_says_so(argv, status, capsys):
    assert sandbox.main(argv) == status
    assert capsys.readouterr().err.strip()
