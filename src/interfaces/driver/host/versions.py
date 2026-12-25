"""A file's version (USR-05, USR-09; ARCHITECTURE.md, The worker user-files): a JSON value that is another once the file is another, and the same as
long as it is not, None where there is none. Made and compared by the user's executor's jobs alone; a service hands it on as it got it.

    version(path)         the file's now: [device, inode, size, mode, mtime, ctime (ns), a digest of what it holds: None for no regular file, or one
                          not to be read]. The digest is there always, not only soon after a change, so that a file has one version at any time
    Watched(path)         a file looked at again and again: `.version`, as it was at the last look; look(): whether it is another now
"""
from __future__ import annotations

import hashlib
import os
import stat
import time

LATELY = 2_000_000_000  # ns after a file's change in which another one may have left its times as they were


def _marks(path: str) -> list | None:
    try:
        st = os.stat(path)
    except (OSError, ValueError):
        return None
    return [st.st_dev, st.st_ino, st.st_size, st.st_mode, st.st_mtime_ns, st.st_ctime_ns]


def _digest(path: str) -> str | None:
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() if stat.S_ISREG(os.fstat(f.fileno()).st_mode) else None
    except OSError:
        return None


def version(path) -> list | None:
    marks = _marks(str(path))  # before it is read: what changes it meanwhile gives it others
    return None if marks is None else [*marks, _digest(str(path))]


class Watched:
    def __init__(self, path):
        self.path, self.version = str(path), version(path)

    def look(self) -> bool:
        """What it holds is read only where its times say that it changed, or may not say so yet."""
        marks, before = _marks(self.path), self.version
        if marks is None or before is None or marks != before[:-1] or abs(time.time_ns() - marks[-1]) < LATELY:
            self.version = version(self.path)
        return self.version != before
