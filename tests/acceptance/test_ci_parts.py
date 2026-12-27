"""Issue #461, proposals 4 and 7 (no requirement changes): .github/ci.py's split of the Core and
Plugins jobs into parts, only the parts with tests to run started; faketime only where token-auth's
tests run; the image's layers cached per agent and day, with the agent's latest CLI. Proposals 2 and
5: the Unit, Core, Plugins and Across jobs' tests in four pytest-xdist workers (each job's XDIST,
which set empty runs them one after another), the image's and the model check's serial. Issue #510:
the Web job's pages in a browser in four workers too (-n 4 --dist loadfile), and since then its server's tests."""
import importlib.util
import json
import re
import subprocess
import sys

import pytest

from support.harness import REPO

SCRIPT = REPO / ".github/ci.py"
WORKFLOW = (REPO / ".github/workflows/tests.yml").read_text()
_spec = importlib.util.spec_from_file_location("ci", SCRIPT)
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)


def job_text(name):
    rest = WORKFLOW[WORKFLOW.index(f"\n  {name}:\n") + 1:]
    following = re.search(r"\n(  #.*\n)*  [a-z-]+:\n", rest)
    return rest[:following.start()] if following else rest


def tree(tmp_path, *files):
    for f in files:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("")
    return tmp_path


# --- the jobs split into parts --------------------------------------------------------------------

def test_the_core_parts_together_cover_their_roots_and_each_takes_its_own_components(tmp_path):
    root = tree(tmp_path, "src/broker/tests/acceptance/test_a.py", "src/broker/tests/integration/test_b.py",
                "src/services/tests/acceptance/test_d.py", "src/services/tests/acceptance/test_run_jobs.py", "src/services/tests/acceptance/test_prompts.py", "src/common/tests/acceptance/test_e.py", "src/interfaces/tests/acceptance/test_agents.py", "src/interfaces/tests/acceptance/test_run_plan.py", "drivers/orchestrator/tests/acceptance/test_c.py")
    driver, services, runs, prompts, backends, layers, plans = ci.PARTS["core"]
    assert ci.share("core", driver, [], root) == ["drivers/orchestrator/tests/acceptance"]
    for pushed in ([], ["src/services/tests/acceptance", "src/common/tests/acceptance"]):
        folder, *left_out = ci.share("core", services, pushed, root)
        assert folder == "src/services/tests/acceptance" and left_out == [f"--ignore={f}" for f in (runs["take"] + " " + prompts["take"]).split()]
        assert ci.share("core", runs, pushed, root) == ["src/services/tests/acceptance/test_run_jobs.py"]
        assert ci.share("core", prompts, pushed, root) == ["src/services/tests/acceptance/test_prompts.py"]
    assert ci.share("core", backends, [], root) == ["src/broker/tests/integration", "src/broker/tests/acceptance"]
    for pushed in ([], ["src/common/tests/acceptance", "src/interfaces/tests/acceptance"]):
        assert ci.share("core", layers, pushed, root) == ["src/common/tests/acceptance", "src/interfaces/tests/acceptance", *(f"--ignore={f}" for f in plans["take"].split())]
        assert ci.share("core", plans, pushed, root) == ["src/interfaces/tests/acceptance/test_run_plan.py"]
    assert ci.share("core", driver, ["src/broker/tests/acceptance"], root) == []


def test_the_part_of_a_runs_plan_takes_files_there_are():
    """One renamed would run with the other layers' tests again, whose length it would add to."""
    [plans] = [p for p in ci.PARTS["core"] if p["part"] == "a run's plan"]
    assert plans["take"].split() and all((REPO / file).is_file() for file in plans["take"].split()), plans


def test_the_services_parts_take_files_there_are_and_the_rest():
    """The parts of the services' tests: two name files, each there (one renamed would run in the rest, whose length it would add to), and none twice; the other's take is
    empty: all the rest."""
    parts = [p for p in ci.PARTS["core"] if p["components"] == "src/services"]
    named = " ".join(p["take"] for p in parts).split()
    assert len(parts) == 3 and len([p for p in parts if p["take"] == ""]) == 1 and len(set(named)) == len(named), parts
    for file in named:
        assert (REPO / file).is_file(), f"{file} is not there"


