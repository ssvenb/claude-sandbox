#!/usr/bin/env python3
"""Whether every service of the sandbox's answers a `ping`, as install.sh ends (STK-06): asked at its address (SVC-71) with the
driver's key, all at once, for 60 s. Run by installer.py with the checkout's own Python, whose TLS the services' connections need
(SVC-86): the system's may be older. Exit status 1, and each that does not answer named with where to look (SVC-08), otherwise."""
from __future__ import annotations

import sys
import threading
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for common.host and the service client
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from common.host import Die, ok, refuse  # noqa: E402
from interfaces.service.host.client import SERVICES, Client, Error, look  # noqa: E402

WITHIN = 60.0  # seconds they have


def silent(within: float = WITHIN) -> dict[str, str]:
    """The services that do not answer within that time, each with why."""
    why = {name: "it did not answer in time" for name in SERVICES}

    def ask(name: str) -> None:
        try:
            Client(name, wait=within, timeout=10.0).call("ping")
            why.pop(name)
        except Error as e:
            why[name] = e.message
    asking = [threading.Thread(target=ask, args=(name,), daemon=True) for name in SERVICES]
    for one in asking:
        one.start()
    for one in asking:
        one.join(within + 30)
    return why


def main() -> int:
    why = silent()
    if why:
        return refuse(Die(f"not every service of the sandbox's answers within {WITHIN:.0f} s:" + "".join(
            f"\n   {name}: see {look(name)}" for name in SERVICES if name in why)), "install.sh")
    ok(", ".join(SERVICES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
