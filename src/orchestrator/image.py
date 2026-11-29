"""The sandbox's image, on the host side: how much build cache Docker keeps for it.

Standard library only, and no imports from the package: install.sh runs this file as a script
(`python image.py check-cache`) to warn about a build cache too small for the image.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DAEMON_JSON = Path("/etc/docker/daemon.json")
# A project's image is ~3.5 GB, most of it one layer (the plugins' tools); a few projects' variants
# and the base layers must all fit, or each build evicts the one before (issue #146).
MIN_KEEP = 20 * 1024 ** 3
SUGGESTED = '"builder": {"gc": {"enabled": true, "defaultKeepStorage": "40GB"}}'

_UNITS = {"": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3, "t": 1024 ** 4, "p": 1024 ** 5}


def parse_size(value) -> int | None:
    """Bytes in a size as daemon.json takes it: a number, or "40GB" / "512mb" / "2 GiB" (binary
    units, as Docker's own parser reads them). None when it is not one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?) ?([kmgtp]?)i?b?\s*", str(value), re.IGNORECASE)
    return int(float(m[1]) * _UNITS[m[2].lower()]) if m else None


def cache_warning(daemon_json: Path = DAEMON_JSON) -> str | None:
    """What to tell the user when BuildKit's garbage collector keeps less than MIN_KEEP of build
    cache; None when it keeps enough (or does not collect at all)."""
    fix = (f"Set {SUGGESTED} in {daemon_json} and restart Docker (sudo systemctl restart docker), "
           "or the image is rebuilt from scratch on most session starts.")
    try:
        config = json.loads(daemon_json.read_text() or "{}")
    except FileNotFoundError:
        return f"Docker's build cache has its default limit (a few GB), too small for the sandbox's image. {fix}"
    except (OSError, ValueError) as e:
        return f"{daemon_json} could not be read ({e}): the build cache's limit is unknown. {fix}"
    gc = (config.get("builder") or {}).get("gc") if isinstance(config, dict) else None
    if not isinstance(gc, dict):
        return f"{daemon_json} sets no build cache limit: Docker's default (a few GB) is too small for the sandbox's image. {fix}"
    if gc.get("enabled") is False:
        return None  # nothing is ever evicted
    # defaultKeepStorage, or what newer Docker releases call it.
    raw = next((gc[k] for k in ("defaultMaxUsedSpace", "defaultKeepStorage") if k in gc), None)
    keep = parse_size(raw) if raw is not None else None
    if keep is None:
        return f"{daemon_json} sets no build cache size (builder.gc.defaultKeepStorage). {fix}"
    if keep < MIN_KEEP:
        return f"Docker keeps only {raw} of build cache ({daemon_json}), too little for the sandbox's image. {fix}"
    return None


if __name__ == "__main__":
    if sys.argv[1:2] != ["check-cache"]:
        sys.exit("usage: image.py check-cache [DAEMON_JSON]")
    warning = cache_warning(Path(sys.argv[2]) if len(sys.argv) > 2 else DAEMON_JSON)
    if warning:
        print(warning)
