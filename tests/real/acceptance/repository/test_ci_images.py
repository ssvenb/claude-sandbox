"""Acceptance tests of the sandbox's images, one for each trust boundary, which CI pushes to GitHub's container registry (REQUIREMENTS.md, "Tests in CI": CI-32 to CI-37, CI-40 to CI-44, CI-46, STK-33, STK-39;
SECURITY.md, "Tests in CI": CI-38, CI-39), through the one job of tests.yml that may write packages, as GitHub runs it for each of them (ci_registry.py says how). The rules that hold for each are tried by one
of them, the services'; that each is taken by itself, by each. The web server's, a driver's own, and what it holds: test_ci_web_image.py; the weekly build: test_ci_weekly.py; the archive: test_ci_archive.py. The
last two tests are on a real Docker and a registry of their own on this machine."""
import json
import os
import re
import subprocess
import sys
from types import SimpleNamespace

import pytest

from acceptance import real_docker
from acceptance.test_ci_auto_merge import code, section
from acceptance.test_ci_pull_request import block, condition, env_of, interpolate, jobs, mapping, run_script, scalar, steps
from real.acceptance.repository.ci_registry import (ACTOR, DRIVERS, EVERY, IMAGE, LABEL, OF_ITS_COMPONENTS, OWN, OWNER, RUNS, SERVICES, SHARED, SOURCE, TOKEN, WORKFLOWS, Real, append, archiving_job, digest, event, every_job, installs,
                                                    permissions, planted, pushing_job, recipe_of, registry, starts, template)

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
OF_THE_SANDBOX = (SERVICES, RUNS, DRIVERS)


# --- what is built and pushed -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("image", OF_THE_SANDBOX)
def test_CI_32_STK_39_STK_40_each_image_is_built_from_the_pushed_commit_as_install_sh_builds_it_in_a_clone_and_pushed_under_the_commit(registry, image):
    """CI-32, STK-39, CI-40, STK-40: install.sh's recipe, files, build args and labels, for linux/amd64, but for the certificate authorities of the host's, of which CI hands over none and which are no part of the digest, so
    that it is the image install.sh would take for its own; nothing it is built from names whoever builds it; the image names its commit."""
    done = registry.runs(image)
    [built] = done.builds
    at = f"{OWNER}/{image}"
    assert f"{at}:{registry.commit}" in registry.images, f"CI-32: in the registry are {list(registry.images)}\n{done.said}"
    assert registry.images[f"{at}:{registry.commit}"]["of"] == registry.commit, "CI-32, LOG-20: the image names another commit as the one it was built from"
    assert built["options"]["--platform"] == ["linux/amd64"] and built["options"]["--tag"] == [f"{at}:{registry.commit}"], built["options"]
    its = installs(registry.root, image)
    files = {path: "link" if x[0] == "link" else x[:2] for path, x in built["files"].items()}
    differ = sorted(p for p in {*files, *its["files"]} if files.get(p) != its["files"].get(p) and not p.startswith("certificates/"))
    assert not differ, f"CI-32: other files than install.sh's: {differ[:10]}"
    assert built["args"] == its["args"] and built["labels"] == its["labels"], f"CI-32, CI-40: {built['args']}, {built['labels']}, install.sh's: {its['args']}, {its['labels']}"
    assert re.fullmatch(r"[0-9a-f]{64}", built["labels"].get(LABEL, "")), f"CI-40: {built['labels']}"
    own = [word for word in (os.path.expanduser("~"), str(registry.root), str(registry.home)) if word in json.dumps([built["args"], built["labels"]])]
    assert not own, f"STK-40: the build is told of this machine: {own}"


def test_CI_37_CI_46_the_job_runs_for_each_image_and_for_no_other(registry):
    """CI-37, CI-46, CMP-14: the three of STK-38 and each of a driver's own whose manifest names a recipe, read from the manifests; none for an image that a manifest names in another registry; one that fails ends no other's run."""
    assert legs(registry) == list(EVERY), f"CI-37: {legs(registry)}"

    def another(root):
        file = root / "drivers/orchestrator/driver.json"
        its = json.loads(file.read_text())
        its["containers"]["extra"] = {"image": "claude-sandbox-extra", "recipe": "extra/Dockerfile", "networks": ["services"]}
        file.write_text(json.dumps(its))
    registry.push(another)
    assert sorted(legs(registry)) == sorted([*EVERY, "claude-sandbox-extra"]), f"CI-37, CMP-14: {legs(registry)}"
    job = pushing_job()
    strategy = section(job.lines, "strategy")
    assert scalar(strategy, mapping(strategy)["fail-fast"]) == "false", "CI-46: one image's failure ends the others' runs"


