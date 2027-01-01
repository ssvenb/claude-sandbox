"""The sandbox installed out of a release's archive, on a real Docker under a real systemd (released.py: a host with a registry of its own in ghcr.io's place), for the versions (REQUIREMENTS.md › Installation and running: what the host's part is, INST-18, INST-25, INST-158, INST-166; › The services' containers: STK-02, STK-05, STK-28, STK-30,
STK-38, STK-39, STK-46, STK-47; the web UI's WEB-335; SECURITY.md: SEC-122): what whoever downloads the archive does, both installers and run.sh out of the folder that it unpacks to, with nothing of a clone's; and what holds where the registry is gone. How the machine is brought to a newer version, with a run open: test_stack_update.py.
The tests go in the file's order: from the first installation to a host whose registry is gone, and last to one that goes over to a clone."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import COMPOSE, NAME, STACKS_COMMAND, Up, all_run, answering, only_the_brokers
from acceptance.stack_stub import BUILT, image_of
from real.acceptance.stack.released import Released, images_run, since
from real.acceptance.stack.web_stack import answered


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = Released()
    try:
        h.build()
        h.registry()
        h.release("0.1.0")
        h.prepared, h.early = h.install_host(), h.docker("ps", "--all", "--quiet", "--filter", "label=com.docker.compose.project=claude-sandbox").split()
        h.installed = h.install_web()
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    return Up(host)


def test_STK_02_STK_27_both_installers_run_out_of_the_archive_alone(host):
    """STK-02, STK-06, STK-27: each ends with exit status 0 where there is neither a clone nor an image on the machine, install-host.sh with no container started; run.sh, out of the same folder, asks the services."""
    assert host.prepared.status == 0 and not host.early and "./install.sh" in host.prepared.said, f"install-host.sh: {host.early}: {host.prepared.said[-3000:]}"
    assert host.installed.status == 0, f"install.sh: {host.installed.said[-3000:]}"
    answering(host)
    done = host.run(f"cd / && {shlex.quote(host.checkout)}/run.sh --list", user=NAME)
    assert done.status == 0 and "No sessions" in done.said, f"run.sh: {done.said[-1500:]}"


def test_STK_05_STK_30_STK_38_STK_28_each_container_runs_the_image_of_the_versions_minor(stack):
    """STK-05, STK-30, STK-38, STK-28, SEC-122: the compose file names each image by the tag 0.1 in the registry, without a digest, and `pull_policy: always`; each container runs the very image that this tag names there, and nothing was built; no option of the stack's says which image one runs."""
    file = json.loads(stack.sh(f"docker compose -f {COMPOSE} config --format json"))["services"]
    named = {name: (its["image"], its.get("pull_policy")) for name, its in file.items()}
    assert named == {name: (f"{stack.owner}/{image_of(name)}:0.1", "always") for name in stack.services}, f"STK-05: {named}"
    wanted = {image: stack.id_of(image, "0.1") for image in BUILT}
    wrong = {name: its for name, its in images_run(stack).items() if its != wanted[image_of(name)]}
    assert set(stack.ids()) == set(stack.services) and not wrong, f"STK-05: {wrong}, in the registry: {wanted}"
    assert "Building" not in stack.installed.said, "STK-05: something was built"
    assert "images" not in stack.ask("stack.status")["result"]["options"], "STK-28"


def test_INST_158_after_both_installers_there_is_no_unit_but_the_docker_brokers_two(stack):
    """INST-158: on a machine that was set up anew."""
    only_the_brokers(stack, "after the installation")


def test_INST_25_INST_18_STK_47_who_ever_is_run_again_changes_nothing(stack):
    """INST-25, STK-06, INST-18, STK-47: with no newer bugfix: install.sh, install-host.sh and the stack's command, each run again: status 0, and each container is the one of before, started when it was."""
    before = since(stack)
    for who, does in {"install.sh": stack.install_web, "install-host.sh": stack.install_host, "the stack's command": stack.stack_up}.items():
        done = does()
        assert done.status == 0 and since(stack) == before, f"{who}: exit status {done.status}: {done.said[-1500:]}"


def test_WEB_335_the_web_ui_gives_the_command_for_a_bugfix_and_those_for_a_newer_minor(stack):
    """WEB-335, LOG-20: of a stack that was brought up out of the archive `GET /api/server` says the commit its image was built from, the stack's command, and, in this order, the download of the newest archive (not the one of before the versions), its unpacking, `sudo ./install-host.sh --user NAME` and `./install.sh`; and no `git pull`."""
    said = json.loads(answered(stack, "/api/server").body)
    text = json.dumps(said, ensure_ascii=False)
    assert stack.commit[:7] in text, f"WEB-335: {text}"
    assert f"sudo {STACKS_COMMAND}" in text, f"WEB-335: not the stack's command: {text}"
    assert re.search(rf"releases/latest\b.*claude-sandbox\.tar\.gz.*\btar\b.*sudo \./install-host\.sh --user {NAME}\b.*\./install\.sh", text, re.S) and "git pull" not in text and "releases/download/archive" not in text, f"WEB-335: {text}"


