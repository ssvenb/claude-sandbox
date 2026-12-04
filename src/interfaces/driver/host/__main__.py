#!/usr/bin/env python3
"""A run as a process of its own: what runs.command() names, for a driver that starts one."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # src

from interfaces.driver.host import runs  # noqa: E402

sys.exit(runs.main())