def legs(registry) -> list:
    """The images of the pushing job's matrix, as the job `changes` hands them on for a push to the default branch."""
    matrix = section(section(pushing_job().lines, "strategy"), "matrix")
    said = units_of_a_push(registry)
    return json.loads(interpolate(changes().outputs["images"], said.context)) if "needs.changes.outputs.images" in scalar(matrix, mapping(matrix)["image"]) else re.findall(r"claude-sandbox-[\w-]+", scalar(matrix, mapping(matrix)["image"]))


# {what changes: (the change, the images that go)}
CHANGES = {"what each has": (append(SHARED), {SERVICES, RUNS, DRIVERS}), **{f"what {image} alone has": (append(OWN[image]), {image}) for image in EVERY}, "a document": (append("README.md"), set())}


@pytest.mark.parametrize("what", CHANGES)
def test_CI_46_CI_41_STK_38_a_push_that_changes_what_one_is_built_from_pushes_that_one_alone(registry, what):
    """CI-46, CI-40, CI-41, STK-38: each image by the digest of its own inputs, against what its own tag main names: those that have changed are built, pushed and `main` moved to them; the others neither."""
    for image in EVERY:
        registry.runs(image)
    before = registry.images
    change, go = CHANGES[what]
    commit = registry.push(change)
    pushed = {image for image in EVERY if registry.runs(image).pushed}
    moved = {image for image in EVERY if registry.images[f"{OWNER}/{image}:main"] != before[f"{OWNER}/{image}:main"]}
    assert (pushed, moved) == (go, go), f"CI-46: after a change of {what}, pushed: {sorted(pushed)}, moved: {sorted(moved)}, not {sorted(go)}"
    assert all(registry.images[f"{OWNER}/{image}:main"]["of"] == commit for image in go), "CI-33"


@pytest.mark.parametrize("fault", ["docker build .*{}:", "docker push .*{}:[0-9a-f]{{40}}$", "docker push .*{}:main$", "docker create .*{}:"], ids=["the build", "the push", "the move of the tag", "the look into it"])
def test_CI_46_CI_35_one_that_fails_fails_the_check_and_the_others_are_pushed(registry, fault):
    """CI-46, CI-35: all of STK-38's have changed, and building, looking into, pushing or moving one of them fails: its run of the job fails, its tag main is where it was; the others are pushed and their tags moved."""
    for image in OF_THE_SANDBOX:
        registry.runs(image)
    commit, before = registry.push(append(SHARED)), registry.images
    registry.fails([fault.format(RUNS), "it went wrong"])
    done = {image: registry.run(image) for image in OF_THE_SANDBOX}
    assert {image for image in done if done[image].failed} == {RUNS}, f"CI-35, CI-46: {[(i, d.failed) for i, d in done.items()]}"
    assert registry.images[f"{OWNER}/{RUNS}:main"] == before[f"{OWNER}/{RUNS}:main"], "CI-35: the tag main has moved"
    assert all(registry.images[f"{OWNER}/{image}:main"]["of"] == commit for image in (SERVICES, DRIVERS)), "CI-46: another was held back"


def test_CI_33_the_tag_main_moves_to_the_image_of_the_branchs_head(registry):
    registry.runs()
    first = registry.commit
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-33"
    second = registry.push(append(SOURCE))
    registry.runs()
    assert {ref: its["of"] for ref, its in registry.images.items()} == {f"{IMAGE}:{first}": first, f"{IMAGE}:{second}": second, f"{IMAGE}:main": second}, "CI-33"


def test_CI_33_the_tag_main_stays_where_the_branch_has_moved_on(registry):
    registry.runs()
    first, second = registry.commit, registry.push(append(SOURCE))
    registry.head_is("f" * 40)
    done = registry.runs()
    assert registry.images[f"{IMAGE}:{second}"]["of"] == second, done.said
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-33: the tag main is on the image of a commit that is not the branch's head any more"


# --- only where what it is built from has changed -------------------------------------------------------------------------

def test_CI_40_CI_41_nothing_is_built_or_pushed_for_a_commit_that_changes_nothing_the_image_is_built_from(registry):
    """CI-40: the digest is the same for two commits that differ in the commit alone, in a file at the root, in a test, or in a component's requirements or README (CMP-13); CI-41: then nothing is built, pushed or moved."""
    registry.runs()
    before = registry.images
    assert re.fullmatch(r"[0-9a-f]{64}", digest(registry, "main")), "CI-40"
    for change in (lambda root: None, append("README.md"), append("src/orchestration/tests/unit/test_stack.py"), *OF_ITS_COMPONENTS):
        registry.push(change)
        done = registry.runs()
        assert not done.builds and not done.pushed and registry.images == before, f"CI-41: {done.said}"


