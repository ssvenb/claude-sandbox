"""src/services/sandbox/host/built.py, over the service's own ops and a runtime of the test's (support/runtime.py): the record of the images that the service built for plugins and agents, which of them are unused,
and how those go (SBX-63..SBX-66). On a real Docker: tests/acceptance/test_unused_images.py."""
import threading
import types

import pytest

from acceptance.services import token
from interfaces.service.host.sandbox import RunSandbox
from services.interface.wire import Error
from services.sandbox.host import daemon as sandbox_daemon

NAME = "claude-sandbox-vm"


@pytest.fixture
def s(home, env, serve, monkeypatch):
    """The service: `.open(n, project=)` the n-th run opened: its plugin p; `.driver` closes one; `.there()` {name: ID} of the images; `.sweep()`; `.records()`; `.warned` the log's warnings."""
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 0.2)
    svc = sandbox_daemon.Sandbox()
    serve(svc)
    its = types.SimpleNamespace(svc=svc, fake=svc.fake, driver=RunSandbox(None, env), warned=[], sweep=svc.built.sweep)
    monkeypatch.setattr(svc.log, "warning", its.warned.append)
    svc.known = {"projects": ["one", "two"], "groups": ["team"]}

    def open_(n, project="one", who="plugin:p", group=""):
        run = f"{n:06x}-00000000"
        if run not in svc.runs:
            its.driver.open_run(run, {**env, "RUN_ID": run[:6], "PROJECT_CONFIG_FILE": f"/p/{project}.json" if project else "", "SANDBOX_GROUP": group}, plugins=[{"name": "p"}, {"name": "q"}], agent="a")
        return RunSandbox(token(home, f"{who}@{run}"), env)

    def close(n):
        its.driver.close_run(f"{n:06x}-00000000")
    its.open, its.close = open_, close
    its.there = lambda: {name: i for i, image in svc.fake.images.items() for name in image["names"] or [i]}
    its.records = lambda: svc.built._all()
    return its


def build(plugin, version, name=NAME):
    assert plugin.runtime("image.build", {"name": name, "recipe": f"FROM scratch\nLABEL v={version}\n"})["exit"] == 0


def test_the_record_says_whose_an_image_is_what_it_was_called_who_had_it_built_and_whose_current_one_it_is(s):
    build(s.open(1), 1, f"{NAME}:x")
    [(key, record)] = s.records().items()
    assert f"sha256:{key}" == s.there()[f"{NAME}:x"]
    assert record == {"names": [f"{NAME}:x"], "by": ["plugin:p"], "runs": ["000001-00000000"], "current": [["plugin:p", NAME, "project", "one"]]}


def test_SBX_64_the_current_one_stays_and_the_one_before_goes_once_its_run_is_over(s):
    build(s.open(1), 1, f"{NAME}:x")
    first = s.there()[f"{NAME}:x"]
    build(s.open(2), 2, f"{NAME}:y")
    s.sweep()
    assert first in s.fake.images  # its run is open
    s.close(1)
    s.sweep()
    assert list(s.there()) == [f"{NAME}:y"] and len(s.records()) == 1 and not s.warned
    s.close(2)
    s.sweep()
    assert list(s.there()) == [f"{NAME}:y"]


@pytest.mark.parametrize("other", [{"project": "two"}, {"who": "plugin:q"}, {"who": "agent:a"}, {"project": "", "group": "team"}], ids=str)
def test_SBX_64_it_is_the_current_one_of_each_project_or_group_and_of_each_who_had_it_built(s, other):
    build(s.open(1), 1, f"{NAME}:x")
    build(s.open(2, **other), 2, f"{NAME}:y")
    s.close(1), s.close(2)
    s.sweep()
    assert set(s.there()) == {f"{NAME}:x", f"{NAME}:y"}
    s.svc.known = {"projects": [], "groups": []}
    s.sweep()
    assert not s.there() and not s.records()


def test_INST_138_projects_that_cannot_be_read_count_as_there(s):
    build(s.open(1), 1)
    s.close(1)
    s.svc.known = {"projects": None, "groups": None}
    s.sweep()
    assert list(s.there()) == [f"{NAME}:latest"]


def test_SBX_64_one_that_lost_its_name_is_nobodys_current_one(s):
    """Another project's build took the name of the first one's."""
    build(s.open(1), 1)
    first = s.there()[f"{NAME}:latest"]
    build(s.open(2, "two"), 2)
    s.close(1), s.close(2)
    s.sweep()
    assert first not in s.fake.images and list(s.there()) == [f"{NAME}:latest"]


def test_SBX_64_a_run_that_was_answered_it_or_has_a_container_of_it_keeps_it_and_a_container_makes_it_current(s):
    build(s.open(1), 1, f"{NAME}:x")
    build(s.open(1), 2, f"{NAME}:y")
    old = s.there()[f"{NAME}:x"]
    assert len(s.open(2, "two").runtime("image.list", {"name": NAME})) == 2
    s.close(1)
    s.sweep()
    assert old in s.fake.images
    s.close(2)
    s.open(3).register_container({"name": "vm", "image": f"{NAME}:x"})
    s.fake.workloads["vm"]["image"] = old  # as Docker has it: its ID
    s.close(3)
    s.sweep()
    assert list(s.there()) == [f"{NAME}:x"]  # and the other, which was the current one until then, is gone


