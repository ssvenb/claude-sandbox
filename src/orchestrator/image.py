"""The sandbox's image, on the host side: its tag, whether it needs building at all, one build
at a time, and how much build cache Docker keeps for it.

Standard library only, and no imports from the package: configure-build-cache.sh (install-host.sh's)
runs this file as a script (`python image.py configure-cache`) to give Docker a build cache big
enough for the image, and install.sh to check it does.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import re
import sys
from pathlib import Path

REPOSITORY = "claude-agent"


def tag(agent: str, build_args: list[str]) -> str:
    """The image's tag: one per variant, `claude-agent:<agent>-<hash>`, the hash of the build args
    (the plugin mix, the project's tools...) but the agent CLI's version. So two projects building
    at once never tag over each other's image and start the other's, and a variant's old image
    (an older CLI) is left dangling for `docker image prune`, not piling up under a tag of its own."""
    pairs = sorted(a for a in build_args if "=" in a and not a.startswith("AGENT_VERSION="))  # NAME=VALUE, not the flags
    digest = hashlib.sha256("\0".join(pairs).encode()).hexdigest()[:12]
    return f"{REPOSITORY}:{agent}-{digest}"


LABEL = "claude-sandbox.inputs"
# What .dockerignore keeps out of the build context, so never in the image either.
_IGNORED = re.compile(r"(^|/)(__pycache__|\.env[^/]*|[^/]*\.private-key\.pem)(/|$)")


def copied(dockerfile: Path) -> list[str]:
    """The build context's paths the Dockerfile copies into an image (COPY without --from)."""
    text = dockerfile.read_text().replace("\\\n", " ")
    paths = []
    for line in text.splitlines():
        words = line.split()
        if words[:1] == ["COPY"] and not any(w.startswith("--from") for w in words):
            paths += [w for w in words[1:-1] if not w.startswith("--")]
    return paths


def inputs(sandbox: Path, build_args: list[str]) -> str:
    """A digest of everything a build of the image reads: the Dockerfile, the files it copies and
    the build args (the CLI's version too). The same digest means the same image, so its build can
    be skipped (base images aside: they are only looked up again by the next build that runs)."""
    h = hashlib.sha256()
    for arg in build_args:
        h.update(b"arg\0" + arg.encode() + b"\0")
    dockerfile = sandbox / "Dockerfile"
    files = {dockerfile}
    for rel in copied(dockerfile):
        path = sandbox / rel
        files |= {p for p in path.rglob("*") if p.is_file()} if path.is_dir() else {path}
    for path in sorted(files):
        rel = path.relative_to(sandbox).as_posix()
        if _IGNORED.search(rel):
            continue
        h.update(b"file\0" + rel.encode() + b"\0" + oct(path.stat().st_mode & 0o777).encode() + b"\0")
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def lock_file(env: dict) -> Path:
    state = env.get("XDG_STATE_HOME") or str(Path(env.get("HOME") or Path.home()) / ".local/state")
    return Path(state) / "claude-sandbox/build.lock"


@contextlib.contextmanager
def build_lock(path: Path, say=print):
    """One image build at a time on this host: two cold builds at once starve each other and every
    running sandbox, and the second could mostly have reused the first one's layers. Held for as
    long as the block runs; the kernel lets go of it however this process ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            say("⏳ Waiting for another session's image build to finish")
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


DAEMON_JSON = Path("/etc/docker/daemon.json")
# A project's image is ~3.5 GB, most of it one layer (the plugins' tools); a few projects' variants
# and the base layers must all fit, or each build evicts the one before (issue #146).
KEEP = "40GB"
MIN_KEEP = 40 * 1024 ** 3
# Where daemon.json says it, the older name and the newer one (Docker 28+, which reads it first).
_KEEP_KEYS = ("defaultMaxUsedSpace", "defaultKeepStorage")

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


def _read(daemon_json: Path) -> dict:
    """daemon.json's settings ({} when there is no file); ValueError when it is no JSON object."""
    try:
        text = daemon_json.read_text()
    except FileNotFoundError:
        return {}
    config = json.loads(text) if text.strip() else {}
    if not isinstance(config, dict):
        raise ValueError("not a JSON object")
    return config


def cache_problem(daemon_json: Path = DAEMON_JSON) -> str | None:
    """Why BuildKit's garbage collector would keep less than KEEP of build cache; None when it
    keeps that much (or does not collect at all). ValueError when daemon.json cannot be read."""
    config = _read(daemon_json)
    gc = (config.get("builder") or {}).get("gc") if isinstance(config.get("builder"), dict) else None
    if not isinstance(gc, dict):
        return f"{daemon_json} sets no build cache limit: Docker's default (a few GB) is too small for the sandbox's image."
    if gc.get("enabled") is False:
        return None  # nothing is ever evicted
    raw = next((gc[k] for k in _KEEP_KEYS if k in gc), None)
    keep = parse_size(raw) if raw is not None else None
    if keep is None:
        return f"{daemon_json} sets no build cache size (builder.gc.defaultKeepStorage)."
    if keep < MIN_KEEP:
        return f"Docker keeps only {raw} of build cache ({daemon_json}), less than the {KEEP} the sandbox's image needs."
    return None


def configured(daemon_json: Path = DAEMON_JSON) -> str:
    """daemon.json as it should be: everything it says, and a build cache of KEEP (under each name
    it already uses, defaultKeepStorage at least)."""
    config = _read(daemon_json)
    builder = config["builder"] = config.get("builder") if isinstance(config.get("builder"), dict) else {}
    gc = builder["gc"] = builder.get("gc") if isinstance(builder.get("gc"), dict) else {}
    gc["enabled"] = True
    for key in _KEEP_KEYS:
        if key in gc or key == "defaultKeepStorage":
            gc[key] = KEEP
    return json.dumps(config, indent=2)


if __name__ == "__main__":
    # configure-cache [DAEMON_JSON]: nothing when the cache is big enough; else why (stderr) and
    # the file as it should be (stdout). Status 1 when the file cannot be read.
    if sys.argv[1:2] != ["configure-cache"]:
        sys.exit("usage: image.py configure-cache [DAEMON_JSON]")
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else DAEMON_JSON
    try:
        problem = cache_problem(path)
        if problem:
            print(problem, file=sys.stderr)
            print(configured(path))
    except (OSError, ValueError) as e:
        sys.exit(f"{path} could not be read ({e}): set builder.gc.defaultKeepStorage to {KEEP} in it yourself.")