def a_package(root):
    """A Debian package more that a manifest names in `hostPackages`, which the runs' image has (STK-38)."""
    file = root / "plugins/ca-certs/plugin.json"
    manifest = json.loads(file.read_text())
    file.write_text(json.dumps({**manifest, "hostPackages": [*manifest.get("hostPackages", []), "tree"]}))


@pytest.mark.parametrize("change", [append(OWN[RUNS]), lambda root: (root / OWN[RUNS]).chmod((root / OWN[RUNS]).stat().st_mode ^ 0o111), lambda root: (root / "plugins/ca-certs/another.py").write_text(""), "the recipe", append("uv.lock"), a_package],
                         ids=["a file's content", "a file's mode", "a file more", "the recipe", "the Python environment", "a package of a manifest's"])
def test_CI_40_CI_41_the_digest_is_another_and_the_image_built_for_each_change_of_what_it_is_built_from(registry, change):
    """CI-40, CI-41. Of the runs' image, which alone has a manifest's `hostPackages`; its own code is SOURCE's place in this list."""
    registry.runs(RUNS)
    was = digest(registry, "main", RUNS)
    commit = registry.push(append(recipe_of(registry.root, RUNS)) if change == "the recipe" else change)
    done = registry.runs(RUNS)
    assert len(done.builds) == 1 and registry.images[f"{OWNER}/{RUNS}:main"]["of"] == commit, f"CI-41: {done.said}"
    assert digest(registry, "main", RUNS) != was, "CI-40"
    assert change is not a_package or re.search(r"\btree\b", json.dumps(done.builds[0]["args"]) + "".join(its[2] for its in done.builds[0]["files"].values() if its[0] != "link")), "STK-38: the package that a manifest names is not in the build"


def test_CI_41_a_change_whose_image_was_never_pushed_is_built_with_a_later_push_that_changes_none_of_it(registry):
    """CI-41: against the image the tag main names, whichever files the push itself changes: that of the push between failed."""
    registry.runs()
    registry.push(append(SOURCE))
    commit = registry.push(append("README.md"))
    done = registry.runs()
    assert len(done.builds) == 1 and registry.images[f"{IMAGE}:main"]["of"] == commit, done.said


@pytest.mark.parametrize("why", ["there is no tag main", "its image has no such label", "its image has no label", "the registry refuses", "the registry does not answer", "it is not signed in to"])
def test_CI_42_where_the_label_cannot_be_read_the_image_is_built_and_pushed(registry, why):
    """CI-42: the first run of all among them, whose package is not there."""
    registry.runs()
    images = registry.images
    if why == "there is no tag main":
        del images[f"{IMAGE}:main"]
    elif why in ("its image has no such label", "its image has no label"):
        images[f"{IMAGE}:main"]["config"]["Labels"] = {"another": "x"} if "such" in why else None
    elif why == "it is not signed in to":
        registry.fails(["docker login", "Error: 503"])
    else:
        registry.fails(["imagetools inspect", {"the registry refuses": "ERROR: 403 Forbidden", "the registry does not answer": "ERROR: dial tcp: i/o timeout"}[why]])
    registry.images = {ref: its for ref, its in images.items() if ref != f"{IMAGE}:{registry.commit}"}
    done = registry.run()
    assert len(done.builds) == 1, f"CI-42: {done.said}"
    if why == "it is not signed in to":  # nor is it to push: CI-35
        assert done.failed and registry.images[f"{IMAGE}:main"] == images[f"{IMAGE}:main"], done.said
    else:
        assert not done.failed and {f"{IMAGE}:{registry.commit}", f"{IMAGE}:main"} == set(registry.images), f"CI-42: {done.said}"


# --- what may not be passed on (CI-43, STK-33) -----------------------------------------------------------------------------

def licence(file, name, value):
    """The lock file's entry of that package under another licence: None, under none."""
    def change(root):
        lock = json.loads((root / file).read_text())
        entry = lock["packages"][f"node_modules/{name}"]
        assert not entry.get("dev"), "the check itself: the pages do not have it"
        entry.pop("license", None)
        entry.update({"license": value} if value else {})
        (root / file).write_text(json.dumps(lock))
    return change


def a_new_agent(root):
    (root / "agents/another").mkdir()
    (root / "agents/another/agent.json").write_text(json.dumps({"name": "another", "npmPackage": "@another/cli", "signedIn": ["anothers-cli", "status"]}))


