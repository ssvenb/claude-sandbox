"""Layer 3, the sandbox service, host side: the files of a run's plan (USR-03), as its job and its other jobs find them. The driver
interface hands them with open_run, {files: [{path, data: base64}], folders: [path], vars: {VARIABLE: path}}, each path relative to the
plan; the service lays them out in a directory of the run's own, open to the user alone, whose name no run before had, and hands the run's
environment on with each variable set to its place there. It goes once the run's job has ended (own.py's clear): its exit hooks may read it.
"""
from __future__ import annotations

import base64
import os
import secrets
import shutil
from pathlib import Path

from services.interface.wire import Error

FOLDER = "plan-"  # a run's plan's directory, in the run's own


def _inside(path) -> tuple:
    parts = path.split("/") if isinstance(path, str) else [""]
    if any(p in ("", ".", "..") or "\0" in p for p in parts):
        raise Error("bad_request", f"open_run: plan: {path!r} is no path in it")
    return tuple(parts)


def lay(run_dir: Path, plan: dict) -> tuple[str, dict]:
    """The plan's files in a directory of the run's: (its name there, {variable: where its file or directory is}). A failure names no more
    than a path of the plan (SEC-91)."""
    name = FOLDER + secrets.token_hex(4)
    top = run_dir / name
    try:
        os.mkdir(top, 0o700)
        for path in plan.get("folders") or []:
            _folder(top, _inside(path))
        for file in plan.get("files") or []:
            *folders, last = _inside(file["path"])
            fd = os.open(_folder(top, folders) / last, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(base64.b64decode(file["data"]))
        return name, {var: str(top.joinpath(*_inside(path))) for var, path in (plan.get("vars") or {}).items()}
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as e:
        drop(run_dir, name)
        raise Error("failed", f"the files of the run's plan could not be laid out: {e.strerror if isinstance(e, OSError) else 'they are of no form it takes'}") from None
    except Error:
        drop(run_dir, name)
        raise


def _folder(top: Path, parts) -> Path:
    for part in parts:
        top = top / part
        if not top.is_dir():
            os.mkdir(top, 0o700)
    return top


def drop(run_dir: Path, name: str) -> None:
    """The plan's directory gone, with what a hook may have left in it. Error where it is not."""
    try:
        shutil.rmtree(run_dir / name)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise Error("failed", f"the files of its plan are not all gone: {e.strerror}") from None


def left(runs: Path) -> list[tuple[str, str]]:
    """The plans there are: (the run, its directory's name)."""
    return [(found.parent.name, found.name) for found in runs.glob(f"*/{FOLDER}*")]
