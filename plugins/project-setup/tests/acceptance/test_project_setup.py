"""Acceptance tests of REQUIREMENTS.md's Plugins › project-setup (PS-04, PS-05, PS-08, PS-10..PS-14):
its host stage on the project's configuration (what it refuses, warns of and hands the image build),
its agent stage (agent-init.sh) as the boot sources it, /workspace moved into the test's directory,
and its install.sh as the image build runs it, from a stand-in for nodejs.org/dist on disk
(NODE_DIST, NODE_ARCH) into a directory of the test's (PROJECT_NODE_DIR)."""
import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path

import pytest
from support.harness import REPO

SECTION = '.plugins["project-setup"]'
INSTALL = REPO / "plugins/project-setup/install.sh"


def configured(sb, **settings):
    sb.config({"plugins": {"project-setup": settings}})
    return sb.plugin("project-setup")


@pytest.fixture
def workspace(sb):
    ws = sb.tmp / "workspace"
    ws.mkdir()
    return ws


@pytest.fixture
def booted(sb, relocated, workspace):
    """`booted(commands)`: project-setup's agent stage with PROJECT_SETUP as its host stage hands it,
    then a line of the boot after it."""
    def run(commands):
        return relocated("project-setup", {"/workspace": workspace}, PROJECT_SETUP=json.dumps(commands),
                         after='echo "the boot goes on"')
    return run


# --- PS-04 -----------------------------------------------------------------------------------------

def test_PS_04_without_node_the_image_build_is_handed_no_node(sb):
    """PS-04: .node unset: the build gets no BUILD_NODE, and install.sh's project step with none puts
    no node, npm or npx anywhere."""
    run = configured(sb, setup=["make"]).ok()
    assert "BUILD_NODE" not in run.builds
    dest = sb.tmp / "opt-node"
    env = {**os.environ, "BUILD_TOOLS": "", "BUILD_NODE": "", "PROJECT_NODE_DIR": str(dest)}
    done = subprocess.run(["sh", str(INSTALL), "extras"], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert not dest.exists()


# --- PS-05 -----------------------------------------------------------------------------------------

def test_PS_05_npm_packages_without_node_stop_the_run_naming_node(sb):
    """PS-05: .npm lists a package, .node unset: the run stops, saying npm packages need .node."""
    run = configured(sb, npm=["pnpm@9"])
    run.dies(f"{SECTION}.npm")
    assert f"{SECTION}.node" in run.err, run.err


def test_PS_05_an_empty_npm_list_without_node_is_fine(sb):
    """PS-05: .npm an empty list (no packages), .node unset: the run goes on."""
    assert "BUILD_TOOLS_NPM" not in configured(sb, npm=[]).ok().builds


# --- PS-10 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("key, value", [
    ("node", 22), ("node", "lts"), ("node", "22.1"), ("node", "v22"), ("node", ""),
    ("tools", "ruff"), ("tools", ["nope"]), ("tools", [1]),
    ("apt", "ripgrep"), ("apt", ["two words"]), ("apt", ["a;b"]), ("apt", [""]),
    ("npm", ["$(id)"]), ("npm", [1]), ("pip", ["`id`"]), ("pip", ["a|b"]), ("pip", {"a": 1}),
    ("setup", "make"), ("setup", [["make"]]), ("setup", [1]),
])
def test_PS_10_a_malformed_setting_stops_the_run_naming_it(sb, key, value):
    """PS-10: .node not a major or exact release, .tools not a list of PS-06's recipes, .apt/.npm/.pip
    not a list of package names, .setup not a list of strings: the run stops, naming the setting."""
    settings = {key: value}
    if key == "npm":
        settings["node"] = "22"  # PS-05 aside
    configured(sb, **settings).dies(f"{SECTION}.{key}")


def test_PS_10_package_names_take_the_specifiers_punctuation(sb):
    """PS-10: a package name may hold letters, digits and @._+:/~^=<>*- : such names are taken."""
    run = configured(sb, node="22", apt=["lib-x_1.0+b"], npm=["@scope/pkg@^1.2", "./local~x"],
                     pip=["ruff==0.6.*", "a>=1<2", "git+https://x/y"]).ok()
    assert run.builds["BUILD_TOOLS_PIP"] == "ruff==0.6.* a>=1<2 git+https://x/y"


# --- PS-13 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("command", ["npm ci", "cd web && pnpm install", "npx vite build", "yarn", "node x.js", "corepack enable"])
def test_PS_13_a_node_command_without_node_is_warned_of_and_the_run_goes_on(sb, command):
    """PS-13: .node unset, a .setup command calls node, npm, npx, pnpm, yarn or corepack: a warning at
    the run's start naming .node, and the run goes on."""
    run = configured(sb, setup=[command]).ok()
    assert f"{SECTION}.node" in run.err, run.err
    assert run.env.get("PROJECT_SETUP") == json.dumps([command])


