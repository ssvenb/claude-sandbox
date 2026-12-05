"""The unix sockets plugin servers listen on. A session's process is not this server's to run: it is
held by the sandbox's session daemon (the driver interface's `sessions`).
"""
import os
import socket
import stat


def connect(path):
    """A connection to the unix socket at path, never to what a symlink there points at: a plugin's
    server may run in a container (VS Code's does), and a link it swaps in (to this machine's
    docker.sock, say) must not be reached as you. Through an O_PATH descriptor of the file itself."""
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
    """An O_PATH descriptor of the unix socket at `path` itself, a link there not followed; the
    caller closes it. Connecting to /proc/self/fd/<it> reaches that socket and no other."""
    fd = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        if not stat.S_ISSOCK(os.fstat(fd).st_mode):
            raise OSError(f"{path}: not a socket")
    except OSError:
        os.close(fd)
        raise
    return fd
