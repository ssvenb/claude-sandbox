"""How CI shares the tests out (.github/ci.py, the `ci.json` beside a component's acceptance tests; CI-05, CI-58, issues #461 and #510):
parts side by side, each test of the repository in one and in no other, only the parts with tests to run started; four pytest-xdist workers, each file on
one of them but where a part says otherwise, the image's and the model check's tests one after another; the image's layers cached per agent and day,
with the agent's latest CLI."""
import json
import os
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from support.harness import REPO

from ci_tree import PAGES
import ci_tree
from test_ci_pull_request import jobs

SCRIPT = REPO / ".github/ci.py"
WORKFLOW = (REPO / ".github/workflows/tests.yml").read_text()
DEPENDENCIES = "pyproject.toml"  # what a pull request changes to run every test (CI-12)
AGENT = min(d.parent.name for d in (REPO / "agents").glob("*/agent.json"))


def job_text(name):
    return jobs(WORKFLOW)[name]


def asked(event: str, *paths, root: Path = REPO) -> dict:
    """What ci.py says that a push or a pull request changing these paths runs."""
    done = subprocess.run([sys.executable, "-I", str(SCRIPT), event], cwd=root, input="\n".join(paths), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines())


def parts(said: dict) -> list:
    return [part for job in ("tests", "pages") for part in json.loads(said[job])]


def splits() -> dict:
    """Each ci.json there is, by the folder it shares out."""
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "*/acceptance/ci.json"], cwd=REPO, capture_output=True, text=True, check=True).stdout
    return {Path(f).parents[1]: json.loads((REPO / f).read_text()) for f in listed.split() if (REPO / f).is_file()}


@pytest.fixture(scope="module")
def every():
    """The parts of a pull request that runs every test."""
    return parts(asked("pull", DEPENDENCIES))


# --- the parts ------------------------------------------------------------------------------------

PROGRAMS = sorted(p.relative_to(REPO).as_posix() for p in [*(REPO / ".github").glob("*.*"), *(REPO / ".github/workflows").iterdir()] if p.suffix in (".py", ".yml", ".yaml", ".sh"))


def names_there_are() -> dict:
    """{what names a plugin, an agent or a driver, a pattern: whom}: its path, its section of the settings and its name as a word, one that its manifest says is an ordinary word too only in quotes or beside `plugin`, `agent` or `driver`."""
    found = {}
    for kind in ("plugins", "agents", "drivers"):
        for manifest in sorted((REPO / kind).glob(f"*/{kind[:-1]}.json")):
            c, name, one = f"{kind}/{manifest.parent.name}", re.escape(manifest.parent.name), kind[:-1]
            found[rf"(?<![\w-]){kind}/{name}(?![\w-])|(?<![\w-]){kind}\.{name}(?![\w-])"] = c
            found[rf"([\"'`]){name}\1|(?<![\w-]){name}(?:'s)? {one}\b|\b{one} {name}(?![\w-])" if json.loads(manifest.read_text()).get("ordinaryWord") else rf"(?<![\w-]){name}(?![\w-])"] = c
    return found


@pytest.mark.parametrize("program", PROGRAMS)
def test_ci_58_no_workflow_or_program_of_ci_s_names_a_plugin_an_agent_or_a_driver(program):
    """CI-58: else it would have to be changed for a new one."""
    lines = (REPO / program).read_text().splitlines()
    named = [f"{program}:{n}: names {whom}: {line.strip()[:120]}" for n, line in enumerate(lines, 1) for pattern, whom in names_there_are().items() if re.search(pattern, line)]
    assert not named, "\n".join(named)


def test_ci_58_the_agents_that_the_image_is_built_for_are_those_there_are():
    """CI-58: read from the tree."""
    assert json.loads(asked("pull", DEPENDENCIES)["agents"]) == sorted(d.parent.name for d in (REPO / "agents").glob("*/agent.json"))


def test_a_new_plugin_agent_and_driver_have_their_tests_run_with_no_change_of_ci(tmp_path):
    """CI-58."""
    ci_tree.write(tmp_path)
    for kind, manifest in (("plugins", "plugin"), ("agents", "agent"), ("drivers", "driver")):
        for file, text in ((f"{manifest}.json", "{}"), ("x.py", ""), ("tests/unit/test_u.py", ""), ("tests/acceptance/test_a.py", "")):
            (tmp_path / kind / "brand-new" / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / kind / "brand-new" / file).write_text(text)
        said = asked("pull", f"{kind}/brand-new/x.py", root=tmp_path)
        assert said["unit"] == f"{kind}/brand-new/tests/unit" and [p["tests"] for p in parts(said)] == [f"{kind}/brand-new/tests/acceptance"], said


