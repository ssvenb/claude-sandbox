"""Acceptance tests of what a push to the default branch runs (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-57, and by it CI-03, CI-06, CI-10, CI-13, CI-14, CI-17, CI-18, CI-23, CI-24, CI-52 and SPEC-10): the images and then the release, and nothing else.
Which workflows start, by their triggers; which jobs of deploy.yml's and of tests.yml's runs run, by a run of the job that works out what runs and every job's `needs` and `if:` as GitHub goes through them (ci_registry.py's whole_run()). What the two jobs do: test_ci_images.py and
test_ci_release.py."""
import json
import re

import pytest

from test_ci_auto_merge import code, section, triggers
from test_ci_pull_request import interpolate, mapping, scalar
from ci_registry import EVERY, OWN, SERVICES, WORKFLOWS, append, releasing_job, event, every_job, permissions, pushing_job, registry, started_by, template, whole_run

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
IMAGES = {"list", "images", "release"}
# What a push changes that on another branch has CI run something (CI-03, CI-17, CI-18, SPEC-10), and one that changes an image.
CHANGES = {"a document": "README.md", "the shared harness": "conftest.py", "the tests' own workflow": ".github/workflows/tests.yml", "a component": "src/broker/broker.py", "a requirement": ".github/spec/REQUIREMENTS.md", "an image": OWN[SERVICES]}


def test_CI_57_CI_14_CI_24_a_push_to_the_default_branch_starts_the_workflow_of_the_images_alone():
    """CI-57: no Mermaid check and no auto-merge, by the push or by the end of the run that it starts."""
    assert started_by(event()) == {pushing_job().workflow}
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        if "workflow_run" in (on := triggers(code(file.read_text()))):
            assert "branches-ignore: [main]" in on["workflow_run"], f"CI-57: {file.name} runs once the images' run has finished: {on['workflow_run']}"


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/heads/main/x", "refs/heads/an-agent/20260101-x", "refs/tags/v1"])
def test_CI_14_a_push_elsewhere_starts_the_tests_and_the_mermaid_check(ref):
    """CI-03, CI-14: another branch, one whose name begins with the default one's too."""
    assert started_by(event(ref=ref)) == {"tests.yml", "mermaid.yml"}


@pytest.mark.parametrize("finished", [[], None], ids=["GitHub says which runs finished", "it does not"])
@pytest.mark.parametrize("what", CHANGES)
def test_CI_57_CI_06_it_runs_the_images_and_the_release_and_no_test_or_check_whatever_it_changes(registry, what, finished):
    """CI-57: no unit, integration or acceptance test, no lint, trace, architecture or model check; each image has its turn; and no failed lookup of the finished runs (CI-06 is of other branches) holds them back."""
    registry.push(append(CHANGES[what]))
    done = whole_run(registry, event(sha=registry.commit), finished)
    assert not done.changes.failed, f"CI-57: {done.changes.said}"
    assert done.ran == IMAGES, f"CI-57: a push to the default branch that changes {what} runs {sorted(done.ran)}"
    assert json.loads(done.changes.outputs["images"]) == list(EVERY), f"CI-57, CI-46: {done.changes.outputs}"


def test_CI_57_CI_56_the_release_comes_after_the_images_and_not_where_one_of_them_fails(registry):
    """CI-49, CI-56."""
    done = whole_run(registry, event(sha=registry.commit), finished=[], ends={"images": "failure"})
    assert "images" in done.ran and "release" not in done.ran and pushing_job().key in releasing_job().needs, f"CI-57, CI-56: {done.results}"


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/heads/main/x", "refs/tags/main"])
@pytest.mark.parametrize("what", ["the shared harness", "a component"])
def test_CI_03_CI_13_CI_17_CI_52_a_push_elsewhere_runs_its_unit_tests_and_the_checks_and_no_image(registry, ref, what):
    """CI-03, CI-17, CI-13, CI-52, CI-36."""
    before = registry.commit
    registry.push(append(CHANGES[what]))
    done = whole_run(registry, event(ref=ref, sha=registry.commit), finished=[(before, "success")])
    assert not done.changes.failed, done.changes.said
    assert done.ran == {"changes", "unit", "lint", "architecture"}, f"a push to {ref} that changes {what} runs {sorted(done.ran)}"
    folders = set(done.changes.outputs["unit"].split())
    assert (folders == {"src/broker/tests/unit"}) if what == "a component" else ({"src/broker/tests/unit", "src/common/tests/unit"} < folders), folders


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/heads/main/x", "refs/tags/main"])
def test_CI_23_a_push_elsewhere_that_changes_a_requirement_runs_the_trace_check(registry, ref):
    """CI-23, SPEC-10, CI-52; CI-13: and no lint."""
    before = registry.commit
    registry.push(append(CHANGES["a requirement"]))
    done = whole_run(registry, event(ref=ref, sha=registry.commit), finished=[(before, "success")])
    assert done.ran == {"changes", "trace", "architecture", "spec"}, f"{done.results}\n{done.changes.said}"


def test_CI_06_a_failed_lookup_fails_the_run_of_a_push_elsewhere_and_no_test_runs(registry):
    done = whole_run(registry, event(ref="refs/heads/feature", sha=registry.commit))
    assert done.changes.failed and "CI-06" in done.changes.said and not {"unit", "tests", "spec"} & done.ran, f"CI-06: {done.results}"


def test_CI_38_CI_51_every_job_but_the_images_and_the_releases_only_reads():
    """CI-38, CI-51: the jobs of both workflows, by their own permissions or else their workflow's, write nothing and are handed no secret, the call of tests.yml neither."""
    for name, key, lines in every_job():
        if name in ("deploy.yml", "tests.yml") and key not in (pushing_job().key, releasing_job().key):
            given = permissions(lines) or permissions(code((WORKFLOWS / name).read_text()).splitlines())
            assert isinstance(given, dict) and set(given.values()) == {"read"} and not re.search(r"\bsecrets\b", "\n".join(lines)), f"CI-38: {name}: {key}: {given}"


def test_CI_32_CI_47_the_call_of_the_tests_gives_every_permission_that_their_jobs_ask_for():
    """CI-32, CI-47: a called workflow's job that asks for more than the calling job has keeps GitHub from starting any run of the calling one, a push's too."""
    [call] = [lines for name, _, lines in every_job() if name == "deploy.yml" and "uses" in mapping(lines)]
    given = permissions(call) or {}
    asked = [permissions(code((WORKFLOWS / "tests.yml").read_text()).splitlines()), *(permissions(lines) for name, _, lines in every_job() if name == "tests.yml")]
    assert all(given.get(what) == how for its in asked if its for what, how in its.items()), f"{given} of {asked}"


def test_CI_19_a_newer_push_cancels_the_older_ones_run_and_the_weekly_run_neither_it_nor_itself():
    """CI-19: of deploy.yml's runs, one group for each event kind; in the tests.yml that the weekly run calls, `github.workflow` is the calling one's name, and one group for both would have the run cancel itself."""
    def group(name, github):
        its = section(code((WORKFLOWS / name).read_text()).splitlines(), "concurrency")
        assert scalar(its, mapping(its)["cancel-in-progress"]) == "true", f"CI-19: {name}"
        return interpolate(scalar(its, mapping(its)["group"]), {"github": {**github, "workflow": "deploy"}})
    push, weekly = event(sha="a" * 40), event("schedule")
    assert group("deploy.yml", push) == group("deploy.yml", event(sha="b" * 40)), "CI-19"
    assert len({group("deploy.yml", push), group("deploy.yml", weekly), group("tests.yml", weekly)}) == 3, "CI-19"
