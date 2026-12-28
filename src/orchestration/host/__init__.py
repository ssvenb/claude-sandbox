"""Layer 2, on YOUR machine, two ports apart from each other. The runtime port: what the services (layer 3)
ask of whatever runs the containers and builds the images, in terms that name no product (ARCHITECTURE.md ›
The runtime port). The storage port: what they keep their state through, in terms that name no file system
(ARCHITECTURE.md › The storage port).

    runtime.py  the port: its operations, the fields each takes, the answers and errors it gives
    docker.py   its one backend, Docker: the port's terms ↔ the Docker broker's operations (layer 1),
                or the user's own `docker` where there is no broker. The only code that uses the broker,
                with docker_stack.py, the same for the installers' part (stack.py)
    volumes.py  its volumes and secrets: directories of the user's, by their names
    image.py    an image's tag, whether it needs building, one build at a time
    storage.py  the storage port: a namespace per service, its records, logs and blobs. The only code that
                uses its backends (layer 1, src/storage)

It knows no plugin, agent or service, and only the services use it. The container's half is ../container.
"""


class PortError(Exception):
    """An operation of a port that did not succeed (RTM-04, STO-01): its `kind`, one of the port's, and why."""
    kind = "failed"

    @property
    def message(self) -> str:
        return str(self)


class Refused(PortError):
    """The port or its backend does not allow it."""
    kind = "refused"


class NotFound(PortError):
    """There is no such workload, network, volume or image, or it is not the user's."""
    kind = "not_found"


class Failed(PortError):
    """The backend could not do it."""
    kind = "failed"


class Conflict(PortError):
    """What the caller expected of a record is no longer so (the storage port's, STO-06)."""
    kind = "conflict"


class TooLarge(PortError):
    """More than an item, or the caller, allows (the storage port's, STO-10)."""
    kind = "too_large"


class Overflow(Exception):
    """A command printed more than its caller said it may (Runtime.ask's `limit`): it was ended."""