def _files(args) -> list:
    """The test files that a part's arguments give pytest."""
    given = [REPO / a for a in args if not a.startswith("--ignore=")]
    left_out = [REPO / a.removeprefix("--ignore=") for a in args if a.startswith("--ignore=")]
    found = [f for g in given for f in ([g] if g.is_file() else sorted(g.rglob("test_*.py")))]
    return [f.relative_to(REPO).as_posix() for f in found if not any(f == o or f.is_relative_to(o) for o in left_out)]


def _there() -> set:
    """The files of integration and acceptance tests that the repository tracks, but lab/'s, the model check's and the image's, which jobs of their own run."""
    listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO, capture_output=True, text=True, check=True).stdout.splitlines()
    real = r"|^tests/real/(.*/)?test_[^/]*\.py$"
    where = re.compile(r"(^|/)tests/(real/|e2e/)?(integration|acceptance)/(.*/)?test_[^/]*\.py$" + real)
    return {f for f in listed if where.search(f) and not f.startswith(("lab/", "spec/", "tests/e2e/")) and (REPO / f).is_file()}


def test_every_test_runs_in_one_part_and_in_no_other(every):
    """On a pull request that runs all: none is left out, none runs twice."""
    ran, wanted = [f for part in every for f in _files(part["tests"].split())], _there()
    assert len(ran) == len(set(ran)), f"twice: {[f for f in set(ran) if ran.count(f) > 1][:5]}"
    assert set(ran) == wanted, f"not run, or not to be: {sorted(set(ran) ^ wanted)[:10]}"
    assert all(_files(part["tests"].split()) for part in every), "a part with no test, for which pytest fails"
    assert len({part["part"] for part in every}) == len(every), "two parts of one name"


def test_ci_05_pytest_collects_every_test_of_ci_s_own_from_the_folders_it_is_given():
    """CI-05: pytest leaves a folder out whose name begins with a dot, as `.github` does, unless it is named: each file of CI's own tests, the unit tests and the others, has tests among those collected from what the jobs give it."""
    said = asked("pull", ".github/ci.py")
    given = [*said["unit"].split(), *(w for p in parts(said) for w in p["tests"].split())]
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *(w for w in given if not w.startswith("--ignore="))], cwd=REPO, capture_output=True, text=True)
    collected = {line.partition("::")[0] for line in done.stdout.splitlines() if "::" in line}
    assert done.returncode == 0 and collected == {p.relative_to(REPO).as_posix() for p in (REPO / ".github/tests").rglob("test_*.py")}, done.stdout[-1500:] + done.stderr[-1500:]


def test_the_files_a_part_takes_are_there_and_none_is_taken_twice():
    """One renamed would run with the rest, whose length it would add to."""
    assert splits()
    for base, its in splits().items():
        named = [t for p in its.get("parts", []) for t in p.get("take", [])]
        assert not [t for t in named if not (REPO / base / t).exists()], f"{base}: not there"
        assert len(named) == len(set(named)) and sum("take" not in p for p in its.get("parts", [])) <= 1, base


def test_a_part_with_no_tests_to_run_starts_no_job(tmp_path):
    """Issue #461, proposal 7: the matrix holds only the parts with a share, and a matrix without parts starts no job."""
    ci_tree.write(tmp_path)
    slow = {"parts": [{"part": "slow", "take": ["acceptance/test_acceptance.py"]}, {"part": "none", "take": ["integration/test_gone.py"]}, {"part": "the rest"}]}
    (tmp_path / ci_tree.PLUGIN / "tests/acceptance/ci.json").write_text(json.dumps(slow))
    said = asked("pull", f"{ci_tree.PLUGIN}/x.py", root=tmp_path)
    assert [p["part"] for p in json.loads(said["tests"])] == [f"{ci_tree.PLUGIN}: slow", f"{ci_tree.PLUGIN}: the rest"] and said["pages"] == "[]"
    assert "if: needs.changes.outputs.tests != '[]'" in job_text("tests") and "if: needs.changes.outputs.pages != '[]'" in job_text(PAGES)


