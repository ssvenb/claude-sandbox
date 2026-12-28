"""The sandbox installed out of CI's archive, on a real Docker under a real systemd (stack_host.py, web_stack.py), for step 6.3 of stage 6 (REQUIREMENTS.md › The services' containers: STK-02, STK-05, STK-06, STK-07, STK-13, STK-28, STK-30, STK-38; › Installation and running: INST-25; › Tests in CI: CI-49; the web UI's WEB-335;
SECURITY.md: SEC-122): what whoever downloads the archive does, both installers and run.sh out of the folder that it unpacks to, with nothing of a clone's.

The registry is one of the test's own on that host, in ghcr.io's place: Docker there takes its name for this machine's and trusts its certificate. What it has are the images that install.sh has built there first, in a clone, pushed under the names that the compose file's template gives (`ghcr.io/<owner>`); the archive is .github/archive.py's, of that
clone. Then every image is taken off the host, the clone is moved away, and what follows has the archive and the registry alone. images.json at the archive's top is the list of digests, `{<image>: "sha256:…"}`, and the stack's option `images` the same. The tests go in the file's order: from the first installation to a host whose registry is gone."""
import json
import re
import shlex

import pytest

from acceptance import stack_host
from acceptance.stack_host import NAME, UID, Up, answering
from acceptance.stack_stub import BUILT, IN_THE_STACK, SERVICES_IMAGE, image_of
from real.acceptance.stack.web_stack import WebHost, answered

REGISTRY = "cs-test-registry"
TRUST = """set -e
mkdir -p /root/registry /etc/docker/certs.d/ghcr.io
openssl req -x509 -newkey rsa:2048 -nodes -keyout /root/registry/key -out /root/registry/crt -days 3 -subj /CN=ghcr.io -addext subjectAltName=DNS:ghcr.io 2>/dev/null
cp /root/registry/crt /etc/docker/certs.d/ghcr.io/ca.crt
docker pull --quiet registry:2 >/dev/null
docker run --detach --name cs-test-registry --publish 127.0.0.1:443:5000 --volume /root/registry:/its:ro --env REGISTRY_HTTP_TLS_CERTIFICATE=/its/crt --env REGISTRY_HTTP_TLS_KEY=/its/key registry:2 >/dev/null
echo 127.0.0.1 ghcr.io >>/etc/hosts
"""


class Archived(WebHost):
    """The host: `.clone` where the clone was, `.checkout` the archive's folder, `.digests` what its images.json says, `.owner` the registry's part of an image's name before the image's own."""

    def push(self, image: str, what: str) -> str:
        """`what`, an image there, pushed as that one's tag `main`: its digest."""
        ref = f"{self.owner}/{image}"
        self.sh(f"docker tag {what} {ref}:main && docker push --quiet {ref}:main", timeout=600)
        return next(d for d in json.loads(self.docker("image", "inspect", "--format", "{{json .RepoDigests}}", f"{ref}:main")) if d.startswith(f"{ref}@")).partition("@")[2]

    def archive(self) -> None:
        self.clone, there = self.checkout, "/root/of-ci"
        self.sh(f"mkdir -p {there} && git config --global --add safe.directory '*' && cd {shlex.quote(self.clone)} && python3 -I .github/archive.py make {there}/claude-sandbox.tar.gz {shlex.quote(json.dumps(self.digests))}")
        self.sh(f"mkdir /tmp/of-it && cp {there}/claude-sandbox.tar.gz /tmp/of-it/ && chown -R {NAME} /tmp/of-it")
        self.sh("mkdir -p ~/downloaded && tar -xzf /tmp/of-it/claude-sandbox.tar.gz -C ~/downloaded", user=NAME)
        self.checkout = f"{stack_host.HOME}/downloaded/claude-sandbox-{self.commit}"

    def cleared(self) -> None:
        """No container of the stack's, no image but the registry's, no build cache, no clone."""
        self.sh(f"docker rm --force $(docker ps --all --quiet --filter label=com.docker.compose.project={stack_host.PROJECT}) >/dev/null; docker image prune --all --force >/dev/null; docker builder prune --all --force >/dev/null; mv {shlex.quote(self.clone)} /root/the-clone", timeout=300)
        left = [i for i in self.docker("image", "ls", "--all", "--format", "{{.Repository}}").split() if i != "registry"]
        assert not left, f"the check itself: there are images still: {left}"

    def listed(self, **digests) -> None:
        """The archive's list with these digests in place of its own, as another archive has it."""
        self.digests = {**self.digests, **digests}
        self.sh(f"cat >{self.checkout}/images.json", user=NAME, input=json.dumps(self.digests))


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = Archived()
    try:
        try:
            of_ci(h)
        except AssertionError as why:  # said by each test, not once before them
            h.prepared = h.installed = stack_host.Done(1, str(why))
        else:
            h.prepared, h.installed = h.install_host(), h.install_web()
        yield h
    finally:
        h.close()


