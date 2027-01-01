"""The images that the sandbox service built for the plugins and the agents of runs, and that nothing uses any more (REQUIREMENTS.md › Services › The sandbox service: SBX-63..SBX-66; › Image build: INST-135), in runs end to end on a real Docker (contained.py): a run's plugin or agent asks for an image at the service's
address, the run ends, and later runs start and end, with each of which the old images are removed (INST-46, INST-137). Each test's images have a label of its own; its `docker` removes those alone, so that nothing of the machine's goes, and says of any other that it is done.

Docker has two stores for its images: in the one of a fresh Engine 29 an image goes as soon as it has lost its last name, in the earlier one it stays without one (nameless_stay()). So an image that is to be there still keeps a name of its own here.

Of the project groups (SBX-64) nothing is here: a run of a group's is started otherwise than a project's."""
import json
import os
import secrets
import shutil

import pytest

from support.harness import load

from acceptance import real_docker
from acceptance.services import SANDBOX, ask, needs_services, settings_of, until

contained = load("src/services/sandbox/tests/acceptance/contained.py")
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
docker = real_docker.docker
WHO = ["plugin:contained", "agent"]

# In front of contained.py's: a removal goes through for the test's own images alone, and fails for the one whose ID is in {tmp}/kept-by-docker, as does a build under the name that is in {tmp}/name-kept-by-docker; any other build of another image than the agent's is the one that was asked for.
DOCKER = r'''#!/bin/sh
unset DOCKER_HOST
export BUILDX_BUILDER=default
case "$1 $2" in
  rmi*) shift ;;
  "image rm"*|"image remove"*) shift 2 ;;
  "image prune"*) exit 0 ;;
  *)
    if [ "$1" = build ]; then
      held=$(cat "{tmp}/name-kept-by-docker" 2>/dev/null)
      if [ -n "$held" ]; then
        case " $* " in *" $held "*|*" $held:"*) cat >/dev/null; echo "ERROR: failed to build: the disk says no" >&2; exit 1 ;; esac
      fi
      case " $* " in *" claude-agent:"*) ;; *) exec "{docker}" "$@" ;; esac
    fi
    exec "{next}" "$@" ;;
esac
for one do
  case "$one" in -*) continue ;; esac
  id=$("{docker}" image inspect --format '{{.Id}}' "$one") || exit 1
  if [ "$id" = "$(cat "{tmp}/kept-by-docker" 2>/dev/null)" ]; then
    echo "Error response from daemon: conflict: the disk says no" >&2
    exit 1
  fi
  [ "$("{docker}" image inspect --format '{{index .Config.Labels "of-the-test"}}' "$one" 2>/dev/null)" = "{mark}" ] || continue
  "{docker}" rmi "$one" || exit 1
done
'''


class Images(contained.Contained):
    """contained.py's runs, and the images they have built: `.build(run, name, …)` the ID; `.there()` {ID: its names} of the test's; `.passes(project)` a run of the project from its start to its end, so that old images are removed twice."""

    def __init__(self, cred):
        super().__init__(cred)
        self.mark = secrets.token_hex(4)
        first = cred.sb.bin / "docker"
        after = cred.sb.tmp / "docker-of-the-runs"
        shutil.copy2(first, after)
        real = shutil.which("docker", path=os.environ["PATH"])
        first.write_text(DOCKER.replace("{docker}", real).replace("{next}", str(after)).replace("{tmp}", str(self.tmp)).replace("{mark}", self.mark))
        self.mine, self.other = self.project, f"{self.project}-other"

    def name(self, what: str) -> str:
        return f"claude-sandbox-t{self.mark}-{what}"

    def run(self, project: str):
        self.project = project
        return self.start().up()

    def asks(self, run, op: str, args: dict, who: str = WHO[0]) -> dict:
        its = run.container["Config"]["Labels"]
        name = f"agent:{next(v for k, v in docker_labels(run.image).items() if k == 'claude-sandbox.agent')}" if who == "agent" else who
        return ask(self.cred.sb.home, "runtime", {"op": op, "args": args}, f"{name}@{its['claude-sandbox.run']}", SANDBOX[1])

    def build(self, run, what: str, version: str, who: str = WHO[0], tag: str = "") -> str:
        said = self.asks(run, "image.build", {"name": self.name(what) + tag, "recipe": f"FROM scratch\nLABEL of-the-test={self.mark} what={what} version={version}\n"}, who)
        assert said.get("ok", {}).get("exit") == 0, f"SBX-51: {said}"
        return docker("image", "inspect", "--format", "{{.Id}}", self.name(what) + tag).strip()

    def there(self) -> dict:
        ids = docker("images", "--all", "--quiet", "--no-trunc", "--filter", f"label=of-the-test={self.mark}").split()
        return {i["Id"]: sorted(i["RepoTags"] or []) for i in json.loads(docker("image", "inspect", *dict.fromkeys(ids)))} if ids else {}

    def over(self, run) -> None:
        run.does(exit=0)
        assert run.ends() == 0, run.said()

    def passes(self, project: str) -> None:
        self.over(self.run(project))

    def gone(self, image: str, within: float = 30) -> bool:
        return bool(until(lambda: image not in self.there(), within))

    def deleted(self, project: str) -> None:
        """The project's file is no more, as the web UI's Projects sheet or a hand has it."""
        (settings_of(self.cred.sb) / f"projects/{project}.json").unlink()
        self.cred.sb.enter()

    def close(self) -> None:
        for cid in docker("ps", "--all", "--quiet", "--filter", f"label=of-the-test={self.mark}").split():
            docker("rm", "--force", cid, check=False)
        super().close()
        for project in (self.mine, self.other):
            for image in docker("images", "--format", "{{.Repository}}:{{.Tag}}", "--filter", f"reference=claude-agent:*{project}*").split():
                docker("rmi", image, check=False)
        for image in self.there():
            docker("rmi", "--force", image, check=False)