def test_what_a_component_s_tests_need_is_installed_for_its_parts_and_for_no_other(tmp_path):
    ci_tree.write(tmp_path)
    folder = tmp_path / ci_tree.PLUGIN / "tests/acceptance/ci.json"
    folder.write_text(json.dumps({"apt": "of-all", "token": True, "parts": [{"part": "slow", "take": ["acceptance"], "apt": "of-its-own"}]}))
    said = {p["part"]: (p["apt"], p["token"]) for p in parts(asked("pull", f"{ci_tree.PLUGIN}/x.py", f"{ci_tree.AGENT}/x.py", root=tmp_path))}
    assert said == {f"{ci_tree.PLUGIN}: slow": ("of-its-own of-all", True), "plugins: the rest": ("of-all", True), "agents: the rest": ("", False)}


def test_the_tests_that_need_the_pages_run_where_they_are_built(every):
    """Those that start a server from the checkout with its pages: in the job that installs the sandbox and builds them, and in no other."""
    needing = {str(base) for base, its in splits().items() if its.get("needs") == "pages"} | {
        f"{base}/{t}" for base, its in splits().items() for p in its.get("parts", []) if p.get("needs") == "pages" for t in p["take"]}
    assert needing
    said = asked("pull", DEPENDENCIES)
    given = {job: {f[:f.index(b) + len(b)] for p in json.loads(said[job]) for f in _files(p["tests"].split()) for b in needing if f.startswith(b + "/")} for job in ("tests", "pages")}
    assert given == {"tests": set(), "pages": needing}


# --- the image ----------------------------------------------------------------------------------------

def test_the_image_is_built_with_its_layers_cached_per_agent_and_day_and_the_agents_latest_cli():
    """Issue #461, proposal 4."""
    image = job_text("image")
    assert "docker/build-push-action@" in image and "docker build " not in image
    for kind in ("cache-from", "cache-to"):
        assert f"{kind}: type=gha," in image and "scope=image-${{ matrix.agent }}-${{ steps.keys.outputs.day }}" in image
    assert "AGENT_VERSION=${{ steps.keys.outputs.version }}" in image and "npm view" in image


