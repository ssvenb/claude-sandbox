"""Acceptance tests of the weekly build of CI's images, which brings Debian's updates to them (REQUIREMENTS.md, "Tests in CI": CI-47, CI-48, and by them CI-33, CI-43 and CI-44; SECURITY.md: CI-38): the workflow's `schedule`, and the jobs of a run that it starts, as GitHub
runs them, with ci_registry.py's stand-ins: what an image's packages are, and in which versions, the stand-in says. The last test is on a real Docker: whether an image that is built today has every package in the newest version that Debian has."""
import json
import re
import time

import pytest

from acceptance import real_docker
from acceptance.test_ci_auto_merge import code, section, triggers
from acceptance.test_ci_pull_request import mapping, scalar
from real.acceptance.repository.ci_registry import CLEAN, EVERY, IMAGE, LABEL, OWNER, RUNS, WORKFLOWS, Real, event, pushing_job, registry, starts, template
from real.acceptance.repository.test_ci_images import every_unit_folder, units_of_a_push

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
NEWER = {"versions": {"libc6": "2.0-1"}}  # one package of the image's in another version than the stand-in's first


def anew(registry) -> str:
    """The tag that an image has which is built today."""
    return f"{registry.commit}-{time.strftime('%Y%m%d', time.gmtime())}"


def test_CI_47_CI_36_it_starts_once_a_week_and_pushes(registry):
    """CI-47: tests.yml has one schedule, on one day of the week at one time; a run that it starts gets as far as the job that pushes, for each image, and for no failed job (CI-34)."""
    its = "\n".join(section(code((WORKFLOWS / "tests.yml").read_text()).splitlines(), "on"))
    crons = re.findall(r"cron:\s*[\"']([^\"']+)[\"']", its)
    assert "schedule" in triggers(code((WORKFLOWS / "tests.yml").read_text())) and len(crons) == 1, f"CI-47: {its}"
    assert re.fullmatch(r"\d+ \d+ \* \* [0-7]", crons[0]), f"CI-47: `{crons[0]}` is not once a week"
    assert starts(event("schedule")) and not starts(event("schedule"), results={"unit": "failure"}), "CI-47: once the unit tests have succeeded"
    assert json.loads(units_of_a_push(registry, event("schedule", sha=registry.commit)).context["steps"]["image"]["outputs"]["images"]) == list(EVERY), "CI-47"


def test_CI_47_CI_44_every_unit_test_runs_first_whatever_has_changed(registry):
    """CI-47: the unit tests of every component and those across them, though no image is built from anything new."""
    def tests(root):
        (root / "tests/unit").mkdir(parents=True)
        (root / "tests/unit/test_architecture.py").write_text("def test_it():\n    pass\n")
    registry.push(tests)
    for image in EVERY:
        registry.runs(image)
    done = units_of_a_push(registry, event("schedule", sha=registry.commit), pushed="")
    assert not done.failed and (done.unit, done.vitest) == every_unit_folder(registry), f"CI-47: {done.unit}, {done.vitest}\n{done.said}"
    assert "unit" in pushing_job().needs


@pytest.mark.parametrize("image", EVERY)
def test_CI_47_each_image_is_built_anew_without_a_cache_and_pushed_where_a_package_is_newer(registry, image):
    """CI-47, CI-33: nothing that the image is built from has changed, and a package of it is newer: built without a build cache, pushed as `<commit>-<yyyymmdd>`, `main` moved to it, under the same digest of its inputs (CI-40), so that the next push finds nothing to build."""
    registry.runs(image)
    at, before = f"{OWNER}/{image}", registry.images
    registry.holds(**NEWER)
    done = registry.runs(image, weekly=True)
    [built] = done.builds
    assert "--no-cache" in built["options"], f"CI-47: {built['options']}"
    assert done.pushed == [f"{at}:{anew(registry)}", f"{at}:main"], f"CI-47: pushed: {done.pushed}"
    now = registry.images
    assert now[f"{at}:main"] == now[f"{at}:{anew(registry)}"] != before[f"{at}:main"] and now[f"{at}:{registry.commit}"] == before[f"{at}:{registry.commit}"], "CI-47: the tags"
    assert now[f"{at}:main"]["config"]["Labels"][LABEL] == before[f"{at}:main"]["config"]["Labels"][LABEL], "CI-40"
    after = registry.runs(image)
    assert not after.builds and registry.images == now, "CI-41: the next push builds it again"