@pytest.mark.parametrize("what", [{"claude-sandbox-services": "sha256:" + "0" * 64}, {}, "0.1", {"claude-sandbox-runs": "ghcr.io/ssvenb/claude-sandbox-runs:0.0"}], ids=["a digest", "none", "a version", "a name"])
def test_SEC_122_an_option_that_says_which_image_runs_is_refused(stack, what):
    """SEC-122, STK-28: `stack.up` with the options there are and one more, `images`, as install.sh of the version before handed it over: refused, naming it, and the stack and its options are as they were."""
    had, before = stack.ask("stack.status")["result"]["options"], since(stack)
    said = stack.ask("stack.up", **stack.options_with(images=what))
    assert said.get("refused") is True and "images" in said["error"], f"SEC-122: {said}"
    assert stack.ask("stack.status")["result"]["options"] == had and since(stack) == before, "SEC-122: refused, and something is another"


@pytest.mark.parametrize("why", ["the registry does not answer", "it does not have one of the images"])
def test_STK_47_where_an_image_cannot_be_fetched_the_command_fails_and_nothing_changes(stack, why):
    """STK-47, INST-166: there is a bugfix, and the registry does not answer, or lacks one of the four images: the stack's command ends with another status than 0 and every container goes on as it was, not one of the others' newer images in use; install-host.sh warns with Docker's message, says to give the command again, and ends with status 0; `./install.sh`, which fetches only what is missing (STK-06),
    ends well. The images there again, the command brings the bugfix (test_stack_update.py has the rest of it)."""
    before = since(stack)
    if "answer" in why:
        stack.away()
    else:
        kept = stack.kept_tags()
        stack.pushed(stack.another(BUILT[0], "0.1.1"), BUILT[0], "0.1.1", "0.1")
        stack.keep_tags(kept)
        stack.sh(f"docker exec cs-test-registry mv /var/lib/registry/docker/registry/v2/repositories/{stack.owner.partition('/')[2]}/{BUILT[1]} /var/lib/registry/aside")
    try:
        done = stack.stack_up()
        assert done.status != 0 and since(stack) == before, f"STK-47: exit status {done.status}, made anew: {[n for n, its in since(stack).items() if before.get(n) != its]}: {done.said[-1500:]}"
        done = stack.install_host()
        assert done.status == 0 and f"sudo {STACKS_COMMAND}" in done.said and since(stack) == before, f"INST-166: exit status {done.status}: {done.said[-2000:]}"
        done = stack.install_web()
        assert done.status == 0 and ("answer" not in why or since(stack) == before), f"STK-06: exit status {done.status}: {done.said[-2000:]}"
    finally:
        if "answer" in why:
            stack.back()
        else:
            stack.sh(f"docker exec cs-test-registry mv /var/lib/registry/aside /var/lib/registry/docker/registry/v2/repositories/{stack.owner.partition('/')[2]}/{BUILT[1]}")
    assert (done := stack.stack_up()).status == 0, f"STK-47: {done.said[-1500:]}"
    all_run(stack)


@pytest.mark.parametrize("what", ["a restart of Docker", "a boot"])
def test_STK_46_INST_158_a_restart_of_docker_and_a_boot_fetch_nothing(stack, what):
    """STK-46, INST-158: there is a newer bugfix of every image, and the registry answers: Docker is restarted, or the machine boots: each container is the one of before, of the image that it was made of, and is ready within 120 s; there is no unit but the Docker broker's two. Nor does `stack.restart` fetch any (STK-06)."""
    stack.back()  # it has no restart policy, so that a restart of Docker ends it
    stack.bugfix("0.1.2" if "Docker" in what else "0.1.3", *BUILT)
    ids, its = stack.ids(), images_run(stack)
    stack.restart_docker() if "Docker" in what else stack.reboot()
    all_run(stack, 120)
    assert stack.ids() == ids and images_run(stack) == its, f"STK-46: after {what}: {[n for n in ids if stack.ids().get(n) != ids[n]]}"
    assert "result" in stack.ask("stack.restart", container="poll") and images_run(stack) == its, "STK-06: a restart brought another image"
    only_the_brokers(stack, f"after {what}")


def test_STK_39_STK_05_a_machine_that_goes_over_to_a_clone(stack, record_property):
    """STK-05, STK-39: NAME takes a clone in place of the archive's folder. What `./install.sh` of the clone makes of it by itself no requirement says (STK-09 stops it for no broker, no file, or another template, and here it is the same): it is recorded, `after_install_sh_alone`, and has to leave every service answering. With the clone's own `sudo ./install-host.sh` before it, the
    stack runs the images that were built there, by their bare names, and asks no registry."""
    stack.run("docker stop cs-test-registry")
    stack.ghcr(real=True)  # from which the recipes take a base
    stack.sh(f"cp -a {stack.clone} {shlex.quote(stack_host.Host.checkout)} && chown -R {NAME}: {shlex.quote(stack_host.Host.checkout)}")
    stack.h.checkout = stack_host.Host.checkout
    alone = stack.install_web()
    images = sorted({stack.service(n)["Config"]["Image"] for n in stack.ids()})
    record_property("after_install_sh_alone", json.dumps({"status": alone.status, "said": alone.said[-600:], "images": images}))
    answering(stack)
    prepared = stack.install_host()
    assert prepared.status == 0, prepared.said[-2000:]
    done = stack.install_web()
    assert done.status == 0, done.said[-3000:]
    named = {stack.service(n)["Config"]["Image"] for n in stack.ids()}
    assert named == set(BUILT) and set(stack.ids()) == set(stack.services), f"STK-05: the stack runs {sorted(named)}"
    assert not re.search(r'image"?: "?ghcr\.io', stack.sh(f"cat {COMPOSE}")), "STK-05: the file names a registry"
    stack.ghcr(real=False)
    assert stack.stack_up().status == 0, "STK-47: in a clone the command fails without a registry"
    answering(stack)