def nameless_stay() -> bool:
    return "containerd.snapshotter" not in docker("info", "--format", "{{.DriverStatus}}")


def docker_labels(image: str) -> dict:
    return json.loads(docker("image", "inspect", image))[0]["Config"]["Labels"] or {}


@pytest.fixture
def images(cred):
    real_docker.needed()
    needs_services(cred.copy.root)
    made = Images(cred)
    yield made
    made.close()


@pytest.mark.parametrize("who", WHO)
def test_SBX_63_SBX_64_INST_135_an_image_that_a_later_one_of_the_projects_took_the_place_of_is_removed(images, who):
    """SBX-63, SBX-64, INST-135: a plugin's image, and an agent's: with its run over it stays, the current one of its project, however many runs start and end, another project's too. Once a later run of the project has had another built under the name, with another tag, the first goes with the next removal of old images, whichever project's run that is, and the
    second stays."""
    run = images.run(images.mine)
    first = images.build(run, "vm", "1", who, tag=":one")
    images.over(run)
    images.passes(images.mine)
    images.passes(images.other)
    assert first in images.there(), "SBX-64: the project's current image was removed"
    run = images.run(images.mine)
    second = images.build(run, "vm", "2", who, tag=":two")
    images.over(run)
    images.passes(images.other)
    assert images.gone(first), f"SBX-63: the image of before is left: {images.there()}"
    assert images.there() == {second: [images.name("vm") + ":two"]}, f"SBX-64: the project's current image is not there as it was: {images.there()}"


def test_SBX_64_an_image_that_an_open_run_had_built_or_was_answered_or_a_container_uses_stays(images):
    """SBX-64: images that are the current ones of nobody: one that a run which is still open had built, one that a run still open was answered in `image.list`, and one that a stopped container uses, which is none of the sandbox's own but somebody's: each stays, with its name, as other runs start and end; once that is over, it goes with the next removal."""
    run = images.run(images.mine)
    held = {what: images.build(run, what, "1", tag=":one") for what in ("listed", "used", "built")}
    images.over(run)
    uses = docker("create", "--label", f"of-the-test={images.mark}", held["used"], "/none").strip()
    lists = images.run(images.other)
    said = images.asks(lists, "image.list", {"name": images.name("listed")})
    assert [i["id"] for i in said.get("ok", [])] == [held["listed"]], f"the check itself: {said}"
    builds = images.run(images.mine)
    held["open"] = images.build(builds, "open", "1", tag=":one")
    after = images.run(images.mine)
    current = {what: images.build(after, what, "2", tag=":two") for what in held}
    images.over(after)
    images.passes(images.mine)
    there = images.there()
    assert images.gone(held["built"]), f"SBX-63: the one that nothing holds is left: {there}"
    there = images.there()
    lost = {what: there.get(held[what], "the image itself") for what in ("listed", "used", "open") if there.get(held[what]) != [f"{images.name(what)}:one"]}
    assert not lost, f"SBX-64: of images that are used were removed, or lost their names: {lost}; there are {there}"
    images.over(lists)
    images.over(builds)
    docker("rm", uses)
    images.passes(images.mine)
    images.passes(images.mine)
    assert all(images.gone(image) for image in held.values()), f"SBX-63: left once nothing uses them: {images.there()}"
    assert set(images.there()) == set(current.values()), f"SBX-64: the current ones are not there: {images.there()}"


