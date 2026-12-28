#!/usr/bin/env python3
"""The stand-in driver's program: it says what it was started with and stays."""
import signal
import sys

print("a-driver", *sys.argv[1:], flush=True)
signal.pause()