# The last two are of an image that has web pages, which today's has not: the look then goes by the pages' lock files.
# {what: (what a look finds besides, a change of the checkout's, what the check names)}
FORBIDDEN = {"an agent's program on the PATH": ({"programs": {"claude": "/usr/local/bin/claude"}}, None, "claude"), "an agent's npm package": ({"npm": ["react", "@anthropic-ai/claude-code"]}, None, "@anthropic-ai/claude-code"),
             "another agent's, whose manifest is new": ({"npm": ["@another/cli"]}, a_new_agent, "@another/cli"),
             "a Debian package of non-free": ({"debian": [["git", "vcs"], ["unrar", "non-free/utils"]]}, None, "unrar"), "one of contrib": ({"debian": [["ttf-x", "contrib/fonts"]]}, None, "ttf-x"), "one of non-free-firmware": ({"debian": [["fw", "non-free-firmware/kernel"]]}, None, "fw"),
             "a Python package under another licence": ({"python": {"fastapi": "MIT", "closed": "Proprietary"}}, None, "closed"), "one under none": ({"python": {"bare": ""}}, None, "bare"), "one of whose two licences one is not in the list": ({"python": {"both": "MIT AND SSPL-1.0"}}, None, "both"),
             "a program that nobody has listed": ({"others": ["/usr/sbin/policy-rc.d", "/usr/local/bin/stranger"]}, None, "/usr/local/bin/stranger"),
             "a package of the pages under another licence": ({"pages": True}, licence("web/package-lock.json", "react", "UNLICENSED"), "react"), "a plugin's package of the pages under none": ({"pages": True}, licence("plugins/mermaid/web/package-lock.json", "mermaid", None), "mermaid")}


@pytest.mark.parametrize("what", FORBIDDEN)
def test_CI_43_STK_33_an_image_that_holds_what_may_not_be_passed_on_is_not_pushed(registry, what):
    """CI-43: the built image is looked at before anything is pushed: the job fails, naming what it found; no image is pushed, and the tag main is on the one of before."""
    registry.runs()
    before = registry.images
    inside, change, named = FORBIDDEN[what]
    registry.push(append(SOURCE))
    registry.push(change or (lambda root: None))
    registry.holds(**inside)
    done = registry.run()
    assert done.failed and len(done.builds) == 1, f"CI-43: the check does not fail: {done.said}"
    assert not done.pushed and registry.images == before, f"CI-43: pushed all the same: {done.pushed}"
    assert re.search(rf"(?<![\w/@-]){re.escape(named)}(?![\w/-])", done.said.split("Error")[0] if "Traceback" in done.said else done.said) and "Traceback" not in done.said, f"CI-43: {named} is not named: {done.said}"


def test_CI_43_every_thing_found_is_named_at_once_and_what_is_allowed_is_not(registry):
    """CI-43 ("naming each thing it found"): several things that may not be passed on: each is named; no package that may be is; a licence that lets one choose counts where one of the two is in the list."""
    registry.holds(npm=["@anthropic-ai/claude-code"], debian=[["git", "vcs"], ["unrar", "non-free/utils"]], python={"closed": "Proprietary", "fastapi": "MIT", "either": "GPL-3.0-only OR MIT"})
    done = registry.run()
    assert done.failed and not done.pushed and all(name in done.said for name in ("@anthropic-ai/claude-code", "unrar", "closed")), f"CI-43: {done.said}"
    assert not re.search(r"\b(fastapi|either|git)\b,? (of|under)", done.said), f"CI-43: {done.said}"


def test_CI_43_the_image_looked_at_is_the_one_that_is_pushed(registry):
    """CI-43: the look is into the very image the job has built, after the build and before the first push."""
    done = registry.runs()
    order = [(c["argv"][0], c.get("looked")) for c in done.calls if c["argv"][0] in ("build", "create", "push")]
    assert [o[0] for o in order] == ["build", "create", "push", "push"] and order[1][1] == [f"{IMAGE}:{registry.commit}"], f"CI-43: {order}"


# --- every unit test before an image is pushed (CI-44) -----------------------------------------------------------------------

def changes() -> SimpleNamespace:
    """The job that says which tests a push runs: its step for the image, its outputs' expressions."""
    lines = jobs(code((WORKFLOWS / pushing_job().workflow).read_text()))["changes"].splitlines()[1:]
    found = [step for step in steps("\n".join(lines)) if "images.py" in run_script(step)]
    assert len(found) == 1, f"CI-44: the steps of the job `changes` that ask about the images: {len(found)}"
    out = block(lines, next(i for i, line in enumerate(lines) if line.strip() == "outputs:"))
    return SimpleNamespace(lines=lines, step=found[0], keys=mapping(found[0]), outputs={key: scalar(out, i) for key, i in mapping(out).items()})


