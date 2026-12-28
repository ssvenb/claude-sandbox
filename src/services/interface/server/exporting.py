"""CFG-31, SEC-136: what a service gives of what the user has entered to an export: not by an op, which whoever holds a driver's or the executor's token could ask, but by a program of its own
beside its daemon, `export.py`, which root's program starts in the service's container. It reads the service's namespace of the storage port, prints one JSON object, {"ok": what it is} or
{"error": why not}, and writes nothing anywhere."""
from __future__ import annotations

import json
import sys

from ..wire import KINDS, Error


def main(exported) -> int:
    """`exported()`: the object."""
    try:
        said = {"ok": exported()}
    except Exception as e:  # noqa: BLE001 - the storage port's own refusals, whose kinds are the wire's (Service.kept), and what there is no reading
        if not isinstance(e, (Error, OSError)) and getattr(e, "kind", None) not in KINDS:
            raise
        said = {"error": f"what the user has entered cannot be read: {e}"}
    json.dump(said, sys.stdout)
    return 0