def test_every_component_of_the_core_job_is_in_one_of_its_parts_and_in_no_other():
    """Each src/<layer> there is and the orchestrator driver, the services' in three that share its tests out, the interfaces' and the common code's in two: a layer that comes next is named in no part until
    ci.py names it, and would run nowhere."""
    from pathlib import Path
    for component in ci.expand(ci.ROOTS["core"], REPO):
        taking = [p["part"] for p in ci.PARTS["core"] if component in ci.expand(p["components"].split(), Path(REPO))]
        assert len(taking) == {"src/services": 3, "src/interfaces": 2, "src/common": 2}.get(component, 1), f"{component} is in the parts {taking}"


def test_the_plugins_parts_run_each_test_once(tmp_path):
    root = tree(tmp_path, "plugins/token-auth/tests/acceptance/test_refresh.py",
                "plugins/token-auth/tests/acceptance/test_other.py", "plugins/upstream-proxy/tests/acceptance/test_p.py",
                "plugins/gcp-vm/tests/acceptance/test_lifetime.py", "plugins/gcp-vm/tests/acceptance/test_run.py", "agents/claude/tests/integration/test_i.py", "plugins/github/tests/acceptance/test_g.py",
                "plugins/vpn/tests/integration/test_v.py")
    got = {p["part"]: ci.share("plugins", p, [], root) for p in ci.PARTS["plugins"]}
    assert got == {
        "token-auth's refresh": ["plugins/token-auth/tests/acceptance/test_refresh.py"],
        "upstream-proxy": ["plugins/upstream-proxy/tests/acceptance"],
        "gcp-vm's VM lifetime": ["plugins/gcp-vm/tests/acceptance/test_lifetime.py"],
        "gcp-vm's broker": ["plugins/gcp-vm/tests/acceptance/test_run.py"],
        "the agents": ["agents/claude/tests/integration"],
        "github and dev-server": ["plugins/github/tests/acceptance"],
        "the rest": ["plugins/gcp-vm/tests/acceptance", "--ignore=plugins/gcp-vm/tests/acceptance/test_lifetime.py",
                     *(f"--ignore=plugins/gcp-vm/tests/acceptance/test_{name}.py" for name in ("broker", "run", "ssh", "tools", "zones")),
                     "plugins/token-auth/tests/acceptance", "--ignore=plugins/token-auth/tests/acceptance/test_refresh.py",
                     "plugins/vpn/tests/integration"],
    }


def test_a_part_with_no_tests_to_run_starts_no_job(tmp_path, monkeypatch):
    """Issue #461, proposal 7: the matrix holds only the parts with a share."""
    root = tree(tmp_path, "plugins/vpn/tests/acceptance/test_a.py")
    monkeypatch.chdir(root)
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "matrix", "plugins", "plugins/vpn/tests/acceptance"],
                         capture_output=True, text=True, check=True).stdout
    assert [p["part"] for p in json.loads(out)] == ["the rest"]
    for key in ("core", "plugins-agents", "cross"):
        assert f"needs.changes.outputs.{key.split('-')[0]}_parts != '[]'" in job_text(key)


def test_faketime_is_installed_only_where_token_auths_and_the_sweeps_tests_run():
    assert WORKFLOW.count("install -y -qq faketime") == 2
    assert 'case " $* " in *" drivers/cli/tests/acceptance/test_sweep_runs.py "*) sudo apt-get update -qq && sudo apt-get install -y -qq faketime ;; esac' in job_text("cross")
    assert 'case " $* " in *" plugins/token-auth"*) sudo apt-get update -qq && sudo apt-get install -y -qq faketime ;; esac' in job_text("plugins-agents")