def units_of_a_push(registry, github=None, pushed="src/broker/tests/unit") -> SimpleNamespace:
    """The unit folders that the job `changes` hands on for a push of the commit checked out that by itself runs `pushed`; `.calls` what its step asked docker for, `.failed` whether it failed."""
    its, github = changes(), github or event(sha=registry.commit)
    context = {"github": github, "needs": {}, "matrix": {}, "env": {}, "steps": {"push": {"outputs": {"unit": pushed, "vitest": ""}}}, "secrets": {"GITHUB_TOKEN": TOKEN}}
    assert condition(scalar(its.step, its.keys["if"]), context) is (github["event_name"] == "schedule" or github["event_name"] == "push" and github["ref"] == "refs/heads/main"), f"CI-44, CI-47: the step's condition, for {github['event_name']} {github['ref']}"
    (registry.here / "calls.jsonl").write_text("")
    done, output = None, registry.here / "output"
    output.write_text("")
    if condition(scalar(its.step, its.keys["if"]), context):
        env = {"LANG": "C.UTF-8", "HOME": str(registry.home), "PATH": f"{registry.bin}:{os.environ['PATH']}", "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": github["event_name"], "GITHUB_SHA": registry.commit, "GITHUB_REF_NAME": "main", "GITHUB_REPOSITORY": "An-Owner/r",
               "GITHUB_REPOSITORY_OWNER": "An-Owner", "GITHUB_ACTOR": ACTOR, "GITHUB_OUTPUT": str(output), **env_of(its.step, context)}
        done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(its.step), context)], cwd=registry.root, env=env, capture_output=True, text=True)
    context["steps"][scalar(its.step, its.keys["id"])] = {"outputs": dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)}
    return SimpleNamespace(unit=interpolate(its.outputs["unit"], context).split(), vitest=interpolate(its.outputs["vitest"], context).split(), failed=done is not None and done.returncode != 0, said=done.stdout + done.stderr if done else "", context=context,
                           calls=[json.loads(line) for line in (registry.here / "calls.jsonl").read_text().splitlines()])


def every_unit_folder(registry) -> tuple:
    said = dict(line.split("=", 1) for line in subprocess.run([sys.executable, "-I", ".github/ci.py", "units"], cwd=registry.root, capture_output=True, text=True, check=True).stdout.splitlines())
    return said["unit"].split(), said["vitest"].split()


@pytest.fixture
def pushed(registry):
    """The repository with the tests across components too, its images in the registry."""
    def tests(root):
        (root / "tests/unit").mkdir(parents=True)
        (root / "tests/unit/test_architecture.py").write_text("def test_it():\n    pass\n")
    registry.push(tests)
    for image in EVERY:
        registry.runs(image)
    return registry


@pytest.mark.parametrize("image", EVERY)
def test_CI_44_CI_46_a_push_one_of_whose_images_is_another_runs_every_unit_test(pushed, image):
    """CI-44, CI-46: what one image is built from is another than that of the image the tag main names, by an earlier push whose own run pushed none, and this push changes a document alone: every component's unit tests run, the pages' and those across components among them; nothing is built or pushed for the question."""
    pushed.push(append(OWN[image]))
    pushed.push(append("README.md"))
    done = units_of_a_push(pushed, pushed="tests/unit")
    units, vitest = every_unit_folder(pushed)
    assert {"tests/unit", "src/broker/tests/unit", "src/services/interface/tests/unit"} <= set(units) and all(any(u.startswith(kind) for u in units) for kind in ("plugins/", "agents/", "drivers/")) and vitest, f"the check itself: {units}, {vitest}"
    assert not done.failed and (done.unit, done.vitest) == (units, vitest), f"CI-44: the unit tests run are {done.unit}, {done.vitest}\n{done.said}"
    assert not [c["argv"] for c in done.calls if c["argv"][0] in ("build", "push", "tag", "create", "run")], "CI-44, CI-34: something is built or pushed before the tests"


def test_CI_44_CI_08_a_push_whose_images_are_the_same_runs_those_of_what_it_changes(pushed):
    """CI-08, CI-44: the images of the tags main are of the same digests: the push runs what it runs by itself."""
    pushed.push(append("README.md"))
    done = units_of_a_push(pushed)
    assert not done.failed and done.unit == ["src/broker/tests/unit"] and done.vitest == [], f"CI-08: {done.unit}, {done.vitest}\n{done.said}"


