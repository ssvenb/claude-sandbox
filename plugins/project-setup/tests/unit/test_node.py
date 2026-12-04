"""The image's two Nodes: the project's, which project-setup's install.sh builds in
(BUILD_NODE), and the sandbox's own, whose npm-installed commands sandbox-node-bins.sh puts on
PATH to run on it.

install.sh runs here as the build runs it, with no recipes or packages, installing into a temp
dir (PROJECT_NODE_DIR) from a stand-in for nodejs.org/dist on disk (NODE_DIST=file://…), so
nothing here needs root or the network; tests/e2e installs a real release.
"""
import hashlib
import io
import os
import subprocess
import tarfile
from pathlib import Path

import pytest
from support.harness import REPO

INSTALL = REPO / "plugins/project-setup/install.sh"
BINS = REPO / "src/orchestration/container/sandbox-node-bins.sh"


def release(dist: Path, folder: str, version: str, arch: str = "x64", corrupt: bool = False) -> None:
    """One release folder of a nodejs.org/dist lookalike: a tarball whose bin/node prints its
    version, and the SHASUMS256.txt listing it (beside a build for another arch)."""
    name = f"node-v{version}-linux-{arch}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path, body, mode in ((f"{name}/bin/node", f"#!/bin/sh\necho v{version}\n", 0o755),
                                 (f"{name}/lib/node_modules/npm/package.json", "{}\n", 0o644)):
            info = tarfile.TarInfo(path)
            info.size, info.mode = len(body), mode
            tar.addfile(info, io.BytesIO(body.encode()))
    data = buf.getvalue()
    (dist / folder).mkdir(parents=True)
    (dist / folder / f"{name}.tar.gz").write_bytes(data + (b"x" if corrupt else b""))
    digest = hashlib.sha256(data).hexdigest()
    (dist / folder / "SHASUMS256.txt").write_text(
        f"{'0' * 64}  node-v{version}-linux-s390x.tar.gz\n"
        f"{digest}  {name}.tar.xz\n"  # same name, other format: never picked
        f"{digest}  {name}.tar.gz\n")


def install(tmp_path: Path, version: str, dest: str, arch: str = "x64"):
    """project-setup's install.sh with BUILD_NODE=version and nothing else to do."""
    env = {**os.environ, "NODE_DIST": f"file://{tmp_path / 'dist'}", "NODE_ARCH": arch,
           "BUILD_TOOLS": "", "BUILD_NODE": version, "PROJECT_NODE_DIR": dest}
    return subprocess.run(["sh", str(INSTALL)], env=env, capture_output=True, text=True)


@pytest.mark.parametrize("version, folder", [("22", "latest-v22.x"), ("22.13.0", "v22.13.0")])
def test_project_setup_node_takes_a_major_or_an_exact_release(tmp_path, version, folder):
    release(tmp_path / "dist", folder, "22.13.0")
    dest = tmp_path / "opt/node"
    done = install(tmp_path, version, str(dest))
    assert done.returncode == 0, done.stderr
    assert subprocess.run([dest / "bin/node"], capture_output=True, text=True).stdout == "v22.13.0\n"
    assert (dest / "lib/node_modules/npm/package.json").is_file()
    assert f"node v22.13.0 in {dest}" in done.stdout


def test_project_setup_node_replaces_what_the_directory_held(tmp_path):
    release(tmp_path / "dist", "latest-v24.x", "24.1.0")
    dest = tmp_path / "node"
    (dest / "bin").mkdir(parents=True)
    (dest / "bin/stale").write_text("")
    assert install(tmp_path, "24", str(dest)).returncode == 0
    assert sorted(p.name for p in (dest / "bin").iterdir()) == ["node"]


def test_project_setup_node_refuses_a_tarball_that_fails_its_checksum(tmp_path):
    release(tmp_path / "dist", "latest-v22.x", "22.13.0", corrupt=True)
    dest = tmp_path / "node"
    done = install(tmp_path, "22", str(dest))
    assert done.returncode != 0 and "does not match its checksum" in done.stderr
    assert not dest.exists()


def test_project_setup_node_says_when_a_release_has_no_build_for_the_machine(tmp_path):
    release(tmp_path / "dist", "latest-v22.x", "22.13.0")
    done = install(tmp_path, "22", str(tmp_path / "node"), arch="arm64")
    assert done.returncode != 0 and "has no build for linux-arm64" in done.stderr


def test_project_setup_node_says_when_there_is_no_such_release(tmp_path):
    (tmp_path / "dist").mkdir()
    done = install(tmp_path, "99", str(tmp_path / "node"))
    assert done.returncode != 0 and "no Node release 99" in done.stderr


