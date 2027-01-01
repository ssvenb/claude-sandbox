"""Acceptance tests of the archive of the host's part, which each release has on GitHub (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49; the root's, › Installation and running: what the host's part is; MIG-21): what `.github/archive.py` puts into it. When a release is made, and which: test_ci_release.py.
The archive has one folder, `claude-sandbox-X.Y.Z`, and in it the file `release` with that version. That the installers, run.sh and the broker have in it all that they need, is tried here on a host of stand-ins (tests/acceptance/installers.py)."""
import io
import os
import re
import subprocess
import sys
import tarfile

import pytest

from acceptance.stack_stub import template_version
from ci_registry import EVERY, ROOT, git, registry, template

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
VERSION = "0.1.7"


def unpacked(archive: bytes, version: str = VERSION) -> dict:
    """{path below the archive's one folder: (its member, what it holds)}."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        found = {m.name: (m, tar.extractfile(m).read() if m.isfile() else b"") for m in tar}
    top = f"claude-sandbox-{version}/"
    assert found and all(name.startswith(top) or name + "/" == top for name in found), f"CI-49: not all of it lies in {top}: {sorted(found)[:5]}"
    return {name.removeprefix(top): its for name, its in found.items()}


def made(root, folder, version: str = VERSION) -> bytes:
    """What `archive.py make` makes of the commit that `root` is checked out at."""
    file = folder / "made.tar.gz"
    done = subprocess.run([sys.executable, "-I", root / ".github/archive.py", "make", file, version], capture_output=True, text=True)
    assert done.returncode == 0, f"CI-49: {done.stderr}"
    return file.read_bytes()


# --- what it holds --------------------------------------------------------------------------------------------------------

def test_CI_49_the_archive_has_the_hosts_part_of_the_commit_and_the_version(registry, tmp_path):
    """CI-49: one folder named by the version, each file in it as the commit has it, with its mode; in `release` the version; the same bytes when it is made again; `archive.py list` names what is in it but `release`."""
    one = made(registry.root, tmp_path)
    files = unpacked(one)
    assert one == made(registry.root, tmp_path), "CI-49: another archive of the same commit and version"
    assert files.pop("release")[1] == f"{VERSION}\n".encode(), "CI-49: the file `release`"
    listed = {path: (mode, link) for mode, _, link, path in (re.fullmatch(r"(\d+) (\w+) (\d)\t(.*)", line).groups() for line in git(registry.root, "ls-files", "-s").splitlines())}
    for name, (member, data) in files.items():
        assert name in listed, f"CI-49: {name} is no file of the commit's"
        assert data == (b"" if member.issym() else (registry.root / name).read_bytes()) and member.issym() == (listed[name][0] == "120000"), f"CI-49: {name}"
        assert member.issym() or bool(member.mode & 0o111) == (listed[name][0] == "100755"), f"CI-49: {name}'s mode is {member.mode:o}"
    said = subprocess.run([sys.executable, "-I", ".github/archive.py", "list"], cwd=registry.root, capture_output=True, text=True, check=True).stdout.splitlines()
    assert sorted(said) == sorted(files), "CI-49"


@pytest.mark.parametrize("version", ["", "main", "0.1", "0.1.0.0", "../0.1.0"])
def test_CI_49_it_is_made_for_a_version_alone(registry, tmp_path, version):
    """CI-49: `<major>.<minor>.<bugfix>`."""
    done = subprocess.run([sys.executable, "-I", ".github/archive.py", "make", tmp_path / "a.tar.gz", version], cwd=registry.root, capture_output=True, text=True)
    assert done.returncode and not (tmp_path / "a.tar.gz").exists(), "CI-49"


def test_CI_49_it_has_what_the_host_needs_and_nothing_else_of_the_sandbox(registry, tmp_path):
    """CI-49 (REQUIREMENTS.md, "Installation and running"): the installers, run.sh with its driver, the broker with root's program and the template, the manifests of the drivers, the services and the plugins, and the Python environment's lock; no plugin's or agent's code, no service, no page, no recipe of an
    image, no test and no document, no list of images and not the repository's file VERSION, which says something else."""
    files = set(unpacked(made(registry.root, tmp_path)))
    code = {p.relative_to(registry.root).as_posix() for p in registry.root.rglob("*") if p.is_file() and ".git" not in p.relative_to(registry.root).parts}
    wanted = {"release", "install-host.sh", "install.sh", "run.sh", "drivers/cli/run.sh", "drivers/cli/main.py", "src/broker/broker.py", "src/broker/stack.py", "src/broker/compose.yml", "pyproject.toml", "uv.lock"}
    wanted |= {p for p in code if re.fullmatch(r"drivers/[^/]+/driver\.json|plugins/[^/]+/plugin\.json|src/services/[^/]+/service\.json", p)}
    assert wanted <= files, f"CI-49: it lacks {sorted(wanted - files)}"
    others = [p for p in files if re.match(r"(plugins|agents|drivers/(?!cli/)[^/]+)/.*(?<!plugin\.json)(?<!driver\.json)(?<!setup\.sh)$|web/|lab/|research/|\.github/|spec/|images\.json$|VERSION$", p) or re.search(r"(^|/)(tests|spec)/|README\.md$|Dockerfile$", p)]
    assert not others, f"CI-49: it has {sorted(others)[:10]}"


