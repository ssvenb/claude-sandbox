"""Layer 3, the sandbox service, host side: the files of a run's plan (USR-03), as its job and its other jobs find them. The driver
interface hands them with open_run, {files: [{path, data: base64}], paths: {VARIABLE: path}}, each path relative to the
plan; the service lays them out in `plan` in its directory of the run, each directory open to the user alone, each file the user's alone to read, sets
the variables in the run's environment and answers where it is. It goes once the run's job has ended (own.py's clear): its exit hooks may read it.
"""
from __future__ import annotations

import base64
import os
import shutil
from pathlib import Path

from services.interface.wire import Error

FOLDER, NEXT = "plan", "plan.next"  # in the run's directory: its plan; and one that waits for that of the same run's before to go (SBX-26)


def _inside(path) -> tuple:
    parts = path.split("/") if isinstance(path, str) else [""]
    if any(p in ("", ".", "..") or "\0" in p for p in parts):
        raise Error("bad_request", f"open_run: plan: {path!r} is no path in it")
    return tuple(parts)


def lay(run_dir: Path, plan: dict, waits: bool = False) -> tuple[str, dict]:
    """The plan's files in the run's directory: (where they are, {variable: where its file or directory is}). One that `waits` is there once
    take() is called. A failure names no more than a path of the plan (SEC-91)."""
    name = NEXT if waits else FOLDER
    _gone(run_dir / name)  # what a crash left
    top = run_dir / name
    try:
        os.mkdir(top, 0o700)
        for file in plan.get("files") or []:
            *folders, last = _inside(file["path"])
            fd = os.open(_folder(top, folders) / last, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(base64.b64decode(file["data"]))
        paths = {var: _inside(path) for var, path in (plan.get("paths") or {}).items()}
        for parts in paths.values():  # a directory that holds nothing
            if not top.joinpath(*parts).exists():
                _folder(top, parts)
        return str(run_dir / FOLDER), {var: str(run_dir.joinpath(FOLDER, *parts)) for var, parts in paths.items()}
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as e:
        _gone(top)
        raise Error("failed", f"the files of the run's plan could not be laid out: {e.strerror if isinstance(e, OSError) else 'they are of no form it takes'}") from None
    except Error:
        _gone(top)
        raise


def _folder(top: Path, parts) -> Path:
    for part in parts:
        top = top / part
        if not top.is_dir():
            os.mkdir(top, 0o700)
    return top


def take(run_dir: Path) -> None:
    """The plan that waited in its place."""
    if (run_dir / NEXT).is_dir():
        _gone(run_dir / FOLDER)
        os.rename(run_dir / NEXT, run_dir / FOLDER)


def drop(run_dir: Path, waited: bool = False) -> None:
    """The plan's directory gone, with what a hook may have left in it; `waited`: that of one that still waits for take(). Error where it is not."""
    _gone(run_dir / (NEXT if waited else FOLDER))


def _gone(folder: Path) -> None:
    try:
        shutil.rmtree(folder)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise Error("failed", f"the files of its plan are not all gone: {e.strerror}") from None


def left(runs: Path) -> list[str]:
    """The runs there is a plan's directory of."""
    return sorted({found.parent.name for name in (FOLDER, NEXT) for found in runs.glob(f"*/{name}")})
