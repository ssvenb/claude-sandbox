#!/usr/bin/env python3
"""CFG-31: the settings, the roles, the project groups' and the projects', as they are kept, for an export: root's program runs this in the sandbox service's container
(services/interface/server/exporting.py)."""
import sys
from pathlib import Path

if __name__ == "__main__":  # as root's program runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from orchestration.host.storage import Storage  # noqa: E402
from services.interface.server import exporting  # noqa: E402
from services.sandbox.host.settings import COLLECTION, exported, held  # noqa: E402

if __name__ == "__main__":
    sys.exit(exporting.main(lambda: exported(held(Storage("sandbox", COLLECTION)))))