def test_SBX_64_one_that_a_container_uses_stays(s):
    build(s.open(1), 1)
    s.close(1)
    s.svc.known = {"projects": [], "groups": []}
    s.fake.add("somebodys", image=s.there()[f"{NAME}:latest"])
    s.sweep()
    assert list(s.there()) == [f"{NAME}:latest"] and not s.warned
    s.fake.workload_remove("somebodys")
    s.sweep()
    assert not s.there()


def test_SBX_65_one_without_a_record_or_with_another_name_stays(s):
    s.fake.image_build(f"{NAME}-by-hand", "FROM x")
    build(s.open(1), 1)
    s.fake.images[s.there()[f"{NAME}:latest"]]["names"].append("mine:own")
    s.close(1)
    s.svc.known = {"projects": [], "groups": []}
    s.sweep()
    assert set(s.there()) == {f"{NAME}-by-hand:latest", f"{NAME}:latest", "mine:own"}


def test_SBX_66_one_that_cannot_be_removed_is_warned_of_once_a_time_with_why_and_the_others_go(s):
    plugin = s.open(1)
    build(plugin, 1, f"{NAME}:stuck"), build(plugin, 2, "claude-sandbox-other")
    stuck = s.there()[f"{NAME}:stuck"]
    s.close(1)
    s.svc.known, remove = {"projects": [], "groups": []}, s.fake.image_remove
    s.fake.image_remove = lambda ids: {"removed": [], "kept": [{"id": stuck, "reason": "the disk says no"}]} if ids == [stuck] else remove(ids)
    s.sweep()
    assert list(s.fake.images) == [stuck] and len(s.warned) == 1 and "the disk says no" in s.warned[0] and stuck[7:19] in s.warned[0]
    s.fake.image_remove = remove
    s.sweep()
    assert not s.fake.images and not s.records() and len(s.warned) == 1


def test_SBX_66_one_whose_name_cannot_be_taken_from_it_is_warned_of_in_one_line(s):
    """Regression: what Docker says of a build that fails is several lines."""
    build(s.open(1), 1)
    s.close(1)
    s.svc.known, real = {"projects": [], "groups": []}, s.fake.image_build
    s.fake.image_build = lambda **args: {"exit": 1, "output": "#1 [internal]\n#1 DONE\nERROR: the disk says no\n"}
    s.sweep()
    assert len(s.warned) == 1 and "\n" not in s.warned[0] and "the disk says no" in s.warned[0] and NAME in s.warned[0] and list(s.there()) == [f"{NAME}:latest"]
    s.fake.image_build = real
    s.sweep()
    assert not s.there() and not s.records()


def test_SBX_63_a_build_under_way_is_not_waited_for_and_what_it_replaces_goes_the_next_time(s):
    """Regression: each session that started or ended waited until another run's plugin had its image built, for as long as that took: the turn over the image's name is the build's."""
    build(s.open(1), 1)
    build(s.open(1), 3, "claude-sandbox-other")
    old = s.there()[f"{NAME}:latest"]
    s.close(1)
    s.svc.known, real, building, go = {"projects": ["two"], "groups": []}, s.fake.image_build, threading.Event(), threading.Event()

    def slow(name, recipe, **more):
        if "LABEL v=2" in recipe:
            building.set()
            go.wait(20)
        return real(name, recipe, **more)
    s.fake.image_build = slow
    plugin = s.open(2, "two")
    builds = threading.Thread(target=build, args=(plugin, 2), daemon=True)
    builds.start()
    assert building.wait(5)
    sweeps = threading.Thread(target=s.sweep, daemon=True)  # as another session starts, or its container has ended
    sweeps.start()
    sweeps.join(3)
    waited = sweeps.is_alive()
    go.set()
    builds.join(10), sweeps.join(10)
    assert not waited and old in s.fake.images and not s.warned
    assert "claude-sandbox-other:latest" not in s.there()  # whose name nobody builds
    s.sweep()
    assert old not in s.fake.images and list(s.there()) == [f"{NAME}:latest"]


def test_SBX_66_a_runtime_that_does_not_answer_is_warned_of_and_raises_nothing(s):
    build(s.open(1), 1)
    s.fake.up.clear()
    s.sweep()
    s.fake.up.set()
    assert len(s.warned) == 1 and s.records()


def test_an_image_that_is_gone_leaves_no_record(s):
    build(s.open(1), 1)
    s.fake.images.clear()
    s.sweep()
    assert not s.records()


def test_what_was_not_built_has_no_record(s):
    s.fake.image_build = lambda **args: {"exit": 1, "output": "no"}
    assert s.open(1).runtime("image.build", {"name": NAME, "recipe": "FROM x\n"})["exit"] == 1 and not s.records()
    with pytest.raises(Error):
        s.open(1).runtime("image.build", {"name": "claude-agent", "recipe": "FROM x\n"})
    assert not s.records()