def test_MIG_21_CI_49_a_migration_script_is_in_it_while_there_is_one(registry, tmp_path):
    """MIG-21, MIG-27: `migrate-to-<version>.py` at the repository's root, executable, with what it imports; and the archive is made as ever where there is none."""
    for script in registry.root.glob("migrate-to-*.py"):
        script.unlink()
    registry.push()
    before = set(unpacked(made(registry.root, tmp_path)))

    def script(root):
        (root / "src/common/host/for_it.py").write_text("")
        (root / "migrate-to-9.9.py").write_text("#!/usr/bin/env python3\nfrom common.host import for_it  # noqa: F401\n")
        (root / "migrate-to-9.9.py").chmod(0o755)
    registry.push(script)
    after = unpacked(made(registry.root, tmp_path))
    assert set(after) - before == {"migrate-to-9.9.py", "src/common/host/for_it.py"} and after["migrate-to-9.9.py"][0].mode & 0o111, "MIG-21"


def test_CI_49_what_the_hosts_part_newly_needs_comes_into_it(registry, tmp_path):
    """CI-49: a module that a program of the host's part imports, one that this one imports, a script that an installer runs and a new driver's manifest are in the archive of the commit that brings them, with no change of CI; a module that nobody of the host's part imports is not."""
    def change(root):
        (root / "src/common/host/of_new.py").write_text("from common.host import beneath_new  # noqa: F401\n")
        (root / "src/common/host/beneath_new.py").write_text("")
        (root / "src/common/host/of_nobody.py").write_text("")
        (root / "src/broker/new.sh").write_text("#!/bin/sh\n")
        (root / "drivers/brand-new").mkdir()
        (root / "drivers/brand-new/driver.json").write_text("{}")
        broker, installer = root / "src/broker/broker.py", root / "install-host.sh"
        broker.write_text(broker.read_text() + "\n\ndef _new():\n    from common.host import of_new  # noqa: F401\n")
        installer.write_text(installer.read_text() + '\nsh "$here/src/broker/new.sh"\n')
    files = unpacked(made(registry.root, tmp_path))
    new = {"src/common/host/of_new.py", "src/common/host/beneath_new.py", "src/broker/new.sh", "drivers/brand-new/driver.json"}
    assert not new & set(files)
    registry.push(change)
    assert set(unpacked(made(registry.root, tmp_path))) - set(files) == new, "CI-49"


