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


def open_nofollow(path, on_the_way=lambda st, path: None):
    """`path` opened O_PATH, component by component, refusing a symlink anywhere on the way, and what `on_the_way(its stat, its path)`
    refuses of the directories there. The caller's renames after this do not matter: the descriptor is the file that was found."""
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
            if not last:
                on_the_way(os.fstat(fd), "/" + "/".join(parts[:n + 1]))
        if stat.S_ISLNK(os.fstat(fd).st_mode):
            raise Refused(f"mount source {path!r}: a symlink")
    except BaseException:
        os.close(fd)
        raise
    return fd


def within(path, root):
    return path == root or path.startswith(root.rstrip("/") + "/")


def open_users(path, uid, write):
    """The descriptor of a directory or file that the user `uid` may have mounted beside what is the sandbox's own (SEC-109): theirs, or root's, and
    that not to write to. Each directory on the way is theirs, or root's and open to everybody, so that nothing is mounted that they could not reach."""
    def on_the_way(st, at):
        if st.st_uid != uid and not (st.st_uid == 0 and st.st_mode & stat.S_IXOTH):
            raise Refused(f"mount source {path!r}: {at} on the way is neither yours nor root's and open to everybody")
    fd = open_nofollow(normalized(path), on_the_way)
    st = os.fstat(fd)
    why = "not a directory or file" if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)) else \
        "not yours" if st.st_uid not in (uid, 0) else "root's: it can be mounted to read alone" if write and st.st_uid != uid else None
    if why:
        os.close(fd)
        raise Refused(f"mount source {path!r}: {why}")
    return fd


class Sources:
    """Where a caller may mount from: `roots` as spelled → as they really are (resolved once, by
    root); and what lies in the directories `inside` of the caller's `home`, not these themselves: the home directory alone is resolved, and
    whether they are there, and are no links, is looked at with each path."""

    def __init__(self, roots, home="/", inside=()):
        self.inside = {posixpath.join(posixpath.normpath(home), d): posixpath.join(os.path.realpath(home), d) for d in inside}
        self.roots = {**{r: os.path.realpath(r) for r in roots}, **self.inside}

    def open(self, path, uid):
        """The descriptor of an allowed source, or Refused."""
        norm = normalized(path)
        for spelled, real in self.roots.items():
            if within(norm, spelled) and not (norm == spelled and spelled in self.inside):
                fd = open_nofollow(real + norm[len(spelled.rstrip("/")):])
                st = os.fstat(fd)
                kind = stat.S_IFMT(st.st_mode)
                if st.st_uid != uid or kind not in (stat.S_IFDIR, stat.S_IFREG, stat.S_IFSOCK):
                    os.close(fd)
                    raise Refused(f"mount source {path!r}: " + ("not yours" if st.st_uid != uid
                                                                  else "not a directory, file or socket"))
                return fd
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