def test_SBX_64_INST_138_the_images_of_a_project_that_is_no_more_go_also_after_the_service_was_started_again(images):
    """SBX-64, SBX-63: the current image of a project stays while the project is there; once the project's file is deleted it goes with the next run of another project's, though the sandbox service that had it built was killed and started again meanwhile. The other project's own, built under the same name, stays."""
    run, other = images.run(images.mine), images.run(images.other)
    its, theirs = images.build(run, "vm", "its", tag=":its"), images.build(other, "vm", "theirs", tag=":theirs")
    images.over(run)
    images.over(other)
    images.killed()
    images.service.start()
    images.passes(images.other)
    assert set(images.there()) == {its, theirs}, f"SBX-64: {images.there()}"
    images.deleted(images.mine)
    images.passes(images.other)
    assert images.gone(its), f"SBX-64: the image of a project that is no more is left: {images.there()}"
    assert set(images.there()) == {theirs}, f"SBX-64: the image of the other project went: {images.there()}"


def test_SBX_65_an_image_that_the_service_has_no_record_of_or_that_has_another_name_stays(images):
    """SBX-65: beside an image that the service built and removes: one built by hand under a name of the same form with the labels that the service's own has, which it never built; and one it did build, that somebody has given a name of their own beside: both stay with all their names, though they are nobody's current one."""
    run = images.run(images.mine)
    ours, named = images.build(run, "ours", "1"), images.build(run, "named", "1")
    labels = [word for k, v in docker_labels(ours).items() for word in ("--label", f"{k}={v}")]
    docker("build", "--quiet", "--tag", images.name("by-hand"), *labels, "-", input="FROM scratch\nLABEL by=hand\n")
    by_hand = docker("image", "inspect", "--format", "{{.Id}}", images.name("by-hand")).strip()
    docker("tag", named, f"of-somebodys-{images.mark}:own")
    images.over(run)
    images.deleted(images.mine)
    images.passes(images.other)
    images.passes(images.other)
    assert images.gone(ours), f"the check itself, SBX-63: an unused image is left: {images.there()}"
    there = images.there()
    assert there.get(by_hand) == [images.name("by-hand") + ":latest"], f"SBX-65: an image that the service did not build: {there}"
    assert f"of-somebodys-{images.mark}:own" in there.get(named, []), f"SBX-65: an image with a name of somebody's: {there}"


@pytest.mark.parametrize("what", ["its name cannot be taken", "without its name it cannot be removed"])
def test_SBX_66_an_image_that_cannot_be_removed_is_warned_of_once_a_time_and_tried_again(images, what):
    """SBX-66: Docker does not let go of one of two unused images, neither its name nor itself, or not itself alone: the service's log has one warning line of it that names the image and says why, the other one is gone, and the run goes on; the next time, Docker being willing, it goes."""
    if what.startswith("without") and not nameless_stay():
        pytest.skip("this Docker keeps no image that has lost its name: there is none that it could refuse to remove")
    run = images.run(images.mine)
    stuck, other = images.build(run, "stuck", "1"), images.build(run, "other", "1")
    images.over(run)
    images.deleted(images.mine)
    (images.tmp / "kept-by-docker").write_text(stuck)
    if what.startswith("its name"):
        (images.tmp / "name-kept-by-docker").write_text(images.name("stuck"))
    before = len(images.service.said().splitlines())
    run = images.run(images.other)
    assert images.gone(other) and stuck in images.there(), f"SBX-66: the other image: {images.there()}"

    def lines():
        return [line for line in images.service.said().splitlines()[before:] if "the disk says no" in line or images.name("stuck") in line or stuck.removeprefix("sha256:")[:12] in line]
    assert until(lines, 20), f"SBX-66: nothing is said of it: {images.service.said()[-2000:]}"
    said = lines()
    assert len(said) == 1 and "warning" in said[0].lower() and "the disk says no" in said[0], f"SBX-66: {said}"
    assert images.name("stuck") in said[0] or stuck.removeprefix("sha256:")[:12] in said[0], f"SBX-66: the image is not named: {said[0]}"
    (images.tmp / "kept-by-docker").unlink()
    (images.tmp / "name-kept-by-docker").unlink(missing_ok=True)
    images.over(run)
    images.passes(images.other)
    assert images.gone(stuck), f"SBX-66: it is not tried again: {images.there()}"
