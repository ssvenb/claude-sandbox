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


def tag(agent: str, kind: str, name: str) -> str:
    """A session's image's tag (INST-33): `claude-agent:<agent>-<name>-<hash>` for a project's
    (`kind` "project"), `claude-agent:<agent>-group-<name>-<hash>` for a project group's ("group"),
    whatever its other build args. `<hash>` (the first 12 hex digits of the SHA-256 of
    `<agent>:<kind>:<name>`) keeps apart what the readable part, with what a tag may not hold
    replaced and cut to fit 128 characters, would not (`a b` and `a-b`, INST-132). A rebuild moves
    the tag on, leaving the old image untagged, an old image (remove_old)."""
    digest = hashlib.sha256(f"{agent}:{kind}:{name}".encode()).hexdigest()[:12]
    part = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{agent}-group-{name}" if kind == "group" else f"{agent}-{name}")
    return f"{REPOSITORY}:{part[:128 - len(digest) - 1]}-{digest}"


LABEL = "claude-sandbox.inputs"
OWNER = "claude-sandbox.owner"  # whose it is, by uid: the backend's own, set as it builds one
# Whose a session's image is (INST-136, INST-138): its agent, "project" or "group", and the name.
AGENT_LABEL, KIND_LABEL, NAME_LABEL = "claude-sandbox.agent", "claude-sandbox.kind", "claude-sandbox.name"
FILE_LABEL = "claude-sandbox.file"  # a project's: its file's absolute path, wherever it is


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
    the build args (the CLI's version too), less what .dockerignore leaves out of the build context
    (INST-134). The same digest means the same image, so its build can be skipped (base images
    aside: they are only looked up again by the next build that runs)."""
    from .docker import ignore_rules, ignored  # how the context is packed
    dockerignore = sandbox / ".dockerignore"
    rules = ignore_rules(dockerignore.read_text()) if dockerignore.is_file() else []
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
        if ignored(rel, rules):
            continue
        h.update(b"file\0" + rel.encode() + b"\0" + oct(path.stat().st_mode & 0o777).encode() + b"\0")
        h.update(hashlib.sha256(path.read_bytes()).digest())
    return h.hexdigest()


def lock_file(env: dict) -> Path:
    state = env.get("XDG_STATE_HOME") or str(Path(env.get("HOME") or Path.home()) / ".local/state")
    return Path(state) / "claude-sandbox/build.lock"


@contextlib.contextmanager
def build_lock(path: Path, say=print, wait: bool = True):
    """One image build (and removal of old images) at a time on this host: two cold builds at once
    starve each other and every running sandbox, and the second could mostly have reused the first
    one's layers. Held for as long as the block runs, which it is handed whether it holds it: with
    `wait` False, it is not waited for (False when another session holds it). The kernel lets go of
    it however this process ends."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                yield False
                return
            say("⏳ Waiting for another session's image build to finish")
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield True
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
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # src, for common.host
    from common.host import Die, refuse, say
    if sys.argv[1:2] != ["configure-cache"]:
        sys.exit("usage: image.py configure-cache [DAEMON_JSON]")
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else DAEMON_JSON
    try:
        problem = cache_problem(path)
        if problem:
            say(problem, file=sys.stderr)
            say(configured(path))
    except (OSError, ValueError) as e:
        sys.exit(refuse(Die(f"{path} could not be read ({e}): set builder.gc.defaultKeepStorage to {KEEP} in it yourself."),
                        "install-host.sh"))