@pytest.mark.parametrize("kind, holds", [("a Debian package", {"versions": {"git": "1:9"}}), ("a Python package", {"versions": {"fastapi": "9"}}), ("a package more", {"debian": [*CLEAN["debian"], ["zlib1g", "libs"]]})], ids=lambda v: v if isinstance(v, str) else "")
def test_CI_47_any_package_that_is_another_counts(registry, kind, holds):
    """CI-47 ("unless every package of it has the version that it has in the image that the tag names")."""
    registry.runs()
    registry.holds(**holds)
    assert registry.runs(weekly=True).pushed == [f"{IMAGE}:{anew(registry)}", f"{IMAGE}:main"], f"CI-47: {kind}"


def test_CI_47_nothing_is_pushed_where_every_package_has_the_version_it_had(registry):
    """CI-47: built and looked at, and neither pushed nor the tag moved; its run passes."""
    registry.runs()
    before = registry.images
    done = registry.runs(weekly=True)
    assert len(done.builds) == 1 and not done.pushed and registry.images == before, f"CI-47: {done.pushed}"


def test_CI_47_an_image_that_the_registry_does_not_have_is_pushed(registry):
    """CI-47: there is no tag `main` whose packages it could be compared with."""
    assert registry.runs(weekly=True).pushed == [f"{IMAGE}:{anew(registry)}", f"{IMAGE}:main"]


def test_CI_47_CI_33_the_tag_main_stays_where_the_branch_has_moved_on(registry):
    """CI-47 ("move its tag main to it as CI-33 says")."""
    registry.runs()
    was = registry.images[f"{IMAGE}:main"]
    registry.holds(**NEWER)
    registry.head_is("f" * 40)
    assert registry.runs(weekly=True).pushed == [f"{IMAGE}:{anew(registry)}"] and registry.images[f"{IMAGE}:main"] == was, "CI-33"


def test_CI_47_CI_43_what_may_not_be_passed_on_is_not_pushed(registry):
    """CI-47 ("look into it as CI-43 says")."""
    registry.runs()
    before = registry.images
    registry.holds(**NEWER, debian=[*CLEAN["debian"], ["unrar", "non-free/utils"]])
    done = registry.run(weekly=True)
    assert done.failed and "unrar" in done.said and not done.pushed and registry.images == before, f"CI-43: {done.said}"


@pytest.mark.parametrize("fault", ["docker build .*{}:", "docker push .*{}:[0-9a-f]{{40}}-", "docker push .*{}:main$"], ids=["the build", "the push", "the move of the tag"])
def test_CI_48_one_that_fails_fails_the_check_and_the_others_go_on(registry, fault):
    """CI-48: its run of the job fails, its tag main stays; the others are pushed."""
    for image in EVERY:
        registry.runs(image)
    before = registry.images
    registry.holds(**NEWER)
    registry.fails([fault.format(RUNS), "it went wrong"])
    done = {image: registry.run(image, weekly=True) for image in EVERY}
    assert {image for image in EVERY if done[image].failed} == {RUNS}, f"CI-48: {[(i, d.failed) for i, d in done.items()]}"
    assert {image for image in EVERY if registry.images[f"{OWNER}/{image}:main"] != before[f"{OWNER}/{image}:main"]} == set(EVERY) - {RUNS}, "CI-48: the tags main"
    strategy = section(pushing_job().lines, "strategy")
    assert scalar(strategy, mapping(strategy)["fail-fast"]) == "false", "CI-48: one image's failure ends the others' runs"


def test_CI_47_on_a_real_docker_an_image_has_every_package_in_debians_newest_version(tmp_path, template):
    """CI-47, STK-33: the runs' image, which has the most packages, built without a cache and pushed to a registry of the test's own: apt, asked in it for Debian's and its security archive's newest versions, has nothing to upgrade, of the base image's packages either; built once more the same day, it is not pushed again."""
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        registry.runs(RUNS, weekly=True)
        tags = registry.tags(RUNS)
        assert set(tags) == {anew(registry), "main"} and tags["main"] == tags[anew(registry)], f"CI-47: {tags}"
        said = real_docker.docker("run", "--rm", "--user", "0", "--entrypoint", "sh", f"{registry.at}/an-owner/{RUNS}:main", "-ec", "apt-get update -qq >/dev/null; cat /etc/apt/sources.list /etc/apt/sources.list.d/* 2>/dev/null || true; apt-get -s dist-upgrade", timeout=300)
        assert "security" in said, "CI-47: Debian's security archive is not among what the image's packages come from"
        assert (old := re.findall(r"(?m)^Inst (\S+) \[", said)) == [], f"CI-47: not in their newest version: {old}"
        registry.asked()
        registry.runs(RUNS, weekly=True)
        assert "build" in (asked := registry.asked()) and "push" not in asked and registry.tags(RUNS) == tags, f"CI-47: {asked}"
    finally:
        registry.close()
