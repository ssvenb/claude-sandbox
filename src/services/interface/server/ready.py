#!/usr/bin/env python3
"""Whether the service of the container this runs in answers a `ping`, at its own port (STK-06): the container's health check (src/broker/compose.yml), run
in it, `ready.py SERVICE`. The service key that the container has is all it takes: exit status 0, or 1 and why."""
from __future__ import annotations

import sys
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for this package
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.host import say  # noqa: E402
from services.interface import wire  # noqa: E402
from services.interface.connection import greet  # noqa: E402

TIMEOUT = 5.0  # seconds it has


def main(service: str) -> int:
    try:
        conn = greet(service, wire.sign("driver", wire.secret(wire.key_file())), {}, 0, TIMEOUT)
        try:
            conn.send("ping", {})
            conn.answer("ping")
        finally:
            conn.close()
    except (wire.Error, wire.Unsafe, OSError) as e:
        say(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