@pytest.mark.parametrize("why", ["there is no tag main", "the registry refuses", "it is not signed in to"])
def test_CI_44_CI_42_where_the_label_cannot_be_read_every_unit_test_runs(pushed, why):
    """CI-44, CI-42."""
    if why == "there is no tag main":
        pushed.images = {ref: its for ref, its in pushed.images.items() if not ref.startswith(f"{OWNER}/{DRIVERS}:")}  # of one of them (CI-46)
    else:
        pushed.fails({"the registry refuses": ["imagetools inspect", "ERROR: 403 Forbidden"], "it is not signed in to": ["docker login", "Error: 503"]}[why])
    done = units_of_a_push(pushed)
    assert not done.failed and (done.unit, done.vitest) == every_unit_folder(pushed), f"CI-44: {done.unit}\n{done.said}"


@pytest.mark.parametrize("github", [event("push", "refs/heads/feature"), event("pull_request", "refs/pull/1/merge"), event("push", "refs/tags/main")], ids=lambda g: f"{g['event_name']} {g['ref']}")
def test_CI_44_no_other_event_asks_the_registry(pushed, github):
    """CI-44 ("when the default branch is pushed to"), CI-36: another branch's push, a pull request's and a tag's run what they run by themselves; the registry is not asked."""
    pushed.push(append(SOURCE))
    done = units_of_a_push(pushed, {**github, "sha": pushed.commit})
    assert done.unit == ["src/broker/tests/unit"] and done.calls == [], f"CI-44: {done.unit}, {done.calls}"


def test_CI_44_CI_38_the_question_is_asked_with_a_token_that_only_reads(pushed):
    """CI-38, CI-44: the job that asks may read packages and write nothing; the token is on no command line and in no step but the one that asks; and the image waits for the unit tests (CI-34), which that job hands on."""
    given = permissions(changes().lines)
    assert isinstance(given, dict) and given.get("packages") == "read" and set(given.values()) == {"read"}, f"CI-38: {given}"
    pushed.push(append(SOURCE))
    assert not [c["argv"] for c in units_of_a_push(pushed).calls if TOKEN in " ".join(c["argv"])]
    assert {"changes", "unit"} <= set(pushing_job().needs)


# --- when --------------------------------------------------------------------------------------------------------------

def test_CI_34_nothing_is_pushed_unless_every_other_job_of_the_run_has_succeeded_or_was_skipped():
    """CI-34: the tests, the lint, trace and model checks are the other jobs of the run the push starts: the pushing job waits for each, and runs for no one's failure or cancellation (a job past its time is cancelled)."""
    job = pushing_job()
    others = set(jobs(job.text)) - {job.key, archiving_job().key}
    assert {"unit", "tests", "web", "installers", "image", "lint", "trace", "architecture", "spec", "changes"} <= others, f"CI-34: the tests and checks run in no job beside it: {others}"
    assert set(job.needs) == others, f"CI-34: it does not wait for {others - set(job.needs)}"
    assert starts() and starts(results={key: "skipped" for key in ("unit", "tests", "web", "installers", "image", "spec")}), "CI-34: a job with nothing to test keeps the image back"
    for key in others:
        for result in ("failure", "cancelled"):
            assert not starts(results={key: result}), f"CI-34: the image is pushed though {key} ended as {result}"
    assert not starts(cancelled=True), "CI-19: it runs in a cancelled run"
    soft = [f"{name}: {key}" for name, key, lines in every_job() if name == job.workflow and any("continue-on-error" in line for line in lines)]
    assert not soft, f"CI-34: a failure of these does not show: {soft}"


@pytest.mark.parametrize("fault", ["docker build", "docker push .*:[0-9a-f]{40}$", "docker push .*:main$", "docker tag", "^gh "],
                         ids=["the build", "the push", "the move of the tag", "the tag", "the question for the branch's head"])
def test_CI_35_a_build_a_push_or_a_move_that_fails_fails_the_run_and_leaves_the_tag_main(registry, fault):
    registry.runs()
    first, _ = registry.commit, registry.push(append(SOURCE))
    registry.fails([fault, "it went wrong"])
    done = registry.run()
    assert done.failed, f"CI-35: the job passed: {done.said}"
    assert registry.images[f"{IMAGE}:main"]["of"] == first, "CI-35"
    if fault == "docker build":
        assert not done.pushed, f"CI-35: pushed after a build that failed: {done.pushed}"


