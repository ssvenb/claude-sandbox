#!/usr/bin/env python3
"""The command line driver: `run.sh`, a run in this terminal. All it adds to the driver interface
(src/interfaces/driver/host) is the launcher beside it and the name the usage is printed under."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from interfaces.driver.host import runs  # noqa: E402

sys.exit(runs.main(prog=os.environ.pop("SANDBOX_RUN_SH", "run.sh")))
