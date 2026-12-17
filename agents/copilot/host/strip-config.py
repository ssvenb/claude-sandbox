#!/usr/bin/env python3
"""Copilot CLI's config.json without its credentials, for the run's copy of ~/.copilot (agent.py's home):

    strip-config.py ~/.copilot/config.json -          (the JSON on stdout: the agent service puts it)

Drops the tokens a plain-text login keeps there (copilotTokens, copilot_tokens) and those of MCP
servers (authTokens). Exits 1, writing nothing, when the file is not JSON it can read.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from credentials import TOKEN_KEYS, read_config  # noqa: E402

SECRETS = (*TOKEN_KEYS, "authTokens")


def main(src: str, dst: str) -> int:
    data = read_config(src)
    if not data and Path(src).read_text(encoding="utf-8", errors="replace").strip() not in ("", "{}"):
        return 1
    kept = {k: v for k, v in data.items() if k not in SECRETS}
    if dst == "-":
        json.dump(kept, sys.stdout, indent=2)
        return 0
    with open(os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600), "w", encoding="utf-8") as fh:
        json.dump(kept, fh, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