def _run_keys_step(tmp_path, npm_body):
    """Runs the image job's keys step as GitHub runs it (bash -e), with an `npm` stand-in."""
    image = job_text("image")
    block = image[image.index("id: keys"):]
    block = block[block.index("run: |\n") + len("run: |\n"):]
    lines = []
    for line in block.splitlines():
        if line.strip() and not line.startswith("          "):
            break
        lines.append(line)
    script = textwrap.dedent("\n".join(lines))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    npm = bin_dir / "npm"
    npm.write_text("#!/bin/sh\n" + npm_body + "\n")
    npm.chmod(0o755)
    out = tmp_path / "github_output"
    env = dict(os.environ, AGENT=AGENT, GITHUB_OUTPUT=str(out),
               PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run(["bash", "-e", "-c", script], cwd=REPO, env=env,
                          capture_output=True, text=True)


def test_the_keys_step_fails_when_npm_view_fails(tmp_path):
    """Issue #461, proposal 4: no answer from the registry fails the job, not a stale cached CLI."""
    assert _run_keys_step(tmp_path, "exit 1").returncode != 0


def test_the_keys_step_fails_when_npm_view_prints_no_version(tmp_path):
    """Issue #461, proposal 4: an empty version from the registry fails the job."""
    assert _run_keys_step(tmp_path, "exit 0").returncode != 0


def test_the_keys_step_passes_the_registrys_version_on(tmp_path):
    """Issue #461, proposal 4: the registry's version becomes the cache's key."""
    r = _run_keys_step(tmp_path, "echo 9.9.9")
    assert r.returncode == 0, r.stderr
    assert "version=9.9.9" in (tmp_path / "github_output").read_text()


# --- the tests in parallel (issue #461, proposals 2 and 5) ------------------------------------------

@pytest.mark.parametrize("job, dist", [("unit", "loadfile"), ("tests", "${{ matrix.dist }}"), (PAGES, "${{ matrix.dist }}")])
def test_the_jobs_pytest_runs_in_four_workers_each_file_on_one(job, dist, every):
    """Issue #461, proposal 2: pytest-xdist's flags, set once per job (its XDIST), on its pytest run: each file on one worker, but in a part
    that says otherwise (`dist`)."""
    text = job_text(job)
    assert re.search(rf"\n    env:\n(      #.*\n)*      XDIST: -n 4 --dist {re.escape(dist)}\n", text), "no job-level XDIST"
    runs = re.findall(r"uv run pytest [^;\n#]*", text)
    assert runs and all(r.rstrip().endswith(" $XDIST") for r in runs), runs
    assert text.count("-n 4") == 1 and text.count("--dist") == 1, "the flags anywhere but XDIST"
    assert {p["dist"] for p in every} == {"load", "loadfile"}


@pytest.mark.parametrize("job", ("image", "spec"))
def test_the_image_and_model_check_jobs_stay_serial(job):
    """Issue #461, proposal 2: the image's and the model check's tests one after another."""
    text = job_text(job)
    assert "XDIST" not in text and "--dist" not in text and "xdist" not in text
    assert not re.search(r"pytest [^\n|;]*( -n |--numprocesses)", text)


def test_tests_side_by_side_take_no_fixed_port_of_one_another():
    """No two files of one part that needs the pages take the web UI's own port, 8787; and a part whose tests are dealt out one by one has no file on a fixed port,
    this or a development server's (5173)."""
    for part in json.loads(asked("pull", DEPENDENCIES)["pages"]):
        for port in (8787,) if part["dist"] != "load" else (5173, 8787):
            on_it = [f for f in _files(part["tests"].split()) if re.search(rf"(?<=[\"', (:]){port}(?=[)/\"'])", (REPO / f).read_text())]
            assert len(on_it) <= (part["dist"] != "load"), f"{part['part']}: on port {port}: {on_it}"


def _run_step(tmp_path, xdist, dist="load"):
    """The tests job's step that runs pytest, as GitHub runs it (bash -e), with XDIST as given and a `uv` stand-in that prints the arguments it was given."""
    text = job_text("tests")
    script = text[text.index("          TESTS: ${{ matrix.tests }}"):]
    script = textwrap.dedent(script[script.index("run: |\n") + len("run: |\n"):].split("\n  #")[0])
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "uv").write_text('#!/bin/sh\necho "$*"\n')
    (bin_dir / "uv").chmod(0o755)
    env = dict(os.environ, TESTS="a/test_x.py b --ignore=b/test_y.py", READS="", XDIST=xdist, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return subprocess.run(["bash", "-e", "-c", script], cwd=REPO, env=env, capture_output=True, text=True, check=True).stdout.split()


def test_a_jobs_xdist_set_empty_runs_its_tests_one_after_another(tmp_path):
    """Issue #461, proposal 2: the per-job switch: XDIST's flags reach pytest; XDIST empty, none do."""
    given = ["a/test_x.py", "b", "--ignore=b/test_y.py"]
    assert _run_step(tmp_path, "-n 4 --dist load") == ["run", "pytest", "-q", "-rs", "--durations=60", *given, "-n", "4", "--dist", "load"]
    assert _run_step(tmp_path / "serial", "") == ["run", "pytest", "-q", "-rs", "--durations=60", *given]


SPREAD = {*(f"tests/acceptance/test_{name}.py" for name in ("migration_cases", "migration_copy_cases")), *(f"tests/real/acceptance/stack/test_{name}.py" for name in ("stack", "stack_docker_restart", "stack_runs", "stack_runs_end", "stack_update"))}


def test_a_file_whose_tests_share_a_host_is_one_workers_to_run_but_those_whose_every_test_is_worth_one(every):
    """The stack's tests bring up one host a file, for a minute and more: they are in parts of their own, which take no other test, and in those that deal them out file by file. But for SPREAD: the tests of these take half a minute and more
    each (an update), or there are so many of them (test_stack.py), that a worker's own host is made up for by the tests that then run side by side; one worker alone would take 8 minutes and more."""
    on_a_host = {f.relative_to(REPO).as_posix() for f in (REPO / "tests").glob("**/acceptance/**/test_*.py") if re.search(r"^from acceptance import .*\bstack_host\b", f.read_text(), re.M)}
    taking = [(set(files), p["dist"]) for p in every if on_a_host & set(files := _files(p["tests"].split()))]
    assert sorted(file for files, _ in taking for file in files) == sorted(on_a_host), "a part with a host's file has another's too, or a host's file is in none"
    assert {file for files, dist in taking if dist == "load" for file in files} == SPREAD <= on_a_host, taking