def of_ci(h) -> None:
    """What CI does for whoever installs the sandbox: the images in the registry, the archive with their digests; and then a machine that has neither a clone nor an image."""
    prepared = h.install_host()
    assert prepared.status == 0, prepared.said
    built = h.install_web()
    assert built.status == 0, f"STK-39: in a clone: {built.said[-3000:]}"
    lacking = [image for image in BUILT if h.run(f"docker image inspect {image}").status]
    assert not lacking, f"STK-39: in a clone install.sh builds no {lacking}"
    owners = set(re.findall(r"ghcr\.io/[a-z0-9-]+", h.sh(f"cat {shlex.quote(h.checkout)}/src/broker/compose.yml")))
    assert len(owners) == 1, f"STK-05, SEC-122: the compose file's template names as the images' registry {sorted(owners)}"
    [h.owner] = owners
    published(h)


def published(h) -> None:
    h.sh(TRUST, timeout=600)
    # Docker's daemon goes by the /etc/hosts of some seconds ago: nothing is pushed before a pull of an image that nobody has was asked of the test's registry, as that one's log says.
    ours = lambda: h.run(f"docker pull ghcr.io/cs-test/is-it-ours:1; docker logs {REGISTRY} 2>&1 | grep -q cs-test/is-it-ours").status == 0  # noqa: E731
    assert h.until(ours, 60, 1), "the check itself: Docker does not take the test's registry for ghcr.io"
    h.digests = {image: h.push(image, image) for image in BUILT}
    h.archive()
    h.cleared()


@pytest.fixture
def stack(host):
    return Up(host)


def runs(host) -> dict:
    """{container of the stack: the digests of the image it runs}."""
    return {name: [d.partition("@")[2] for d in json.loads(host.docker("image", "inspect", "--format", "{{json .RepoDigests}}", host.service(name)["Image"]))] for name in host.ids()}


def test_CI_49_STK_02_both_installers_run_out_of_the_archive_alone(host):
    """CI-49, STK-02, STK-06: each ends with exit status 0 where there is neither a clone nor an image on the machine; run.sh, out of the same folder, asks the services."""
    assert host.prepared.status == 0, f"CI-49: install-host.sh: {host.prepared.said[-3000:]}"
    assert host.installed.status == 0, f"CI-49: install.sh: {host.installed.said[-3000:]}"
    answering(host)
    done = host.run(f"cd / && {shlex.quote(host.checkout)}/run.sh --list", user=NAME)
    assert done.status == 0 and "No sessions" in done.said, f"CI-49: run.sh: {done.said[-1500:]}"


def test_STK_05_STK_30_STK_38_each_container_runs_the_image_that_the_archives_list_gives(stack):
    """STK-05, STK-30, STK-38, STK-28: each container of the stack runs the image of the digest that images.json has for its own, fetched from the registry, and nothing was built; root's program has the digests among the options."""
    its = runs(stack)
    wrong = {name: digests for name, digests in its.items() if image_of(name) in stack.digests and stack.digests[image_of(name)] not in digests}
    assert set(its) == set(stack.services) and not wrong, f"STK-05: {wrong}, the list: {stack.digests}"
    assert "Building" not in stack.installed.said and re.search(r"(?m)^Total:\s+0B", stack.docker("builder", "du")), "STK-05: something was built"
    assert stack.ask("stack.status")["result"]["options"].get("images") == stack.digests, f"STK-28: {stack.ask('stack.status')['result']['options'].get('images')}"


def test_INST_25_STK_06_a_second_run_changes_nothing(stack):
    """INST-25, STK-06."""
    ids = stack.ids()
    done = stack.install_web()
    assert done.status == 0 and stack.ids() == ids, f"INST-25: {done.said[-1500:]}"


def test_WEB_335_the_web_ui_gives_the_commands_that_fetch_and_unpack_the_newest_archive(stack):
    """WEB-335, LOG-20: of a stack that was brought up out of the archive `GET /api/server` says the commit its image was built from, and as the commands that update it the download of the release's archive, its unpacking and `./install.sh` with the flags, in this order, and no `git pull`."""
    said = json.dumps(json.loads(answered(stack, "/api/server").body), ensure_ascii=False)
    assert stack.commit[:7] in said, f"WEB-335: {said}"
    assert re.search(r"releases/download/archive/claude-sandbox\.tar\.gz.*\btar\b.*\./install\.sh", said, re.S) and "git pull" not in said, f"WEB-335: {said}"


