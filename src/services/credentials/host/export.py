#!/usr/bin/env python3
"""CFG-31: the authentications with their secrets and their files, as they are kept, for an export: root's program runs this in the credentials service's container
(services/interface/server/exporting.py). The signing key and the registered provider are each machine's own, and are not in it."""
import sys
from pathlib import Path

if __name__ == "__main__":  # as root's program runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from orchestration.host.storage import Storage  # noqa: E402
from services.credentials.host.authentications import COLLECTIONS, exported  # noqa: E402
from services.interface.server import exporting  # noqa: E402

if __name__ == "__main__":
    sys.exit(exporting.main(lambda: exported(Storage("credentials", COLLECTIONS))))
