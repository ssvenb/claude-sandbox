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


READINGS = 5  # times a file is read, at most, that changes each time while it is


def _marks(st: os.stat_result) -> list:
    return [st.st_dev, st.st_ino, st.st_size, st.st_mode, st.st_mtime_ns, st.st_ctime_ns]


def _found(path: str) -> list | None:
    """What is there now, unread."""
    try:
        return _marks(os.stat(path))
    except (OSError, ValueError):
        return None


def _digest(fd: int) -> str | None:
    try:
        with open(fd, "rb", closefd=False) as f:
            return hashlib.file_digest(f, "sha256").hexdigest() if stat.S_ISREG(os.fstat(fd).st_mode) else None
    except OSError:
        return None


def version(path) -> list | None:
    """One reading: the times and what it holds are the same open file's, whose times are the same once it was read; else it is read again."""
    path, found = str(path), None
    for _ in range(READINGS):
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        except (OSError, ValueError) as e:  # not there, or not to be read
            marks = _found(path)
            if marks is not None and isinstance(e, FileNotFoundError):
                continue  # made since
            return None if marks is None else [*marks, None]
        try:
            marks = _marks(os.fstat(fd))
            found = [*marks, _digest(fd)]
            if _marks(os.fstat(fd)) == marks == _found(path):
                return found
        finally:
            os.close(fd)
    return found


class Watched:
    def __init__(self, path):
        self.path, self.version = str(path), version(path)

    def look(self) -> bool:
        """What it holds is read only where its times say that it changed, or may not say so yet."""
        marks, before = _found(self.path), self.version
        if marks is None or before is None or marks != before[:-1] or abs(time.time_ns() - marks[-1]) < LATELY:
            self.version = version(self.path)
        return self.version != before