NO = "sha256:" + "0" * 64
UNFIT = {"no digest": {SERVICES_IMAGE: "latest"}, "a digest that is cut": {SERVICES_IMAGE: "sha256:" + "0" * 63}, "an image of another registry": {SERVICES_IMAGE: f"docker.io/library/alpine@{NO}"}, "one of ours by its whole name": {SERVICES_IMAGE: f"ghcr.io/ssvenb/{SERVICES_IMAGE}@{NO}"},
         "a tag beside the digest": {SERVICES_IMAGE: f":main@{NO}"}, "what Compose would fill in": {SERVICES_IMAGE: "${HOME}"}, "a line break": {SERVICES_IMAGE: f"{NO}\nprivileged: true"}, "a name that is none of them": {"claude-sandbox-other": NO}, "a number": {SERVICES_IMAGE: 7}}


@pytest.mark.parametrize("which", UNFIT)
def test_SEC_122_an_image_that_is_not_to_be_is_refused_and_nothing_is_another(stack, which):
    """SEC-122: the option `images` as install.sh handed it over, but for one entry: refused, naming the option; nothing is fetched, the stack and the options it has are as they were."""
    had, before = stack.ask("stack.status")["result"]["options"], stack.ids()
    said = stack.ask("stack.up", **stack.options_with(images={**stack.digests, **UNFIT[which]}))
    assert said.get("refused") is True and "images" in said["error"], f"SEC-122: {which}: {said}"
    assert stack.ask("stack.status")["result"]["options"] == had and stack.ids() == before, f"SEC-122: {which}: refused, and something is another"


def test_STK_05_an_image_that_cannot_be_fetched_leaves_the_stack_as_it_was(stack):
    """STK-05: the list has of one image a digest that the registry does not: install.sh stops with exit status 1, naming the image and why; `stack.up` answers with the kind `failed`; the containers are those of before, and a restart of one goes by the images of before."""
    before, its = stack.ids(), dict(stack.digests)
    stack.listed(**{"claude-sandbox-runs": NO})
    try:
        done = stack.install_web()
        assert done.status == 1 and "claude-sandbox-runs" in done.said.rpartition("❌")[2] and re.search("not found|unknown", done.said.rpartition("❌")[2]), f"STK-05: exit status {done.status}: {done.said[-1500:]}"
        said = stack.ask("stack.up", **stack.options_with(images=stack.digests))
        assert "error" in said and not said.get("refused") and "claude-sandbox-runs" in said["error"], f"STK-05: {said}"
        assert stack.ids() == before, "STK-05: the stack is another"
        assert "result" in stack.ask("stack.restart", container="poll") and its[SERVICES_IMAGE] in runs(stack)["poll"]
    finally:
        stack.listed(**its)


def test_STK_05_STK_06_STK_13_a_newer_archive_brings_the_image_that_is_another_and_the_old_one_goes(stack):
    """STK-05, STK-06, STK-13: a newer list with another digest of the services' image alone: with the next install.sh the services' containers are made anew from it, and no other; the image of before, which no container uses, is gone."""
    before, old, its = stack.ids(), stack.service("poll")["Image"], dict(stack.digests)
    assert stack.run(f"printf 'FROM {stack.owner}/{SERVICES_IMAGE}@{its[SERVICES_IMAGE]}\\nLABEL newer=1\\n' | docker build --quiet --tag newer -").status == 0
    stack.listed(**{SERVICES_IMAGE: stack.push(SERVICES_IMAGE, "newer")})
    stack.docker("image", "rm", "newer", f"{stack.owner}/{SERVICES_IMAGE}:main")
    done = stack.install_web()
    assert done.status == 0, done.said[-2500:]
    now = stack.ids()
    assert {name for name in now if now[name] != before[name]} == set(IN_THE_STACK), "STK-06: the containers that were made anew"
    assert all(stack.digests[SERVICES_IMAGE] in runs(stack)[name] for name in IN_THE_STACK), "STK-05"
    assert old not in stack.docker("image", "ls", "--all", "--quiet", "--no-trunc").split(), "STK-13: the image of before is there still"


def test_STK_05_STK_03_a_boot_and_a_restart_fetch_nothing(stack):
    """STK-05 ("at a boot and at a restart root's program shall fetch nothing"), STK-03: the registry is gone: `stack.restart` and a boot of the machine bring every container up from what is there."""
    stack.docker("rm", "--force", "--volumes", REGISTRY)
    assert "result" in (said := stack.ask("stack.restart", container="poll")), f"STK-05: {said}"
    stack.reboot()
    assert stack.until(lambda: set(stack.ids()) == set(stack.services), 120), f"STK-03: after the boot there run {sorted(stack.ids())}"
    answering(stack, 120)
    assert stack.run(f"docker inspect {REGISTRY}").status != 0 and all(stack.service(name)["Config"]["User"] == f"{UID}:{stack_host.GID}" for name in IN_THE_STACK)
