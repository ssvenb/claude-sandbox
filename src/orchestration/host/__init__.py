"""Layer 2, the runtime port, on YOUR machine: what the services (layer 3) ask of whatever runs the
containers and builds the images, in terms that name no product (ARCHITECTURE.md › The runtime port).

    runtime.py  the port: its operations, the fields each takes, the answers and errors it gives
    docker.py   its one backend, Docker: the port's terms ↔ the Docker broker's operations (layer 1),
                or the user's own `docker` where there is no broker. The only code that uses the broker
    image.py    an image's tag, whether it needs building, one build at a time

It knows no plugin, agent or service, and only the services use it. The container's half is ../container.
"""


class PortError(Exception):
    """An operation that did not succeed (RTM-04): its `kind`, one of the port's, and why."""
    kind = "failed"

    @property
    def message(self) -> str:
        return str(self)


class Refused(PortError):
    """The port or its backend does not allow it."""
    kind = "refused"


class NotFound(PortError):
    """There is no such workload or image, or it is not the user's."""
    kind = "not_found"


class Failed(PortError):
    """The backend could not do it."""
    kind = "failed"


class Overflow(Exception):
    """A command printed more than its caller said it may (Runtime.ask's `limit`): it was ended."""
