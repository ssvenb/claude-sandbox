"""A machine brought to a newer version while a run is open (REQUIREMENTS.md › Installation and running: INST-15, INST-18, INST-41, INST-158, INST-165, INST-166; › The services' containers: STK-05 to STK-07, STK-09, STK-28, STK-47; SVC-38), on a real Docker under a real systemd (released.py: releases of the test's own in a registry of its own in ghcr.io's place): a bugfix by the
stack's command alone, a minor by the newest archive's install-host.sh, which drops a container of the stack; and that no older image, nor a newer one that nobody asked for, comes by `./install.sh`, a restart or a new run. The tests go in the file's order: from 0.1.0 to 0.3.0, with one run open from the first to the last."""
import json
import re
import shlex

import pytest
from support.harness import REPO

from acceptance import stack_host
from acceptance.stack_host import COMPOSE, NAME, STACKS_COMMAND, UID, Up, all_run, answering, only_the_brokers
from acceptance.stack_stub import BUILT, IN_THE_STACK, RUNS_IMAGE, SERVICES_IMAGE, image_of
from real.acceptance.stack.released import Released, images_run, since
from real.acceptance.stack.stack_runs import Runs, container, ended, lay_out
from real.acceptance.stack.web_stack import MARK, asked, opens

DROPPED = "orchestrator"  # a driver with one container, which the minor of this file has no more
OPTIONS = (("--port", "9443", "--env", "MY_SECRET"), {"MY_SECRET": "of-nina-alone"})


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = Released()
    try:
        lay_out(h)
        h.build()
        h.registry()
        h.release("0.1.0")
        prepared = h.install_host()
        assert prepared.status == 0, prepared.said
        h.installed = h.install_web(*OPTIONS[0], env=OPTIONS[1])
        h.runs, h.one = Runs(h), None
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    return Up(host)


@pytest.fixture
def run(stack):
    """The file's run, open since the first test, with what is to be the same of it to the end; looked at after each test that has it."""
    h = stack.h
    if h.one is None:
        assert h.installed.status == 0, h.installed.said[-3000:]
        h.one = h.runs.start().up()
        h.its = its(h, h.one)
    yield h.one
    assert its(h, h.one) == h.its and h.one.get()["exit"] is None, f"SVC-38: the run did not go on: {h.one.get()}, {its(h, h.one)}, before: {h.its}"
    assert "the agent runs" in h.one.said(), "SVC-38: what the run has said is gone"


def its(host, s) -> dict:
    """{container of the run: (its ID, when it was started, its image)}."""
    return {name: (c["Id"], c["State"]["StartedAt"], c["Image"]) for name in (s.own, s.executor, s.agent) if (c := container(host, name)) and c["State"]["Running"]}


def anew(before: dict, now: dict) -> set:
    return {name for name in {*before, *now} if before.get(name) != now.get(name)}


def options(host) -> dict:
    return host.ask("stack.status")["result"]["options"]


def test_STK_47_SVC_38_a_bugfix_comes_by_the_stacks_command_alone_and_changes_only_what_has_another_image(stack, run):
    """STK-47, STK-05, SVC-38, INST-158: 0.1.1, another image of the services' alone: before the command nothing of it is on the machine's stack; the command makes the services' containers anew, of the image that the tag 0.1 names by now, and no other container, which goes on as it was started; every service answers; the open run goes on; there is no unit but the
    Docker broker's two; the command again changes nothing."""
    before = since(stack)
    stack.bugfix("0.1.1", SERVICES_IMAGE)
    assert since(stack) == before, "the check itself"
    done = stack.stack_up()
    assert done.status == 0, f"STK-47: {done.said[-2000:]}"
    now = since(stack)
    assert anew(before, now) == set(IN_THE_STACK), f"STK-47: made anew or started: {sorted(anew(before, now))}"
    wanted = stack.id_of(SERVICES_IMAGE, "0.1.1")
    assert {name: image for name, image in images_run(stack).items() if name in IN_THE_STACK} == dict.fromkeys(IN_THE_STACK, wanted), "STK-05: not the bugfix's image"
    all_run(stack)
    answering(stack)
    only_the_brokers(stack, "after a bugfix")
    assert stack.stack_up().status == 0 and since(stack) == now, "STK-47: the command again changed something"


