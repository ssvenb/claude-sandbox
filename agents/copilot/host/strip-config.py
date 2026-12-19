#!/usr/bin/env python3
"""Copilot CLI's config.json without its credentials, for the run's copy of ~/.copilot (agent.py's home):

    strip-config.py ~/.copilot/config.json -          (the JSON on stdout: the agent service puts it)

Drops the tokens a plain-text login keeps there (copilotTokens, copilot_tokens) and those of MCP
servers (authTokens). Exits 1, printing nothing, when the file is not JSON it can read. It writes no
file (SVC-50): the JSON goes to stdout alone, `-` its one destination.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
from credentials import TOKEN_KEYS, read_config  # noqa: E402
from common.host import Die, refuse  # noqa: E402

SECRETS = (*TOKEN_KEYS, "authTokens")


def main(src: str, dst: str) -> int:
    data = read_config(src)
    if not data and Path(src).read_text(encoding="utf-8", errors="replace").strip() not in ("", "{}"):
        return 1
    if dst != "-":
        refuse(Die("writes to stdout alone (-)"), "strip-config.py")
        return 2  # a usage error
    json.dump({k: v for k, v in data.items() if k not in SECRETS}, sys.stdout, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
