"""The unix sockets plugin servers listen on. A session's process is not this server's to run: it is
held by the sandbox's session daemon (the driver interface's `sessions`).
"""
import os
import socket
import stat


# A path ends in `<plugin>/socket/<name>`, below the run's directory of its page servers, where the run's code can put what it likes.


def connect(path):
    """A connection to the unix socket at path, never to what a symlink there, or in the place of a directory the run's code can swap, points at
    (SEC-120): a link to this machine's docker.sock, say, must not be reached as you. Through an O_PATH descriptor of the file itself."""
    fd = _socket_fd(path)
    up = socket.socket(socket.AF_UNIX)
    try:
        up.connect(f"/proc/self/fd/{fd}")
    except OSError:
        up.close()
        raise
    finally:
        os.close(fd)
    return up


def _socket_fd(path):
    """An O_PATH descriptor of the unix socket at `path` itself, no link followed from where the run's code can write on; the
    caller closes it. Connecting to /proc/self/fd/<it> reaches that socket and no other."""
    *top, one, two, name = path.split("/")
    fd = os.open("/".join(top) or "/", os.O_PATH | os.O_DIRECTORY)
    for part, kind in ((one, os.O_DIRECTORY), (two, os.O_DIRECTORY), (name, 0)):
        at = fd
        try:
            fd = os.open(part, os.O_PATH | os.O_NOFOLLOW | kind, dir_fd=at)
        finally:
            os.close(at)
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            raise OSError(f"{path}: not a socket")
    except OSError:
        os.close(fd)
        raise
    return fd