def test_STK_06_STK_07_neither_a_changed_option_a_restart_nor_a_new_run_brings_another_image(stack, run):
    """STK-06, STK-07 (PoC: lab/067): 0.1.2 is in the registry, every image another: `./install.sh` with another option makes anew the containers that it concerns, of the images that they had; `stack.restart` likewise; a new run's containers are of the very image that the stack's executor runs, also where the newer one is on the machine already, fetched by hand under the tag."""
    before = images_run(stack)
    stack.bugfix("0.1.2", *BUILT)
    kept = stack.kept_tags()
    try:
        done = stack.install_web("--port", "9444", "--env", "MY_SECRET", env=OPTIONS[1])
        assert done.status == 0 and opens(stack, [("127.0.0.1", 9444)]), f"STK-06: {done.said[-2000:]}"
        assert images_run(stack) == before, f"STK-06: another option brought other images: {sorted(anew(before, images_run(stack)))}"
        stack.docker("pull", "--quiet", f"{stack.owner}/{RUNS_IMAGE}:0.1")
        assert stack.docker("image", "inspect", "--format", "{{.Id}}", f"{stack.owner}/{RUNS_IMAGE}:0.1").strip() != before["jobs"], "the check itself: the tag names the image of before"
        assert "result" in stack.ask("stack.restart", container="poll") and images_run(stack)["poll"] == before["poll"], "STK-06: a restart brought another image"
        new = stack.runs.start().up()
        images = {name: container(stack, name)["Image"] for name in (new.own, new.executor)}
        assert set(images.values()) == {images_run(stack)["jobs"]} == {before["jobs"]}, f"STK-07: the new run's containers are of {images}, the stack's executor of {before['jobs']}"
        new.stop(), new.over()
    finally:
        stack.keep_tags(kept)
        assert stack.install_web(*OPTIONS[0], env=OPTIONS[1]).status == 0


def test_STK_07_STK_47_after_the_bugfix_a_new_run_is_of_its_image(stack, run):
    """STK-07, STK-47: the command brings 0.1.2: every container of the stack anew; a new run's containers are of the bugfix's image, and the open run's of the one that it was started with."""
    old = images_run(stack)["jobs"]
    assert stack.stack_up().status == 0
    assert images_run(stack) == {name: stack.id_of(image_of(name), "0.1.2") for name in stack.services}, "STK-47"
    all_run(stack)
    new = stack.runs.start().up()
    assert {container(stack, name)["Image"] for name in (new.own, new.executor)} == {images_run(stack)["jobs"]} != {old}, "STK-07"
    assert {container(stack, name)["Image"] for name in (run.own, run.executor)} == {old}, "SVC-38: the open run's containers are of another image"
    new.stop(), new.over()


def test_INST_15_INST_41_INST_151_with_a_run_open_docker_is_not_restarted_and_the_bugfix_comes_all_the_same(stack, run):
    """INST-15, INST-41, INST-151, INST-165: Docker's build cache keeps too little and Sysbox is there; the same archive's install-host.sh, with a run open: it says that containers run and leaves daemon.json, Docker's process and every container as they are, but for what the stack's command brings: 0.1.3, of the services' alone."""
    file = "/etc/docker/daemon.json"
    kept = stack.sh(f"cat {file}")
    stack.bugfix("0.1.3", SERVICES_IMAGE)
    before, pid = since(stack), stack.sh("systemctl show -p MainPID --value docker.service")
    small = json.dumps({**json.loads(kept), "builder": {"gc": {"enabled": True, "defaultKeepStorage": "2GB"}}})
    stack.sh(f"cat >{file}", input=small)
    try:
        done = stack.install_host()
        assert done.status == 0 and "containers are running" in done.said, f"INST-41: exit status {done.status}: {done.said[-2000:]}"
        assert stack.sh(f"cat {file}") == small and stack.sh("systemctl show -p MainPID --value docker.service") == pid, "INST-15: Docker was restarted, or its file changed"
    finally:
        stack.sh(f"cat >{file}", input=kept)
    assert anew(before, since(stack)) == set(IN_THE_STACK) and images_run(stack)["poll"] == stack.id_of(SERVICES_IMAGE, "0.1.3"), f"INST-165: made anew: {sorted(anew(before, since(stack)))}"
    all_run(stack)


