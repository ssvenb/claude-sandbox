"""Acceptance tests of REQUIREMENTS.md's Web UI › Installation and launch: drivers/web/serve.sh, by which whoever develops the web UI starts a server of it from a checkout (WEB-343), run as a command with stand-ins on its PATH and asked by its exit status, its output and what it starts. How the web UI is installed, and its
sign-in: tests/real/acceptance/stack/test_web_options.py, test_web_options_sign_in.py, test_stack_web*.py."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the launcher runs as a user that is not root")

WEB = REPO / "drivers/web"
# What the script and the stand-ins run, besides what each test stands in: never uv of this machine.
TOOLS = ("bash", "sh", "env", "uname", "tr", "awk", "rm", "mkdir", "tar", "gzip", "ln", "cat", "dirname",
         "basename", "readlink", "realpath", "sha256sum", "shasum", "grep", "sed", "head", "tail", "cut",
         "mktemp", "mv", "cp", "find", "xargs", "sleep", "kill", "printf", "echo", "test", "[", "true",
         "false", "chmod", "ls", "sort", "wc", "touch", "id", "stat", "date", "tee", "pwd", "expr", "od")


def tools(where: Path) -> Path:
    """A directory of links to TOOLS, the PATH's last entry."""
    where.mkdir(parents=True, exist_ok=True)
    for name in TOOLS:
        found = shutil.which(name)
        if found and not (where / name).exists():
            (where / name).symlink_to(found)
    return where


def stub(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


def recorded(path: Path) -> list[list[str]]:
    """The argv a stand-in wrote (an argument a line), as the one call it records, if it ran."""
    return [path.read_text().splitlines()] if path.exists() else []


def checkout(tmp: Path, venv=True) -> Path:
    """A checkout with serve.sh and, where `venv`, a stand-in .venv/bin/python that records its argv."""
    shutil.copy(WEB / "serve.sh", tmp / "serve.sh")
    (tmp / "drivers/web").mkdir(parents=True)
    shutil.move(tmp / "serve.sh", tmp / "drivers/web/serve.sh")
    (tmp / "rec").mkdir()
    if venv:
        stub(tmp / ".venv/bin/python", 'printf "%s\\n" "$@" >"$REC/python"\n')
    return tmp


def serve_sh(root: Path, path: str, env=None):
    e = {**{k: v for k, v in os.environ.items() if not k.startswith("SANDBOX_")}, "PATH": path,
         "REC": str(root / "rec"), **(env or {})}
    return subprocess.run([str(root / "drivers/web/serve.sh"), "--port", "9999"], env=e, capture_output=True,
                          text=True, timeout=30, stdin=subprocess.DEVNULL)


@pytest.mark.parametrize("fails", [False, True], ids=["uv syncs", "uv fails"])
def test_WEB_08_serve_sh_syncs_the_uv_environment_first_and_stops_if_that_fails(tmp_path, fails):
    """WEB-08: uv installed: serve.sh first syncs the checkout's uv environment with its lock file
    (`uv sync --frozen` on the checkout), then starts the server; where that sync fails, it stops with
    status 1, the server not started."""
    root = checkout(tmp_path)
    bin_ = tmp_path / "bin"
    stub(bin_ / "uv", f'printf "%s\\n" "$@" >"$REC/uv"\nexit {1 if fails else 0}\n')
    done = serve_sh(root, f"{bin_}:{tools(tmp_path / 'tools')}")
    [uv] = recorded(root / "rec/uv")
    assert uv[0] == "sync" and "--frozen" in uv, uv
    assert Path(uv[uv.index("--project") + 1]).resolve() == root.resolve(), uv
    if fails:
        assert done.returncode == 1, (done.returncode, done.stderr)
        assert not (root / "rec/python").exists(), "the server started though the sync failed"
    else:
        assert done.returncode == 0, done.stderr
        [python] = recorded(root / "rec/python")
        assert python[0].endswith("drivers/web/main.py") and python[1:] == ["--port", "9999"], python


def test_WEB_245_no_uv_and_no_uv_environment_stops_naming_uv(tmp_path):
    """WEB-245: uv is not installed and the checkout has no uv environment: serve.sh stops with an
    error naming uv, status 1."""
    root = checkout(tmp_path, venv=False)
    done = serve_sh(root, str(tools(tmp_path / "tools")))
    assert done.returncode == 1, (done.returncode, done.stderr)
    assert "uv" in done.stderr, done.stderr
