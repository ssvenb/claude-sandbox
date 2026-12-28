#!/usr/bin/env python3
"""The stand-in's command for its page: what it was asked, and for which run."""
import json
import os
import sys

print(json.dumps({"run": os.environ.get("WEB_RUN_ID"), "asked": sys.argv[1:]}))