def test_INST_165_SVC_38_a_minor_that_drops_a_container_comes_by_install_host_with_a_run_open(stack, run):
    """INST-165, STK-05, STK-28, SVC-38, INST-158 (PoC: lab/066): 0.2.0, whose stack has the orchestrator driver's container no more, and another template: `sudo ./install-host.sh --user NAME` out of its archive, and nothing else: status 0; every container of the new file runs, each of the images of 0.2; the dropped one is gone; the options are those of before, the web UI's port among
    them; the open run goes on, and a new one is of the new image; no unit but the Docker broker's two."""
    had, before = options(stack), stack.ids()
    assert DROPPED in before, f"the check itself: {sorted(before)}"
    stack.release("0.2.0", f"git rm -rq drivers/{DROPPED} && sed -i 's/^x-claude-sandbox-version:.*/x-claude-sandbox-version: 9998/' src/broker/compose.yml")
    done = stack.install_host()
    assert done.status == 0 and "⚠️" not in done.said, f"INST-165: exit status {done.status}: {done.said[-3000:]}"
    now = stack.ids()
    assert set(now) == set(before) - {DROPPED} == set(stack.services), f"INST-165: there run {sorted(now)}"
    assert not [n for n in stack.docker("ps", "--all", "--format", "{{.Names}}").split() if n == f"claude-sandbox-{DROPPED}-1"], "INST-165: the dropped container is there still"
    assert images_run(stack) == {name: stack.id_of(image_of(name), "0.2.0") for name in now}, "STK-05: not the images of 0.2"
    all_run(stack)
    answering(stack)
    assert options(stack) == had and MARK in asked(stack, "/", port=9443).body, f"STK-28: other options than before: {options(stack)}"
    only_the_brokers(stack, "after a minor")
    new = stack.runs.start().up()
    assert container(stack, new.own)["Image"] == images_run(stack)["jobs"], "STK-07"
    new.stop(), new.over()


def test_STK_06_STK_09_an_older_archives_install_sh_brings_no_older_image_back(stack, run):
    """STK-06, STK-09 (PoC: lab/067): NAME runs `./install.sh` out of the folder of 0.1.0, which they still have: status 0, the options are taken, and each container is of the image that it had; no container of 0.1's file is back. Nor does its run.sh start a run on another image."""
    before, now = images_run(stack), stack.checkout
    stack.h.checkout = stack.folders["0.1.0"]
    try:
        done = stack.install_web("--port", "9445", "--env", "MY_SECRET", env=OPTIONS[1])
        assert done.status == 0 and opens(stack, [("127.0.0.1", 9445)]), f"STK-09: exit status {done.status}: {done.said[-2500:]}"
        assert images_run(stack) == before, f"STK-06: {sorted(anew(before, images_run(stack)))} run other images than before"
        assert stack.run(f"cd / && {shlex.quote(stack.checkout)}/run.sh --list", user=NAME).status == 0
    finally:
        stack.h.checkout = now
        assert stack.install_web(*OPTIONS[0], env=OPTIONS[1]).status == 0
    assert images_run(stack) == before


