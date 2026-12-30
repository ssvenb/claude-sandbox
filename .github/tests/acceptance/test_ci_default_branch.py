"""Acceptance tests of what a push to the default branch runs (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-57, and by it CI-03, CI-06, CI-10, CI-13, CI-14, CI-17, CI-18, CI-23, CI-24, CI-52 and SPEC-10): the images and then the archive, and nothing else.
Which workflows start, by their triggers; which jobs of tests.yml run, by a run of its job `changes` and every job's `needs` and `if:` as GitHub goes through them (ci_registry.py's whole_run()). What the two jobs do: test_ci_images.py and
test_ci_archive.py."""
import json
import re
from fnmatch import fnmatchcase

import pytest

from test_ci_auto_merge import code, section, triggers
from test_ci_pull_request import mapping, scalar
from ci_registry import EVERY, OWN, SERVICES, WORKFLOWS, append, archiving_job, event, permissions, pushing_job, registry, template, whole_run

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
IMAGES = {"changes", "images", "archive"}
# What a push changes that on another branch has CI run something (CI-03, CI-17, CI-18, SPEC-10), and one that changes an image.
CHANGES = {"a document": "README.md", "the shared harness": "conftest.py", "the tests' own workflow": ".github/workflows/tests.yml", "a component": "src/broker/broker.py", "a requirement": ".github/spec/REQUIREMENTS.md", "an image": OWN[SERVICES]}


def started_by_a_push(ref: str) -> set:
    """The workflows that GitHub starts for a push to this ref, by the filters of their `push:`."""
    kind, name = ("tags", ref.removeprefix("refs/tags/")) if ref.startswith("refs/tags/") else ("branches", ref.removeprefix("refs/heads/"))
    found = set()
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        text = code(file.read_text())
        if "push" not in triggers(text):
            continue
        on = section(section(text.splitlines(), "on"), "push")
        filters = {key: re.findall(r"[^\s\[\],\"']+", re.sub(r"\s#.*", "", scalar(on, i))) for key, i in mapping(on).items()}
        assert set(filters) <= {"branches", "branches-ignore", "tags", "tags-ignore"}, f"{file.name}: a filter this test does not know: {filters}"
        matches = {key: any(fnmatchcase(name, pattern) for pattern in patterns) for key, patterns in filters.items()}
        if kind in filters:
            runs = matches[kind]
        elif f"{kind}-ignore" in filters:
            runs = not matches[f"{kind}-ignore"]
        else:
            runs = not filters  # one for branches alone leaves every tag out, and the other way round
        found |= {file.name} if runs else set()
    return found


def test_CI_57_CI_14_CI_24_a_push_to_the_default_branch_starts_the_workflow_of_the_images_alone():
    """CI-57: no Mermaid check and no auto-merge, by the push or by the end of the run that it starts."""
    assert started_by_a_push("refs/heads/main") == {pushing_job().workflow}
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        if "workflow_run" in (on := triggers(code(file.read_text()))):
            assert "branches-ignore: [main]" in on["workflow_run"], f"CI-57: {file.name} runs once the images' run has finished: {on['workflow_run']}"


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/heads/main/x", "refs/heads/an-agent/20260101-x", "refs/tags/v1"])
def test_CI_14_a_push_elsewhere_starts_the_tests_and_the_mermaid_check(ref):
    """CI-03, CI-14: another branch, one whose name begins with the default one's too."""
    assert started_by_a_push(ref) == {"tests.yml", "mermaid.yml"}


@pytest.mark.parametrize("finished", [[], None], ids=["GitHub says which runs finished", "it does not"])
@pytest.mark.parametrize("what", CHANGES)
def test_CI_57_CI_06_it_runs_the_images_and_the_archive_and_no_test_or_check_whatever_it_changes(registry, what, finished):
    """CI-57: no unit, integration or acceptance test, no lint, trace, architecture or model check; each image has its turn; and no failed lookup of the finished runs (CI-06 is of other branches) holds them back."""
    registry.push(append(CHANGES[what]))
    done = whole_run(registry, event(sha=registry.commit), finished)
    assert not done.changes.failed, f"CI-57: {done.changes.said}"
    assert done.ran == IMAGES, f"CI-57: a push to the default branch that changes {what} runs {sorted(done.ran)}"
    assert json.loads(done.changes.outputs["images"]) == list(EVERY), f"CI-57, CI-46: {done.changes.outputs}"


def test_CI_57_CI_49_the_archive_comes_after_the_images_whichever_of_them_fails(registry):
    """CI-49, CI-56: also where an image's job has failed; the archive's own looks at what there is."""
    done = whole_run(registry, event(sha=registry.commit), finished=[], ends={"images": "failure"})
    assert {"images", "archive"} <= done.ran and pushing_job().key in archiving_job().needs, f"CI-57: {done.results}"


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


def test_CI_38_CI_51_the_job_before_the_images_only_reads():
    """CI-38, CI-51: the job that every event runs writes nothing and is handed no secret."""
    lines = re.search(r"(?m)^  changes:\n((?:(?:    .*)?\n)+)", code((WORKFLOWS / "tests.yml").read_text()))[1].splitlines()
    given = permissions(lines)
    assert isinstance(given, dict) and set(given.values()) == {"read"} and not re.search(r"\bsecrets\b", "\n".join(lines)), f"CI-38: {given}"
