"""What a Python process of this machine that stands in for one in a container has of a container's network (plugin_docker.py, plugin_containers.py): an address of its own, and names.

    FAKE_CONTAINER_ADDRESS    where it listens on every address, it listens on this one alone, so that no two of them, nor two tests, want one port of this machine; what listens on its loopback does so on this machine's, where nobody looks for it
    FAKE_CONTAINER_NAMES      name=address, separated by commas: what a name of its networks leads to; every other one leads where it does

Whatever other `sitecustomize` is on the path after this one is run too."""
import os
import socket
import sys

_address = os.environ.get("FAKE_CONTAINER_ADDRESS")
_names = dict(entry.split("=", 1) for entry in os.environ.get("FAKE_CONTAINER_NAMES", "").split(",") if entry)
_bind, _connect, _connect_ex, _getaddrinfo = socket.socket.bind, socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo


def _there(address):
    return (_names[address[0]], *address[1:]) if isinstance(address, tuple) and address[0] in _names else address


if _address:
    def bind(self, address):
        if self.family == socket.AF_INET6 and address[0] in ("", "::"):
            address = (f"::ffff:{_address}", *address[1:])
        elif self.family == socket.AF_INET and address[0] in ("", "0.0.0.0"):
            address = (_address, *address[1:])
        return _bind(self, address)
    socket.socket.bind = bind
if _names:
    socket.socket.connect = lambda self, address: _connect(self, _there(address))
    socket.socket.connect_ex = lambda self, address: _connect_ex(self, _there(address))
    socket.getaddrinfo = lambda host, *more, **how: _getaddrinfo(_names.get(host.decode() if isinstance(host, bytes) else host, host), *more, **how)  # some ask in bytes

for _folder in sys.path[sys.path.index(os.path.dirname(__file__)) + 1:] if os.path.dirname(__file__) in sys.path else ():
    _other = os.path.join(_folder, "sitecustomize.py")
    if os.path.isfile(_other):
        with open(_other) as _file:
            exec(compile(_file.read(), _other, "exec"), {"__name__": "sitecustomize", "__file__": _other})
        break
