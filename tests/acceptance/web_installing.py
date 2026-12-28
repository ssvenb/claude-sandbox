"""install.sh with this repository's own drivers and pages, for the tests of what it hands root's program of the web UI (test_web_options.py, test_web_options_sign_in.py), over the host of stand-ins (installers.py, stack_stub.py).

    own                     a fixture: the host with a user session, a broker and a stack, and a checkout of this repository's own drivers, code and pages' sources
    ok(done)                it ended with exit status 0
    handed(user)            the options of the one `stack.up` of the last run (STK-28); web(user) its `web`; flags(user) the texts in its `flags`, names and values, however it is laid out
    refused(user, *named, args=, **env)    install.sh stopped with exit status 1 and one message that names all of `named`, having asked for no change of the stack: the message
    built(user, image)      of each build of that image in the last run, what the stub noted (stack_stub.py's `.built`)
    said_of(done, flag, value)    the lines that speak of a flag, and of its value where one is given"""
from __future__ import annotations

import re
import shutil

import pytest

from support.harness import REPO

from acceptance.stack_stub import _tagged, template_version, texts

UNNEEDED = {"tests", "__pycache__", "node_modules", "dist"}
TAKEN = {"install.sh", "install-host.sh", "run.sh", "src", "agents", "plugins", "drivers", "web", "Dockerfile", ".dockerignore", "pyproject.toml", "uv.lock"}


@pytest.fixture
def own(host):
    """`.root_` the checkout, all of it its own files; `.go(*args, **env)` install.sh run there, the requests of before forgotten."""
    host.session()
    host.root_ = root = host.tmp / "of this repository"
    shutil.copytree(REPO, root, symlinks=True, ignore=lambda at, names: {n for n in names if n in UNNEEDED or at == str(REPO) and n not in TAKEN})
    (root / ".venv").symlink_to(REPO / ".venv")
    host.stack.template = template_version(root) or 1

    def go(*args, **env):
        host.stack.asked.clear()
        host.stack.built.clear()
        return host.install(*args, root=root, env=env)
    host.go = go
    return host


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def handed(user) -> dict:
    asked = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(asked) == 1, f"STK-28: `stack.up` was asked for {len(asked)} times"
    return asked[0]


def web(user) -> dict:
    found = handed(user).get("web")
    assert isinstance(found, dict), f"STK-28 (ARCHITECTURE.md, The stack's options): `web` is {found!r}"
    return found


def flags(user) -> list[str]:
    found = texts(handed(user).get("flags") or [])
    assert all(isinstance(t, str) for t in found), f"SEC-122: a flag's name and its value are texts: {found}"
    return found


def refused(user, *named, args=(), **env) -> str:
    done = user.go(*args, **env)
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    changed = [op for op in user.stack.ops() if op in ("stack.up", "stack.restart")]
    assert not changed, f"it changed the stack first: {user.stack.ops()}"
    return said


def built(user, image: str) -> list[dict]:
    return [b for b in user.stack.built if _tagged(b["args"]["tag"]) == _tagged(image)]


def said_of(done, flag: str, value: str = "") -> list[str]:
    return [ln for ln in (done.stdout + done.stderr).splitlines() if re.search(rf"(?<![\w-]){re.escape(flag)}(?![\w-])", ln) and value in ln]