def test_the_image_is_built_with_its_layers_cached_per_agent_and_day_and_the_agents_latest_cli():
    """Issue #461, proposal 4."""
    image = job_text("image")
    assert "docker/build-push-action@" in image and "docker build " not in image
    for kind in ("cache-from", "cache-to"):
        assert f"{kind}: type=gha," in image and "scope=image-${{ matrix.agent }}-${{ steps.keys.outputs.day }}" in image
    assert "AGENT_VERSION=${{ steps.keys.outputs.version }}" in image and "npm view" in image


def _run_keys_step(tmp_path, npm_body):
    """Runs the image job's keys step as GitHub runs it (bash -e), with an `npm` stand-in."""
    import os
    import textwrap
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
    env = dict(os.environ, AGENT="claude", GITHUB_OUTPUT=str(out),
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

XDIST = "-n 4 --dist loadfile"
PARALLEL = ("unit", "core", "plugins-agents", "cross")


@pytest.mark.parametrize("job", PARALLEL)
def test_the_jobs_pytest_runs_in_four_workers_each_file_on_one(job):
    """Issue #461, proposal 2: pytest-xdist's flags, set once per job (its XDIST), on each pytest run: each file on one worker, but in a
    part of the core's, the plugins' or the tests across components' that ci.py says otherwise of (`dist`)."""
    text = job_text(job)
    dist = re.escape("${{ matrix.dist || 'loadfile' }}") if job in ("core", "plugins-agents", "cross") else "loadfile"
    assert re.search(rf"\n    env:\n(      #.*\n)*      XDIST: -n 4 --dist {dist}\n", text), "no job-level XDIST"
    runs = re.findall(r"uv run pytest [^;\n]*", text)
    assert runs and all(r.rstrip().endswith(" $XDIST") for r in runs), runs
    assert text.count("-n 4") == 1 and text.count("--dist") == 1, "the flags anywhere but XDIST"


def test_the_tests_on_a_real_docker_are_dealt_out_one_by_one_and_those_with_global_state_file_by_file():
    """The part of the ports and their backends, whose containers' waiting is in one file, and those of the services' prompts and a plugin's reach and of a run's plan, each of whose tests has services of its own; the services' other files keep their state each."""
    assert {p["part"]: p["dist"] for p in ci.PARTS["core"] if "dist" in p} == {"the ports and their backends": "load", "services' prompts and a plugin's reach": "load", "a run's plan": "load"}


@pytest.mark.parametrize("job", ("image", "spec"))
def test_the_image_and_model_check_jobs_stay_serial(job):
    """Issue #461, proposal 2: the image's and the model check's tests one after another."""
    text = job_text(job)
    assert "XDIST" not in text and "--dist" not in text and "xdist" not in text
    assert not re.search(r"pytest [^\n|;]*( -n |--numprocesses)", text)


def _step(text, name):
    rest = text[text.index(f"- name: {name}\n"):]
    following = re.search(r"\n      - ", rest[1:])
    return rest[:following.start() + 1] if following else rest


def test_the_web_jobs_pages_and_its_server_run_in_four_workers_by_file():
    """Issue #510 (lifting #461 proposal 2's serial Web jobs): the pages in a browser in four pytest-xdist workers, each file on one (test_dev_server.py's
    fixed ports on one worker) but in the parts that ci.py says otherwise of (`dist`), the slowest 25 shown; drivers/web's server tests, which took 584 s one after another, too."""
    text = job_text("web")
    for name, dist in (("The pages in a browser", re.escape("${{ matrix.dist || 'loadfile' }}")), ("The server", "loadfile")):
        runs = [line for line in _step(text, name).splitlines() if "uv run pytest" in line]
        assert len(runs) == 1 and re.search(rf"pytest [^\n|;]*-n 4 --dist {dist}", runs[0]), f"{name}: {runs}"
    assert "--durations=25" in _step(text, "The pages in a browser")
    assert text.count("-n 4") == 2 and text.count("--dist") == 2, "xdist anywhere but those two steps"


def _collected(*args) -> list[str]:
    done = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *args], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stdout[-2000:] + done.stderr[-2000:]
    return sorted(line for line in done.stdout.splitlines() if "::" in line)