def test_INST_166_a_minor_whose_images_cannot_be_fetched_is_said_and_everything_goes_on(stack, run):
    """INST-166, INST-165, STK-47: 0.3.0's archive is there and the registry does not answer: install-host.sh warns with Docker's message and what to do, and ends with status 0; every container goes on as it was, and so does the run; `sudo docker compose … up -d`, given once the registry answers, brings 0.3."""
    stack.release("0.3.0", "sed -i 's/^x-claude-sandbox-version:.*/x-claude-sandbox-version: 9999/' src/broker/compose.yml")
    before = since(stack)
    stack.away()
    try:
        done = stack.install_host()
        assert done.status == 0 and f"sudo {STACKS_COMMAND}" in done.said and "sudo docker rm -f " in done.said and "⚠️" in done.said, f"INST-166: exit status {done.status}: {done.said[-2500:]}"
        assert since(stack) == before, f"INST-166: another is {sorted(anew(before, since(stack)))}"
        answering(stack)
    finally:
        stack.back()
    assert ":0.3" in stack.sh(f"cat {COMPOSE}"), "STK-02: the file is that of before"
    assert (done := stack.stack_up()).status == 0, f"STK-47: {done.said[-2000:]}"
    assert images_run(stack) == {name: stack.id_of(image_of(name), "0.3.0") for name in stack.services}, "STK-47"
    all_run(stack)


def test_INST_166_the_readme_says_what_to_do_where_the_stack_does_not_come_up():
    """INST-166, STK-47, SEC-148: the README has the stack's command, the removal of a container that Docker cannot start, how to see those that an `up` killed midway left under another name, what whoever can write to the registry gets, and how a machine is held to exact images by a second file."""
    text = (REPO / "README.md").read_text()
    assert f"sudo {STACKS_COMMAND}" in text and "sudo docker rm -f " in text, "INST-166"
    assert "sudo docker ps --all --filter name=_claude-sandbox-" in text, "INST-166: it does not say how to see what a killed `up` left under another name"
    one = [p for p in text.split("\n\n") if "registry" in p and "service key" in p]
    assert one and "root" in one[0], "SEC-148: it does not say what whoever can write to the registry gets"
    assert re.search(r"docker compose -f /etc/claude-sandbox/compose\.yml -f \S+ up -d", text) and re.search(r":\d+\.\d+\.\d+@sha256:", text), "SEC-148: it does not say how a machine is held to exact images"


def test_SEC_148_a_second_file_with_exact_images_holds_the_machine_to_them(stack, run):
    """SEC-148, STK-47: as the README says it: a file of root's with each image's version X.Y.Z and digest, given beside the compose file: the command goes to these, though the tag X.Y names newer ones; given without it, the command brings the newest bugfix again."""
    exact = {image: stack.manifest(image, "0.3.0")[0] for image in BUILT}
    stack.bugfix("0.3.1", *BUILT)
    file = json.dumps({"services": {name: {"image": f"{stack.owner}/{image_of(name)}:0.3.0@{exact[image_of(name)]}"} for name in stack.services}})
    stack.sh("cat >/root/exact.yml", input=file)
    before = images_run(stack)
    done = stack.run(f"docker compose -f {COMPOSE} -f /root/exact.yml up -d", timeout=600)
    assert done.status == 0 and images_run(stack) == before, f"SEC-148: {done.said[-1500:]}"
    assert stack.stack_up().status == 0 and images_run(stack) == {name: stack.id_of(image_of(name), "0.3.1") for name in stack.services}, "STK-47"
    all_run(stack)


def test_SVC_38_SBX_33_the_run_that_was_open_all_the_time_ends_as_any(stack):
    """SVC-38, SBX-33: the run of the first test, whose containers are those of 0.1.0 still: its agent's container answers a command as the user, and, asked to stop, the run is over and nothing of it is left."""
    s = stack.h.one
    assert s, "the check itself: no run was open"
    assert stack.docker("exec", "-u", str(UID), s.agent, "echo", "there").strip() == "there"
    s.stop(), s.over()
    assert stack.until(lambda: not ended(stack, s), 90), f"SBX-33: {ended(stack, s)}"
