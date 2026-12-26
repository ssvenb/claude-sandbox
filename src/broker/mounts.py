"""What root's programs mount of the user's (SEC-109): a path opened component by component, no symbolic link on the way, its
owner looked at, and that very open file bind-mounted, so that nothing the user renames or swaps in meanwhile is what a
container gets. The Docker broker's (broker.py) and the services' stack's (stack.py). Standard library only: root runs its own
copy with `python3 -I`."""
from __future__ import annotations

import ctypes
import errno
import os
import posixpath
import stat

from sandbox_api import Refused


def normalized(path):
    if not path.startswith("/") or "\0" in path:
        raise Refused(f"mount source {path!r}: not an absolute path")
    norm = posixpath.normpath(path)
    if norm.startswith("//") or norm not in (path, path.rstrip("/")):
        raise Refused(f"mount source {path!r}: not a normalized path")
    return norm


def open_nofollow(path):
    """`path` opened O_PATH, component by component, refusing a symlink anywhere on the way. The
    caller's renames after this do not matter: the descriptor is the file that was found."""
    fd = os.open("/", os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
    parts = [p for p in path.split("/") if p]
    try:
        for n, part in enumerate(parts):
            last = n == len(parts) - 1
            try:
                nfd = os.open(part, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC | (0 if last else os.O_DIRECTORY),
                              dir_fd=fd)
            except OSError as e:
                raise Refused(f"mount source {path!r}: {os.strerror(e.errno)}"
                              + (" (a symlink on the way)" if e.errno in (errno.ELOOP, errno.ENOTDIR) else "")) from None
            os.close(fd)
            fd = nfd
        if stat.S_ISLNK(os.fstat(fd).st_mode):
            raise Refused(f"mount source {path!r}: a symlink")
    except BaseException:
        os.close(fd)
        raise
    return fd


def within(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


class Sources:
    """Where a caller may mount from: `roots` as spelled → as they really are (resolved once, by
    root); what lies in the directories `inside` of the caller's `home`, not these themselves: the home directory alone is resolved, and
    whether they are there, and are no links, is looked at with each path; and `read_only`, exact root-owned paths mounted read-only."""

    def __init__(self, roots, read_only=(), home="/", inside=()):
        self.inside = {posixpath.join(posixpath.normpath(home), d): posixpath.join(os.path.realpath(home), d) for d in inside}
        self.roots = {**{r: os.path.realpath(r) for r in roots}, **self.inside}
        self.read_only = {posixpath.normpath(p): os.path.realpath(p) for p in read_only}

    def open(self, path, uid):
        """(descriptor, read-only?) of an allowed source, or Refused."""
        norm = normalized(path)
        if norm in self.read_only:
            return open_nofollow(self.read_only[norm]), True
        for spelled, real in self.roots.items():
            if within(norm, spelled) and not (norm == spelled and spelled in self.inside):
                fd = open_nofollow(real + norm[len(spelled.rstrip("/")):])
                st = os.fstat(fd)
                kind = stat.S_IFMT(st.st_mode)
                if st.st_uid != uid or kind not in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFSOCK):
                    os.close(fd)
                    raise Refused(f"mount source {path!r}: " + ("not yours" if st.st_uid != uid
                                                                  else "not a directory, file or socket"))
                return fd, False
        raise Refused(f"mount source {path!r}: outside the directories the broker mounts from "
                      f"({', '.join(sorted(self.roots))})")


libc = None


def bind(fd, target):
    """The open file `fd` bind-mounted onto `target`: through /proc/self/fd, which the kernel
    follows to that very file, never to a path."""
    global libc
    libc = libc or ctypes.CDLL(None, use_errno=True)
    if libc.mount(f"/proc/self/fd/{fd}".encode(), target.encode(), None, 4096, None) != 0:  # MS_BIND
        raise Refused(f"cannot stage a mount: {os.strerror(ctypes.get_errno())}")


def unbind(target):
    """What is mounted at `target`, the last of it, mounted there no more; whether anything was."""
    global libc
    libc = libc or ctypes.CDLL(None, use_errno=True)
    return libc.umount2(target.encode(), 2) == 0  # MNT_DETACH
