"""Where the Docker adapter keeps a run's mirror and how it removes a volume (REQUIREMENTS.md › Runtime port, RTM-11, RTM-13; MIR-01,
MIR-03, MIR-04; ARCHITECTURE.md › Volumes and secrets on Docker, › A mirror's place, › Removing a volume): the port over that adapter
(running.py's Port on the backend `docker`), in a HOME of the test's own. A volume is a directory: but for the last test no engine is
asked, and none is needed."""
import os
import re
import shutil
import time
from pathlib import Path

import pytest

from support.harness import load

from acceptance import real_docker

running = load("src/orchestration/tests/acceptance/running.py")

RUN = "0a1b2c"
MIRROR = f"workspace/{RUN}"
REPO, DATE = "claude-sandbox.repo", "claude-sandbox.date"


@pytest.fixture
def port(home):
    return running.Port("docker", home, "10.224.0.0/20")


@pytest.fixture
def workspaces(home) -> Path:
    return home / ".agent-workspaces"


def there(workspaces: Path) -> list[str]:
    return sorted(p.name for p in workspaces.iterdir()) if workspaces.is_dir() else []


def today() -> str:
    return time.strftime("%Y%m%d", time.gmtime())


# --- RTM-13, MIR-01, MIR-03: a mirror's place ------------------------------------------------------------------------

def test_RTM_13_MIR_01_a_mirror_is_made_where_its_labels_say(port, workspaces):
    """RTM-13, MIR-01: volume.create of `workspace/<RUN_ID>` with the labels claude-sandbox.repo and claude-sandbox.date:
    `~/.agent-workspaces/<repo>-<date>-<RUN_ID>`, a directory, which volume.path answers and volume.list gives with both labels."""
    port.ok("volume.create", name=MIRROR, labels={REPO: "my-app", DATE: "20261112"})
    place = workspaces / f"my-app-20261112-{RUN}"
    assert there(workspaces) == [place.name] and place.is_dir() and not place.is_symlink(), f"MIR-01: {there(workspaces)}"
    assert port.ok("volume.path", name=MIRROR) == str(place)
    [listed] = port.ok("volume.list")
    assert set(listed) == {"name", "labels"} and listed["name"] == MIRROR, f"RTM-01: {listed}"
    assert {k: listed["labels"].get(k) for k in (REPO, DATE)} == {REPO: "my-app", DATE: "20261112"}, listed


def test_RTM_13_a_label_left_out_is_repo_and_today(port, workspaces):
    """RTM-13: no label for the repo: `repo` (MIR-01's for a project without one); none for the date: today, UTC."""
    before = today()
    port.ok("volume.create", name=MIRROR, labels={})
    assert there(workspaces) in ([f"repo-{day}-{RUN}"] for day in {before, today()}), f"RTM-13: {there(workspaces)}"


@pytest.mark.parametrize("label", [REPO, DATE])
@pytest.mark.parametrize("value", ["../../x", "a/b", "a:b", "a\0b"])
def test_RTM_13_a_label_that_would_lead_elsewhere_is_refused_and_makes_nothing(port, home, workspaces, label, value):
    """RTM-13: a repo or a date with a `/`, a `:` or a NUL is part of no directory's name: `refused`, and nothing is made."""
    before = sorted(home.rglob("*"))
    err = port.error("volume.create", name=MIRROR, labels={REPO: "widget", DATE: "20261112", label: value})
    assert err["kind"] == "refused", f"RTM-13: {err}"
    assert there(workspaces) == [] and not [p for p in home.rglob("*") if p not in before and RUN in p.name], "RTM-13: made all the same"


@pytest.fixture
def old(workspaces) -> Path:
    """A mirror a sandbox before stage 4 left (no labels beside the state), another run's, and a directory of the user's."""
    for name in (f"my-app-20251231-{RUN}", "widget-20260101-ffffff", "the-users-own"):
        (workspaces / name / "src").mkdir(parents=True)
        (workspaces / name / "src/file").write_text(name)
    return workspaces / f"my-app-20251231-{RUN}"


def test_RTM_13_a_mirror_of_any_age_is_a_volume_with_the_labels_its_directorys_name_says(port, old):
    """RTM-13, MIR-11: volume.list gives a mirror from before there were labels, its two labels read off its name, and finds it by one;
    the user's own directory beside it, of another form, is no volume."""
    listed = {v["name"]: v["labels"] for v in port.ok("volume.list")}
    assert set(listed) == {MIRROR, "workspace/ffffff"}, f"RTM-13: {listed}"
    assert {k: listed[MIRROR].get(k) for k in (REPO, DATE)} == {REPO: "my-app", DATE: "20251231"}, listed
    assert [v["name"] for v in port.ok("volume.list", labels={REPO: "widget"})] == ["workspace/ffffff"]