@pytest.mark.parametrize("github", [
    event("pull_request", "refs/pull/1/merge"), event("pull_request", "refs/heads/main"), event("pull_request_target"), event("push", "refs/heads/feature"), event("push", "refs/heads/main/x"),
    event("push", "refs/tags/main"), event("workflow_dispatch"), event("workflow_run"), event("merge_group"),
], ids=lambda g: f"{g['event_name']} {g['ref']}")
def test_CI_36_CI_47_only_a_push_to_the_default_branch_and_the_weekly_build_push_or_move_anything(github):
    assert starts(), "CI-32: a push to the default branch does not start it"
    assert starts(event("schedule")), "CI-47: the weekly run does not start it"
    assert not starts(github), "CI-36"
    assert not starts(github, job=archiving_job()), "CI-36, CI-51: an archive is made"


def test_CI_36_CI_37_nothing_else_in_ci_pushes_an_image(registry):
    """CI-36, CI-37: no other job names a registry or pushes; and the job itself pushes the image alone whose turn it is."""
    job = pushing_job()
    pushes = re.compile(r"docker push|push:\s*true|--push|imagetools create|ghcr\.io|docker/login-action|docker login|type=registry")
    found = [f"{name}: {key}: {line.strip()}" for name, key, lines in every_job() if (name, key) != (job.workflow, job.key) for line in lines if pushes.search(line)]
    assert not found, f"CI-36, CI-37: {found}"
    assert set(registry.runs().pushed) == {f"{IMAGE}:{registry.commit}", f"{IMAGE}:main"}, "CI-37"


# --- what it holds --------------------------------------------------------------------------------------------------------

def test_CI_38_no_other_job_may_write_packages_and_the_pushing_one_has_the_runs_own_token_alone(registry):
    """CI-38. A workflow without `permissions:` would have the repository's default ones, whatever these are."""
    job = pushing_job()
    assert [(name, key) for name, key, lines in every_job() if isinstance(p := permissions(lines), dict) and p.get("packages") == "write"] == [(job.workflow, job.key)], "CI-38: a job of another workflow may write packages"
    for file in sorted(WORKFLOWS.glob("*.y*ml")):
        given = permissions(code(file.read_text()).splitlines())
        assert given == "{}" or isinstance(given, dict) and given.get("packages", "none") != "write", f"CI-38: {file.name}'s jobs have the permissions {given}"
    assert not [(name, key) for name, key, lines in every_job() if permissions(lines) == "write-all"], "CI-38"
    assert permissions(job.lines) == {"contents": "read", "packages": "write"}
    assert "environment" not in job.keys and not re.search(r"\bsecrets\b", "\n".join([*job.lines, *section(job.text.splitlines(), "env")])), "CI-38: the job is handed a secret"
    for step in steps("\n".join(job.lines)):
        if "uses" in mapping(step):
            assert re.search(r"persist-credentials:\s*false\b", "\n".join(step)), "the checkout leaves the token in the repository's configuration"
    logins = [c["login"] for c in registry.runs().calls if "login" in c]
    assert logins and all(login == ["ghcr.io", ACTOR, TOKEN] for login in logins), "CI-38: the registry is signed in to otherwise than with the run's own token"


def test_CI_39_the_build_is_handed_no_token(registry):
    """CI-39: not in its command line, its environment, its context or its labels, nor a registry that its docker is signed in to; and no command line of the job's shows it."""
    done = registry.runs()
    [call] = [c for c in done.calls if "build" in c]
    assert TOKEN not in json.dumps(call), "CI-39: the build is handed the run's token"
    assert not [k for k in call["env"] if re.search("TOKEN|SECRET|PASSWORD", k)] and not call["signed_in"], "CI-39"
    assert not {"--secret", "--ssh"} & set(call["build"]["options"]), "CI-39"
    assert not [c["argv"] for c in done.calls if TOKEN in " ".join(c["argv"])] and TOKEN not in done.said
    assert not (registry.home / ".docker").exists(), "the token is left on the runner"


# --- a real one ----------------------------------------------------------------------------------------------------------

PLANTED = r"""
USER 0
RUN printf '#!/bin/sh\n' >/usr/local/bin/claude && cp /usr/bin/true /usr/local/bin/stranger && chmod 755 /usr/local/bin/claude \
 && mkdir -p /usr/lib/node_modules/@github/copilot /opt/venv/lib/python3.13/site-packages/closed-1.0.dist-info /tmp/d/DEBIAN \
 && printf 'Metadata-Version: 2.1\nName: closed\nVersion: 1.0\nLicense: Proprietary\n' >/opt/venv/lib/python3.13/site-packages/closed-1.0.dist-info/METADATA \
 && printf 'Package: planted\nVersion: 1\nArchitecture: all\nSection: non-free/misc\nMaintainer: x <x@x>\nDescription: x\n' >/tmp/d/DEBIAN/control && dpkg-deb --build /tmp/d /tmp/d.deb >/dev/null && dpkg --install /tmp/d.deb >/dev/null && rm -r /tmp/d /tmp/d.deb
"""