@pytest.mark.parametrize("version", ["lts", "22.1", "v22", "22.1.0.1", "22..1", "../x", "22;id", "22\n1"])
def test_project_setup_node_takes_only_a_major_or_an_exact_release(tmp_path, version):
    done = install(tmp_path, version, str(tmp_path / "node"))
    assert done.returncode == 2 and "give a Node major (22) or an exact release" in done.stderr
    assert not (tmp_path / "node").exists()


def test_project_setup_installs_no_node_unless_asked(tmp_path):
    done = install(tmp_path, "", str(tmp_path / "node"))
    assert done.returncode == 0, done.stderr
    assert not (tmp_path / "node").exists() and done.stdout == ""


# --- sandbox-node-bins.sh --------------------------------------------------------------------

def test_sandbox_node_bins_run_the_sandboxs_node_scripts_on_its_own_node(tmp_path):
    node_dir, bin_dir = tmp_path / "sandbox-node", tmp_path / "usr-local-bin"
    (node_dir / "bin").mkdir(parents=True)
    pkg = node_dir / "lib/node_modules/cli"
    pkg.mkdir(parents=True)
    # The sandbox's node prints what it was asked to run: proof the wrapper chose it.
    (node_dir / "bin/node").write_text('#!/bin/sh\necho "sandbox node: $*"\n')
    (pkg / "cli.js").write_text("#!/usr/bin/env node\nconsole.log('hi')\n")
    (pkg / "native").write_bytes(b"\x7fELF\x02\x01\x01")
    for name in ("npm", "npx", "corepack"):
        (node_dir / "bin" / name).write_text("#!/usr/bin/env node\n")
    os.symlink("../lib/node_modules/cli/cli.js", node_dir / "bin/agent")
    os.symlink("../lib/node_modules/cli/native", node_dir / "bin/tool")
    for f in (node_dir / "bin/node", pkg / "cli.js", pkg / "native"):
        f.chmod(0o755)

    done = subprocess.run(["sh", str(BINS), str(node_dir), str(bin_dir)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in bin_dir.iterdir()) == ["agent", "tool"]  # not Node's own
    # No node on PATH at all: the wrapper must not need one.
    ran = subprocess.run([bin_dir / "agent", "--version", "a b"], capture_output=True, text=True,
                         env={"PATH": "/usr/bin:/bin"})
    assert ran.stdout == f"sandbox node: {pkg / 'cli.js'} --version a b\n"
    assert os.readlink(bin_dir / "tool") == str(pkg / "native")

    # Run again (a rebuilt layer): replaced, not tripped over.
    assert subprocess.run(["sh", str(BINS), str(node_dir), str(bin_dir)]).returncode == 0


def test_project_setup_node_fails_the_build_on_a_tarball_that_does_not_unpack(tmp_path):
    """Checksum fine, contents not a tarball: tar's failure stops the build."""
    folder = tmp_path / "dist/latest-v22.x"
    folder.mkdir(parents=True)
    data = b"not a tarball"
    (folder / "node-v22.13.0-linux-x64.tar.gz").write_bytes(data)
    (folder / "SHASUMS256.txt").write_text(
        f"{hashlib.sha256(data).hexdigest()}  node-v22.13.0-linux-x64.tar.gz\n")
    done = install(tmp_path, "22", str(tmp_path / "node"))
    assert done.returncode != 0
    assert "node v" not in done.stdout


def test_project_setup_installs_by_the_dockerfiles_layers(tmp_path):
    """`tools` is the recipes alone and `extras` the Node and packages alone (#146: the heavy
    recipes get a layer of their own, which a project's own packages do not rebuild)."""
    release(tmp_path / "dist", "latest-v22.x", "22.13.0")
    dest = tmp_path / "opt/node"
    env = {**os.environ, "NODE_DIST": f"file://{tmp_path / 'dist'}", "NODE_ARCH": "x64",
           "BUILD_NODE": "22", "PROJECT_NODE_DIR": str(dest), "BUILD_TOOLS": "no-such-recipe"}

    def phase(*args):
        return subprocess.run(["sh", str(INSTALL), *args], env=env, capture_output=True, text=True)
    done = phase("tools")
    assert done.returncode == 1 and "Unknown build tool: no-such-recipe" in done.stderr
    env["BUILD_TOOLS"] = ""
    assert phase("tools").returncode == 0 and not dest.exists()  # no Node in the recipes' layer
    env["BUILD_TOOLS"] = "no-such-recipe"
    done = phase("extras")
    assert done.returncode == 0, done.stderr  # the recipes are not this layer's
    assert (dest / "bin/node").is_file()
    done = phase("everything")
    assert done.returncode == 2 and "no phase 'everything'" in done.stderr