@pytest.fixture
def host_of_it(host, registry, tmp_path):
    """A host of stand-ins with nothing of the sandbox's but the folder that the archive of this repository unpacks to: `.root_`, with the Python environment that install.sh would make (.venv)."""
    folder = tmp_path / "downloaded"
    folder.mkdir()
    with tarfile.open(fileobj=io.BytesIO(made(registry.root, tmp_path))) as tar:
        tar.extractall(folder, filter="data")
    [host.root_] = folder.iterdir()
    (host.root_ / ".venv").symlink_to(ROOT / ".venv")
    return host


def test_CI_49_the_installers_and_run_sh_run_out_of_it_alone(host_of_it):
    """CI-49: with nothing of the repository's beside it: install-host.sh, as root, writes the compose file, which names the images by the version's tag X.Y (STK-05); install.sh then builds no image and hands `stack.up` none (STK-28); run.sh says how it is used. None misses a file."""
    host = host_of_it
    host.root()
    first = host.install_host("--network-range", "10.231.0.0/16", root=host.root_)  # one that the machine this runs on is not in
    assert first.returncode == 0 and (host.compose / "compose.yml").is_file(), f"CI-49: {first.stdout[-1500:]}{first.stderr[-2500:]}"
    of = set(re.findall(r'image: "?(ghcr\.io/\S+?)"?$', (host.compose / "compose.yml").read_text(), re.M))
    assert {ref.rpartition("/")[2] for ref in of} == {f"{image}:0.1" for image in EVERY}, f"CI-49, STK-05: {sorted(of)}"
    host.session()
    host.stack.template = template_version(host.root_) or 1
    second = host.install(root=host.root_, env={})
    assert second.returncode == 0, f"CI-49: {second.stdout[-1500:]}{second.stderr[-2500:]}"
    [asked] = [a for a in host.stack.asked if a["op"] == "stack.up"]
    assert "images" not in asked["args"] and not host.stack.built, f"CI-49, STK-28: {asked['args']}, built: {host.stack.built}"
    used = subprocess.run([host.root_ / "run.sh", "--help"], cwd="/", capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(host.home)})
    assert used.returncode == 0 and "run.sh --import FILE" in used.stdout + used.stderr, f"CI-49: {used.stdout[-500:]}{used.stderr[-1500:]}"
    for done in (first, second, used):
        assert not re.search(r"No such file or directory|ModuleNotFoundError|Traceback", done.stdout + done.stderr), f"CI-49: {done.stdout[-1500:]}{done.stderr[-2500:]}"


@pytest.mark.parametrize("program", ["src/broker/broker.py", "src/broker/stack.py"])
def test_CI_49_roots_programs_find_all_they_import_in_it(host_of_it, program):
    """CI-49: each module that the broker and root's program import, wherever in their code, and that is the sandbox's own, is one of the archive's: loaded there with nothing of the repository's on the path."""
    script = """if True:
        import ast, importlib, sys
        from pathlib import Path
        root, program = Path(sys.argv[1]), Path(sys.argv[2])
        sys.path[:0] = [str(root / "src"), str(program.parent)]
        ours = {p.stem for p in program.parent.glob("*.py")} | {p.name for p in (root / "src").iterdir()}
        wanted = {n.module for n in ast.walk(ast.parse(program.read_text())) if isinstance(n, ast.ImportFrom) and n.module and not n.level} | {a.name for n in ast.walk(ast.parse(program.read_text())) if isinstance(n, ast.Import) for a in n.names}
        for name in sorted(w for w in wanted if w.split(".")[0] in ours) + [program.stem]:
            its = importlib.import_module(name)
            assert Path(its.__file__ or root).resolve().is_relative_to(root.resolve()), its
    """
    done = subprocess.run([sys.executable, "-I", "-c", script, host_of_it.root_, host_of_it.root_ / program], cwd="/", capture_output=True, text=True)
    assert done.returncode == 0, f"CI-49: {done.stderr[-2000:]}"