def test_PS_13_with_node_set_there_is_no_warning(sb):
    """PS-13: .node set: no warning."""
    assert ".node" not in configured(sb, node="22", setup=["npm ci"]).ok().err


# --- PS-08, PS-11, PS-12 ---------------------------------------------------------------------------

def test_PS_08_the_setup_commands_run_in_order_in_the_workspace(booted, workspace):
    """PS-08: the .setup commands run in /workspace, one after another in the order given."""
    run = booted(["pwd >>log", "echo two >>log", "echo three >>log"]).ok()
    assert (workspace / "log").read_text() == f"{workspace}\ntwo\nthree\n"
    assert run.out.splitlines()[-1] == "the boot goes on"


def test_PS_08_they_run_at_every_boot(booted, workspace):
    """PS-08: a second boot (a resumed run's) runs them again."""
    booted(["echo ran >>log"]).ok()
    booted(["echo ran >>log"]).ok()
    assert (workspace / "log").read_text() == "ran\nran\n"


def test_PS_11_a_failed_command_is_briefed_and_the_rest_and_the_boot_go_on(booted, workspace):
    """PS-11: a failing command: the next one runs, the boot goes on, and the briefing names each
    failed command with its exit status and each that succeeded."""
    run = booted(["echo one >>log", "exit 3", "echo two >>log"]).ok()
    assert (workspace / "log").read_text() == "one\ntwo\n"
    assert run.out.splitlines()[-1] == "the boot goes on"
    assert "`exit 3` (exit status 3)" in run.prompt, run.prompt
    assert "`echo one >>log`" in run.prompt and "`echo two >>log`" in run.prompt
    assert "were already run" not in run.prompt


def test_PS_12_all_succeeded_the_agent_is_told_not_to_repeat_them(booted):
    """PS-12: every command succeeded: the briefing says they ran at boot and are not to be repeated
    unless something is missing."""
    run = booted(["true", "echo hi >/dev/null"]).ok()
    assert "already run" in run.prompt and "do not repeat them unless something is missing" in run.prompt, run.prompt
    assert "failed" not in run.prompt.lower()


# --- PS-14 -----------------------------------------------------------------------------------------

def release(dist: Path, version: str, arch: str = "x64", corrupt: bool = False) -> None:
    """latest-v<major>.x of a nodejs.org/dist lookalike: a tarball for linux-<arch> and its SHASUMS256.txt."""
    name = f"node-v{version}-linux-{arch}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        body = f"#!/bin/sh\necho v{version}\n".encode()
        info = tarfile.TarInfo(f"{name}/bin/node")
        info.size, info.mode = len(body), 0o755
        tar.addfile(info, io.BytesIO(body))
    data = buf.getvalue()
    folder = dist / f"latest-v{version.split('.')[0]}.x"
    folder.mkdir(parents=True)
    (folder / f"{name}.tar.gz").write_bytes(data + (b"x" if corrupt else b""))
    (folder / "SHASUMS256.txt").write_text(f"{hashlib.sha256(data).hexdigest()}  {name}.tar.gz\n")


def build(tmp: Path, arch: str):
    env = {**os.environ, "NODE_DIST": f"file://{tmp / 'dist'}", "NODE_ARCH": arch, "BUILD_TOOLS": "",
           "BUILD_NODE": "22", "PROJECT_NODE_DIR": str(tmp / "node")}
    return subprocess.run(["sh", str(INSTALL)], env=env, capture_output=True, text=True)


def test_PS_14_a_release_with_no_build_for_the_architecture_fails_the_build(tmp_path):
    """PS-14: the release has no build for the image's architecture: the build fails, saying so."""
    release(tmp_path / "dist", "22.13.0", arch="x64")
    done = build(tmp_path, "arm64")
    assert done.returncode != 0
    assert "no build" in done.stderr and "arm64" in done.stderr, done.stderr
    assert not (tmp_path / "node").exists()


def test_PS_14_an_archive_that_does_not_match_its_checksum_fails_the_build(tmp_path):
    """PS-14: the archive does not match SHASUMS256.txt: the build fails, saying so."""
    release(tmp_path / "dist", "22.13.0", corrupt=True)
    done = build(tmp_path, "x64")
    assert done.returncode != 0
    assert "checksum" in done.stderr, done.stderr
    assert not (tmp_path / "node").exists()