@pytest.mark.parametrize("image", [RUNS, DRIVERS])
def test_CI_43_STK_33_on_a_real_image_each_thing_that_is_planted_is_found_and_nothing_else(tmp_path, template, image):
    """CI-43, STK-33: the runs' image, which has the most of Debian's packages, and the drivers', which has Python packages that no other has (the services' passes the look in the test below), each by this checkout's recipe with one layer more, which plants an agent's program, an agent's npm package, a Debian package of non-free, a Python package under a licence that is not in the list and a program that nobody has listed: the job names the five and nothing else, so that all the image holds without them may be passed on; the registry has no image."""
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        registry.push(lambda root: planted(root, image, PLANTED))
        done = registry.run(image)
        assert done.failed and "push" not in registry.asked(), f"CI-43: {done.said[-3000:]}"
        found = done.said[done.said.index("CI-43"):].splitlines()[1:]
        named = [next((name for name in ("claude", "@github/copilot", "planted", "closed", "/usr/local/bin/stranger") if re.search(rf"(?<![\w/]){re.escape(name)}(?![\w/-])", line)), line) for line in found if line.startswith("   ")]
        assert sorted(set(named)) == sorted(["claude", "@github/copilot", "planted", "closed", "/usr/local/bin/stranger", *[n for n in named if "/usr/local/bin/claude" in n]]), f"CI-43: {found}"
    finally:
        registry.close()


def test_CI_32_CI_33_CI_39_CI_41_on_a_real_docker_and_registry(tmp_path, template):
    """The image built, pushed and found again for real: a first run, whose package is not there; what the image pulled from the registry is; a push that changes none of
    it; and one that does, whose commit is no longer the head."""
    real_docker.needed()
    registry = Real(tmp_path, template)
    try:
        registry.runs()
        first, tags = registry.commit, registry.tags()
        assert set(tags) == {first, "main"} and tags[first] == tags["main"], f"CI-32, CI-33: {tags}"
        image = f"{registry.at}/an-owner/claude-sandbox-services:{first}"
        manifest = registry.ask(f"/v2/an-owner/claude-sandbox-services/manifests/{first}")[1]
        assert "manifests" not in manifest, f"CI-32: for linux/amd64 alone, not a list: {manifest}"
        [is_] = json.loads(real_docker.docker("image", "inspect", image))
        assert (is_["Os"], is_["Architecture"]) == ("linux", "amd64") and re.fullmatch(r"[0-9a-f]{64}", is_["Config"]["Labels"][LABEL]), is_
        shown = json.dumps(is_) + real_docker.docker("history", "--no-trunc", image)
        assert TOKEN not in shown, "CI-39"
        said = real_docker.docker("run", "--rm", "--network", "none", "--user", "0", "--entrypoint", "sh", image, "-ec", f"""
            cat /opt/claude-sandbox.commit
            getent passwd sandbox | cut -d: -f1,3,4,6; getent passwd 1000 | cut -d: -f1,3,4,6; getent group 1000 | cut -d: -f3
            stat -c '%A' /home/sandbox
            sha256sum </etc/ssl/certs/ca-certificates.crt; update-ca-certificates --fresh >/dev/null 2>&1; sha256sum </etc/ssl/certs/ca-certificates.crt
            grep -rlsF '{TOKEN}' / --exclude-dir=proc --exclude-dir=sys --exclude-dir=dev || true
            echo end""").splitlines()
        entry = "sandbox:1000:1000:/home/sandbox"
        assert said[:4] == [first, entry, entry, "1000"] and said[4].endswith("x"), f"CI-32, STK-40: {said}"  # another uid passes through the home
        assert said[5] == said[6], "STK-39: it trusts other certificate authorities than Debian's"
        assert said[7:] == ["end"], f"CI-39: the token is in {said[7:-1]}"
        registry.asked()
        registry.push(append("README.md"))
        registry.runs()
        assert "build" not in (asked := registry.asked()) and "push" not in asked and registry.tags() == tags, f"CI-41: {asked}"
        second = registry.push(append(SOURCE))
        registry.head_is(first)
        registry.runs()
        now = registry.tags()
        assert set(now) == {first, second, "main"} and now["main"] == tags["main"] != now[second], f"CI-33, CI-41: {now}"
    finally:
        registry.close()
