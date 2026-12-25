"""A file's version (USR-05, USR-09; ARCHITECTURE.md, The worker user-files): a JSON value that is another once the file is another, None where there
is none. Made and compared by the user's executor's jobs alone; a service hands it on as it got it.

    version(path)         the file's now: [device, inode, size, mode, mtime, ctime (ns), a digest of what it holds or None]
    same(seen, path)      whether the file is now as it was when its version was `seen`
"""
from __future__ import annotations

import hashlib
import os
import stat
import time

LATELY = 50_000_000  # ns after a file's change in which another one may leave no trace in its times: its version then has the digest too


def _digest(path: str) -> str | None:
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except OSError:
        return None


def _marks(path: str) -> list | None:
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return [st.st_dev, st.st_ino, st.st_size, st.st_mode, st.st_mtime_ns, st.st_ctime_ns]


def version(path) -> list | None:
    marks = _marks(str(path))
    if marks is None:
        return None
    return [*marks, _digest(str(path)) if time.time_ns() - marks[-1] < LATELY else None]


def same(seen, path) -> bool:
    marks = _marks(str(path))
    if not isinstance(seen, list) or marks is None:
        return seen is None and marks is None
    return seen[:-1] == marks and (seen[-1] is None or seen[-1] == _digest(str(path)))
