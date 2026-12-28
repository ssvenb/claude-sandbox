"""web/scripts/plugin-deps.mjs, the plugins' web parts' own dependencies (WEB-289..WEB-291): run by
node on a plugins folder of the test's own, with a stand-in npm on the PATH that notes where it ran
and fails where a plugin's web part has a file `fail`."""
import json
import os
import shutil
import subprocess

import pytest
from support.harness import REPO

SCRIPT = REPO / "web/scripts/plugin-deps.mjs"
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="no node")

NPM = """#!/bin/sh
echo "$PWD $*" >>"$NPM_LOG"
[ ! -e fail ]
"""


@pytest.fixture
def run(tmp_path):
    """run(parts): the script on plugins/ made of `parts` ({plugin: {file: content}}, a dict's content
    written as JSON): (exit status, what it said, the directories npm ran in, with its arguments)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "npm").write_text(NPM)
    (bin_dir / "npm").chmod(0o755)
    log = tmp_path / "npm.log"

    def go(parts):
        root = tmp_path / "plugins"
        for name, files in parts.items():
            (root / name / "web").mkdir(parents=True)
            for file, content in files.items():
                (root / name / "web" / file).write_text(content if isinstance(content, str) else json.dumps(content))
        done = subprocess.run(["node", str(SCRIPT), str(root)], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "NPM_LOG": str(log)})
        ran = log.read_text().splitlines() if log.exists() else []
        return done.returncode, done.stdout + done.stderr, [line.replace(str(root) + "/", "") for line in ran]
    return go


LOCKED = {"package.json": {"dependencies": {"a-library": "1.0.0"}}, "package-lock.json": {}}


def test_each_web_part_with_a_package_json_is_installed_as_its_lock_pins_it_in_order(run):
    code, said, ran = run({"zeta": LOCKED, "alpha": LOCKED, "plain": {"index.tsx": ""}, "empty": {"package.json": {}}})
    assert code == 0, said
    assert ran == ["alpha/web ci --no-audit --no-fund --ignore-scripts", "zeta/web ci --no-audit --no-fund --ignore-scripts"]
    assert "plugin alpha: a-library" in said


def test_a_package_json_without_a_lock_file_stops_naming_the_plugin_and_its_packages(run):
    code, said, ran = run({"zz-deps": {"package.json": {"dependencies": {"diff": "^9.0.0"}}}})
    assert code == 1
    assert "plugin zz-deps" in said and "diff" in said and "package-lock.json" in said
    assert ran == []


def test_packages_that_cannot_be_installed_as_pinned_stop_naming_the_plugin_and_its_packages(run):
    code, said, ran = run({"a": {**LOCKED, "package.json": {"dependencies": {"zz-marker": "1.0.0"}}, "fail": ""}, "b": LOCKED})
    assert code == 1
    assert "plugin a" in said and "zz-marker" in said and "could not be installed" in said
    assert ran == ["a/web ci --no-audit --no-fund --ignore-scripts"]


def test_a_package_json_that_cannot_be_read_stops(run):
    code, said, _ = run({"bad": {"package.json": "{nope"}})
    assert code == 1 and "plugin bad" in said


def test_the_core_installs_them_after_its_own_packages():
    scripts = json.loads((REPO / "web/package.json").read_text())["scripts"]
    assert scripts["postinstall"] == "node scripts/plugin-deps.mjs"
