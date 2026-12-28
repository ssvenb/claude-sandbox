#!/usr/bin/env python3
"""The first program of the container of a plugin's process (SBX-38), which the sandbox service starts (its contained.py):

    process.py PROGRAM ARG…

It lays out the files of the run's plan that the process was handed at the places they have in the run's executor's container (plan.py), and becomes the program.
"""
import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":  # as its container runs it: the core's packages, from the same image
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from interfaces.service.host.sandbox import handed, laid_out  # noqa: E402


def main(argv: list[str]) -> None:
    if plan := handed("plan"):
        laid_out(json.loads(plan))
    try:
        os.execvp(argv[0], argv)
    except OSError as e:
        sys.exit(f"the plugin's process cannot start: {argv[0]}: {e.strerror}")


if __name__ == "__main__":
    main(sys.argv[1:])