def test_RTM_13_MIR_03_a_mirror_that_is_there_is_taken_whatever_the_labels_say(port, old, workspaces):
    """RTM-13, MIR-03: created again with another repo and date, as a run resumed on another day would: the directory there is, with
    what is in it, and none made beside it."""
    before = there(workspaces)
    port.ok("volume.create", name=MIRROR, labels={REPO: "renamed", DATE: "20261112"})
    assert there(workspaces) == before and port.ok("volume.path", name=MIRROR) == str(old), f"MIR-03: {there(workspaces)}"
    assert (old / "src/file").exists(), "RTM-13: a volume that was there was emptied"


def test_MIR_03_RTM_13_a_mirror_removed_and_made_again_with_the_labels_it_had_is_the_same_directory_empty(port, old, workspaces):
    """MIR-03 as the service does it: the labels volume.list gives, volume.remove, volume.create with them: the directory of before,
    emptied; the others' stay."""
    [labels] = [v["labels"] for v in port.ok("volume.list") if v["name"] == MIRROR]
    assert port.ok("volume.remove", name=MIRROR) is True
    assert there(workspaces) == ["the-users-own", "widget-20260101-ffffff"], f"RTM-11: {there(workspaces)}"
    port.ok("volume.create", name=MIRROR, labels=labels)
    assert there(workspaces) == sorted(["the-users-own", "widget-20260101-ffffff", old.name]), f"MIR-03: {there(workspaces)}"
    assert list(old.iterdir()) == [], "MIR-03: not emptied"
    assert (workspaces / "the-users-own/src/file").exists() and (workspaces / "widget-20260101-ffffff/src/file").exists()


def test_MIR_04_removing_a_mirror_removes_every_directory_of_the_runs(port, old, workspaces):
    """MIR-04, RTM-11: two directories end in the run's id: volume.remove takes both; again: `false`."""
    (workspaces / f"renamed-20260202-{RUN}").mkdir()
    assert port.ok("volume.remove", name=MIRROR) is True
    assert there(workspaces) == ["the-users-own", "widget-20260101-ffffff"], f"MIR-04: {there(workspaces)}"
    assert port.ok("volume.remove", name=MIRROR) is False


# --- RTM-11: what another user wrote, and no image to remove it with ---------------------------------------------------

# This machine's docker, but that it lists no image while $IMAGES is not there, as on a machine where no run has built one.
NO_IMAGE = '''#!/bin/sh
echo "$*" >>"{log}"
if [ ! -e "{images}" ]; then case "$1 $2" in images*|"image ls"*|"image list"*) exit 0 ;; esac; fi
exec "{docker}" "$@"
'''


def test_RTM_11_with_no_image_of_the_sandboxs_what_another_user_wrote_is_failed_naming_the_directory(port, tmp_path):
    """RTM-11 (ARCHITECTURE.md › Removing a volume): root's files, in a folder of root's, in a volume, and no image the sandbox's run built:
    volume.remove is `failed`, naming the directory (MIR-05's message takes it from there), and pulls and starts nothing; what is left is a volume still, and
    once there is an image it is removed."""
    real_docker.needed()
    image = real_docker.image()
    log, images, own = tmp_path / "asked", tmp_path / "images", tmp_path / "bin"
    own.mkdir()
    (own / "docker").write_text(NO_IMAGE.format(log=log, images=images, docker=shutil.which("docker")))
    (own / "docker").chmod(0o755)
    port.backend.env["PATH"] = f"{own}:{os.environ['PATH']}"
    name = port.volume("theirs")
    place = port.ok("volume.path", name=name)

    def as_root(script):
        real_docker.docker("run", "--rm", "--user", "0", "--network", "none", "--volume", f"{place}:/v", image, "sh", "-c", script)
    as_root("mkdir /v/d && echo x >/v/d/f && chmod 700 /v/d")
    try:
        log.unlink(missing_ok=True)
        err = port.error("volume.remove", name=name)
        assert err["kind"] == "failed" and place in err["message"], f"RTM-11: {err}"
        asked = log.read_text().splitlines() if log.exists() else []
        assert not [a for a in asked if re.match(r"(image )?pull|(container )?(run|create|start)\b", a)], f"RTM-11: {asked}"
        assert name in [v["name"] for v in port.ok("volume.list")], "RTM-11: what is left is no volume any more"
        images.touch()
        assert port.ok("volume.remove", name=name) is True and not Path(place).exists(), "RTM-11: not removed once there is an image"
    finally:
        if Path(place).exists():
            as_root("rm -rf /v/d")
