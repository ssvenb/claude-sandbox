"""Issue #461, proposals 4 and 7 (no requirement changes): .github/ci.py's split of the Core and
Plugins jobs into parts, only the parts with tests to run started; faketime only where token-auth's
tests run; the image's layers cached per agent and day, with the agent's latest CLI."""
import importlib.util
import json
import re
import subprocess
import sys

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
                "drivers/orchestrator/tests/acceptance/test_c.py")
    driver, layers = ci.PARTS["core"]
    assert [p["components"] for p in ci.PARTS["core"]] == list(ci.ROOTS["core"])
    assert ci.share("core", driver, [], root) == ["drivers/orchestrator/tests/acceptance"]
    assert ci.share("core", layers, [], root) == ["src/broker/tests/integration", "src/broker/tests/acceptance"]
    assert ci.share("core", driver, ["src/broker/tests/acceptance"], root) == []


def test_the_plugins_parts_run_each_test_once(tmp_path):
    root = tree(tmp_path, "plugins/token-auth/tests/acceptance/test_refresh.py",
                "plugins/token-auth/tests/acceptance/test_other.py", "plugins/upstream-proxy/tests/acceptance/test_p.py",
                "plugins/gcp-vm/tests/acceptance/test_lifetime.py", "agents/claude/tests/integration/test_i.py")
    got = {p["part"]: ci.share("plugins", p, [], root) for p in ci.PARTS["plugins"]}
    assert got == {
        "token-auth's refresh": ["plugins/token-auth/tests/acceptance/test_refresh.py"],
        "upstream-proxy": ["plugins/upstream-proxy/tests/acceptance"],
        "gcp-vm's VM lifetime": ["plugins/gcp-vm/tests/acceptance/test_lifetime.py"],
        "the rest": ["plugins/gcp-vm/tests/acceptance", "--ignore=plugins/gcp-vm/tests/acceptance/test_lifetime.py",
                     "plugins/token-auth/tests/acceptance", "--ignore=plugins/token-auth/tests/acceptance/test_refresh.py",
                     "agents/claude/tests/integration"],
    }


def test_a_part_with_no_tests_to_run_starts_no_job(tmp_path, monkeypatch):
    """Issue #461, proposal 7: the matrix holds only the parts with a share."""
    root = tree(tmp_path, "plugins/github/tests/acceptance/test_a.py")
    monkeypatch.chdir(root)
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "matrix", "plugins", "plugins/github/tests/acceptance"],
                         capture_output=True, text=True, check=True).stdout
    assert [p["part"] for p in json.loads(out)] == ["the rest"]
    for key in ("core", "plugins-agents"):
        assert f"needs.changes.outputs.{key.split('-')[0]}_parts != '[]'" in job_text(key)


def test_faketime_is_installed_only_where_token_auths_tests_run():
    assert WORKFLOW.count("install -y -qq faketime") == 1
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