def test_every_test_of_the_web_server_is_run_by_its_step_and_by_no_other():
    """The step's folders on a pull request (ci.py's), handed to one pytest whose four workers share them out: they hold each integration and acceptance test under
    drivers/web/tests, once; no part of another job takes drivers/web, and no file but one takes the port 8787, which workers side by side would meet on."""
    step = _step(job_text("web"), "The server")
    asked = re.search(r"ci\.py (folders [^)]*)\)", step)
    assert asked, step
    given = subprocess.run([sys.executable, "-I", str(SCRIPT), *asked[1].split()], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()
    ran, there = _collected(*given), _collected("drivers/web/tests", "--ignore=drivers/web/tests/unit")
    assert ran == there and len(set(ran)) == len(ran) > 0, f"not run, or twice: {sorted(set(there) ^ set(ran))[:10]}"
    assert not [p["part"] for p in ci.PARTS["core"] if "drivers/web" in ci.expand(p["components"].split(), REPO)]
    assert ci.job("drivers/web/tests/acceptance") == "server"
    on_it = [f.name for folder in given for f in (REPO / folder).glob("test_*.py") if re.search(r"\(?[\"', ]8787\)", f.read_text())]
    assert on_it == ["test_access.py"], f"on the fixed port 8787: {on_it}"


def _given(job: str, part: dict, *acceptance) -> list[str]:
    """What the step hands pytest for that part: ci.py's `share`, as the workflow asks it."""
    return subprocess.run([sys.executable, "-I", str(SCRIPT), "share", job, part["part"], *acceptance], cwd=REPO, capture_output=True, text=True, check=True).stdout.split()


@pytest.mark.parametrize("job, there", [("pages", ["web/tests/e2e"]), ("plugins", ["integration", "acceptance"]), ("cross", ["integration", "acceptance"])])
def test_every_test_of_a_job_in_parts_runs_in_one_part_and_in_no_other(job, there):
    """The pages' tests in a browser, the plugins' and agents' and those across components: pytest itself says which tests each part's share holds: together all of them, on a pull request, none twice; and on a push of their acceptance folders, all of these."""
    if job != "pages":
        there = ci.folders(there, ci.expand(ci.ROOTS[job], REPO), REPO)
    pushed = [f for f in there if f.endswith("/acceptance")] or ["web/tests/e2e/acceptance"]
    for what, acceptance, wanted in (("a pull request", [], there), ("a push", pushed, pushed)):
        ran = [test for part in ci.PARTS[job] if (share := _given(job, part, *acceptance)) for test in _collected(*share)]
        assert len(ran) == len(set(ran)), f"{what}: twice: {[t for t in set(ran) if ran.count(t) > 1][:5]}"
        assert set(ran) == set(_collected(*wanted)), f"{what}: not run, or not this job's: {sorted(set(ran) ^ set(_collected(*wanted)))[:10]}"


@pytest.mark.parametrize("job", ["pages", "plugins", "cross"])
def test_the_files_a_part_names_are_there(job):
    """One renamed would run with the rest, whose length it would add to."""
    for part in ci.PARTS[job]:
        for file in part["take"].split():
            assert (REPO / file).exists(), f"{part['part']}: {file} is not there"
    assert [p["part"] for p in ci.PARTS[job]][-1] and ci.PARTS[job][-1]["take"] == "", "the last part takes the rest"


def test_the_pages_dealt_out_test_by_test_take_no_fixed_port():
    """A part whose tests go to whichever worker is free (`dist`) holds no file on fixed ports (test_dev_server.py's 5173 and 8787), which two workers would meet on."""
    dealt = [f for p in ci.PARTS["pages"] if p.get("dist") for f in p["take"].split()]
    assert dealt, ci.PARTS["pages"]
    on_them = [f for f in dealt if re.search(r"(?<!\d)(5173|8787)(?!\d)", (REPO / f).read_text())]
    assert not on_them, on_them


def test_the_web_jobs_matrix_is_its_server_and_the_pages_parts_with_tests_to_run():
    """The expression the workflow makes the matrix with, its cases tried as GitHub's `format` and `fromJSON` make them of it: the server's part where its tests run, ci.py's parts of the pages where theirs do."""
    text = job_text("web")
    assert "fromJSON(format('[{0}{1}{2}]'," in text and "needs.changes.outputs.pages_parts" in text
    [server] = re.findall(r"""'(\{"part": "server", "server": true\})'""", text)
    pages = subprocess.run([sys.executable, "-I", str(SCRIPT), "matrix", "pages"], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()
    inner = pages.removeprefix("[").removesuffix("]")
    for with_server in (True, False):
        for with_pages in (True, False):
            made = json.loads("[" + (server if with_server else "") + (", " if with_server and with_pages else "") + (inner if with_pages else "") + "]")
            assert [p["part"] for p in made] == ["server"] * with_server + [p["part"] for p in ci.PARTS["pages"]] * with_pages


def _run_cross_step(tmp_path, xdist):
    """The Across components job's test step, as GitHub runs it (bash -e), with XDIST as given and a
    `uv` stand-in that prints the arguments it was given."""
    import os
    import textwrap
    text = job_text("cross")
    block = text[text.index("ACCEPTANCE: ${{ needs.changes.outputs.cross_acceptance }}"):]
    block = block[block.index("run: |\n") + len("run: |\n"):]
    lines = []
    for line in block.splitlines():
        if line.strip() and not line.startswith("          "):
            break
        lines.append(line)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "uv").write_text('#!/bin/sh\necho "$*"\n')
    (bin_dir / "uv").chmod(0o755)
    env = dict(os.environ, ACCEPTANCE="tests/acceptance", PART=ci.PARTS["cross"][0]["part"], XDIST=xdist, PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    done = subprocess.run(["bash", "-e", "-c", textwrap.dedent("\n".join(lines))], cwd=REPO, env=env,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


def test_a_jobs_xdist_set_empty_runs_its_tests_one_after_another(tmp_path):
    """Issue #461, proposal 2: the per-job switch: XDIST's flags reach pytest; XDIST empty, none do."""
    files = ci.PARTS["cross"][0]["take"].split()
    assert _run_cross_step(tmp_path, XDIST) == ["run", "pytest", "-q", "-rs", "--durations=60", *files, *XDIST.split()]
    assert _run_cross_step(tmp_path / "serial", "") == ["run", "pytest", "-q", "-rs", "--durations=60", *files]


SPREAD = {f"tests/acceptance/test_{name}.py" for name in ("stack_docker_restart", "stack_runs", "stack_runs_end", "stack_update")}


def test_a_file_whose_tests_share_a_host_is_one_workers_to_run_but_those_whose_every_test_is_worth_one():
    """The stack's tests bring up one host a file, for a minute and more: they are in parts of their own, which take no other test, and in those that deal them out file by file. But for SPREAD: the tests of these take half a minute and more each (an installation of Sysbox, a run brought up and
    ended, an update), so that a worker's own host is made up for by the tests that then run side by side; one worker alone would take 8 minutes and more."""
    on_a_host = {f"tests/acceptance/{f.name}" for f in (REPO / "tests/acceptance").glob("test_*.py") if re.search(r"^from acceptance import .*\bstack_host\b", f.read_text(), re.M)}
    taking = [(set(p["take"].split()), p.get("dist")) for p in ci.PARTS["cross"] if on_a_host & set(p["take"].split())]
    assert sorted(file for files, _ in taking for file in files) == sorted(on_a_host), "a part with a host's file has another's too, or a host's file is in none"
    assert {file for files, dist in taking if dist == "load" for file in files} == SPREAD <= on_a_host, taking
