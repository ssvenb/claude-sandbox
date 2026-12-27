#!/usr/bin/env python3
"""install.sh's part of the stack, through the runtime port (ARCHITECTURE.md › The stack, The host image): a program,
run as the user with the system's `python3 -I`, since the runtime is layer 2's to ask. The stack itself root's broker brings up,
from root's compose file (src/broker/stack.py); nothing here says what is in it.

    stack.py check ROOT    whether root has set up a broker and a compose file of the version of the checkout ROOT's, on an
                           Engine that will do (STK-09, STK-15): changes nothing
    stack.py fit ROOT      of what the user's executor is to have mounted, a JSON list on its input (interfaces/driver/host/mounted.py's), that which root's program will
                           take, on its output, each with `inside`: whether another of them has it mounted; of the others a warning, or why install.sh stops (USR-20)
    stack.py build ROOT    the host image, `claude-sandbox-host`, unless there is one of the same inputs (STK-05)
    stack.py up ROOT       the stack brought up by the options on its input, {mounts, environment} (STK-28); then earlier host
                           images that no container uses, removed (STK-06, STK-13)
    stack.py ready ROOT    once every container of the stack says that it is ready, for READY s at most (STK-06)

Exit status 1, and why on standard error, where it cannot. The standard library alone.
"""
from __future__ import annotations

import hashlib
import json
import os
import pwd
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for common.host and this package
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.host import Die, ok, refuse, say, warn  # noqa: E402
from orchestration.host import PortError, docker, runtime  # noqa: E402
from orchestration.host.image import HOST_LABEL, HOST_REPOSITORY, LABEL, OWNER  # noqa: E402

COMPONENT = "install.sh"  # who speaks (LOG-03)
TEMPLATE = "src/broker/compose.yml"
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
OWNS = ("/etc", "/opt", "/opt/claude-sandbox", "/opt/venv", "/root", "/run", "/usr", "/usr/bin", "/usr/lib", "/usr/local", "/usr/sbin", "/usr/share", "/var", "/var/lib",
        "/bin", "/lib", "/sbin")  # what each image of Debian's has, or the host image: told before it is built; what else it has root's program finds (SEC-122)
READY = 60  # seconds the containers have to be ready
LOOK = 1.0  # seconds between two looks at them
ENGINE = (28, 0)  # Docker's oldest (STK-15)
RECIPE = Path(__file__).with_name("host-image.Dockerfile")
CODE = ("Dockerfile", ".dockerignore", "src", "agents", "plugins", "drivers")  # what an agent's image is built from, and the drivers
TESTS = "\nsrc/**/tests/\ndrivers/*/tests/\n"  # beside what .dockerignore leaves out
# Where systems keep the authorities they trust (STK-16): the first there is.
STORES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]+")


# --- what root set up (STK-09, STK-15) ------------------------------------------------------------------

def template(root: Path) -> str:
    return (root / TEMPLATE).read_text()


def check(root: Path) -> None:
    """Die where the stack cannot be brought up as this checkout needs it."""
    def again(why: str) -> Die:
        name = pwd.getpwuid(os.getuid()).pw_name
        return Die(f"{why}: have the host set up as root, then run ./install.sh again:\n"
                   f"   run: sudo {shlex.quote(f'{root}/install-host.sh')} --user {shlex.quote(name)}")
    if docker.broker_socket() is None:
        raise again("there is no Docker broker for you, which brings the sandbox's containers up")
    try:
        said = docker.stack("status")
    except runtime.Refused as e:  # no compose file, one that is not root's alone, or a broker from before there was a stack
        raise again(f"the sandbox's containers are not set up ({str(e).removeprefix('refused: ')})") from None
    found = VERSION.search(template(root))
    if said["template"] != (int(found[1]) if found else None):
        raise again(f"the sandbox's containers are set up from another version of {TEMPLATE} (version {said['template']}) than this checkout's "
                    f"({found[1] if found else 'none'})")
    engine = re.match(r"(\d+)\.(\d+)", said["docker"])
    if engine is None or (int(engine[1]), int(engine[2])) < ENGINE:
        raise Die(f"Docker Engine {said['docker']} is too old: the sandboxes need {'.'.join(map(str, ENGINE))} or later. "
                  "Upgrade it (https://docs.docker.com/engine/install/) and run ./install.sh again")


# --- the host image (STK-05, STK-16) ----------------------------------------------------------------------

def packages(root: Path) -> list[str]:
    """The Debian packages the plugins' and the agents' manifests name in `hostPackages`."""
    found = set()
    for file in [*sorted(root.glob("plugins/*/plugin.json")), *sorted(root.glob("agents/*/agent.json"))]:
        try:
            named = json.loads(file.read_text()).get("hostPackages", [])
        except (OSError, ValueError, AttributeError) as e:
            raise Die(f"{file}: no manifest to read ({e})") from None
        if not isinstance(named, list) or not all(isinstance(p, str) and PACKAGE.fullmatch(p) for p in named):
            raise Die(f"{file}: hostPackages is a list of Debian packages' names, not {json.dumps(named)}")
        found |= set(named)
    return sorted(found)


def lay_out(root: Path, into: Path) -> None:
    """The image's context in `into`: the recipe, the checkout's code less what .dockerignore leaves out and the tests, the Python
    environment's lock and the host's certificate authorities."""
    shutil.copyfile(RECIPE, into / "Dockerfile")
    rules = docker.ignore_rules((root / ".dockerignore").read_text() + TESTS)
    code = into / "checkout"
    code.mkdir()
    for name in CODE:
        source = root / name
        if source.is_file():
            shutil.copy(source, code / name)
            continue
        source = source.resolve()
        for top, folders, files in os.walk(source):
            under = Path(name) / Path(top).relative_to(source)
            folders[:] = [f for f in folders if not docker.ignored((under / f).as_posix(), rules)]
            (code / under).mkdir()
            for one in [*files, *(f for f in folders if os.path.islink(os.path.join(top, f)))]:
                if not docker.ignored((under / one).as_posix(), rules):
                    shutil.copy(os.path.join(top, one), code / under / one, follow_symlinks=False)
    (into / "environment").mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(root / name, into / "environment" / name)
    (into / "certificates").mkdir()
    store = next((s for s in STORES if os.path.isfile(s)), None)
    (into / "certificates/host.crt").write_bytes(Path(store).read_bytes() if store else b"")


def digest(context: Path, args: dict) -> str:
    """Of all the image is made of: the same digest, the same image. The files' times are no part of it."""
    h = hashlib.sha256(json.dumps(args, sort_keys=True).encode())
    for path in sorted(p for p in context.rglob("*") if p.is_symlink() or not p.is_dir()):
        what = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
        mode = "link" if path.is_symlink() else oct(path.stat().st_mode & 0o777)
        h.update(f"{path.relative_to(context).as_posix()}\0{mode}\0".encode() + hashlib.sha256(what).digest())
    return h.hexdigest()


def commit(root: Path) -> str:
    """The commit of the checkout; `unknown` where git does not say."""
    done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return done.stdout.strip() or "unknown"


def named(images: list) -> dict | None:
    """The image the stack runs, among `images`."""
    return next((i for i in images if f"{HOST_REPOSITORY}:latest" in i["names"]), None)


def build(root: Path) -> None:
    me = pwd.getpwuid(os.getuid())
    args = {"HOST_PACKAGES": " ".join(packages(root)), "USER_NAME": me.pw_name, "USER_UID": str(me.pw_uid), "USER_GID": str(me.pw_gid),
            "USER_HOME": os.path.normpath(me.pw_dir)}
    port = runtime.Runtime()
    with tempfile.TemporaryDirectory(prefix="claude-sandbox-host-") as folder:
        context = Path(folder)
        lay_out(root, context)
        inputs = digest(context, args)
        there = named(port.ask("image.list", {"name": HOST_REPOSITORY}))
        if there is not None and there["labels"].get(LABEL) == inputs:
            ok(f"{HOST_REPOSITORY} (nothing it is built from has changed)")
            return
        (context / "commit").write_text(commit(root) + "\n")
        say(f"  🔨 Building {HOST_REPOSITORY}, which the sandbox's containers run")
        status = port.attached("image.build", {"name": HOST_REPOSITORY, "context": str(context), "args": args,
                                               "labels": {LABEL: inputs, HOST_LABEL: "1"}})
    if status:
        raise Die(f"the host image {HOST_REPOSITORY} was not built (exit status {status}): see what its build said above; the services run on as they are")
    ok(f"{HOST_REPOSITORY} (built)")


# --- the stack (STK-06, STK-13, STK-28) ------------------------------------------------------------------------

def unfit(m: dict) -> str | None:
    """Why root's program would not take that mount (SEC-109, SEC-122), as far as it can be told here."""
    if m["path"] in OWNS or m["path"].startswith(("/opt/claude-sandbox/", "/opt/venv/")):
        return "the sandbox's image has something of its own there"
    return m.get("why") or docker.unfit(m["path"], m["source"], m["write"], os.path.normpath(os.environ["HOME"]))


def left_out(m: dict, why: str) -> None:
    """USR-20: a mount that cannot be: Die where `--mount` names it, else a warning."""
    if m["named"]:
        raise Die(f"--mount {m['path']}: {why}")
    warn(COMPONENT, f"{m['path']}, which your settings name, is not mounted: {why}. A run that needs it is refused.")


def inside(m: dict, mounts: list[dict]) -> bool:
    """Whether another of the mounts has it at its place already: mounted again to read alone, it could not be written any more. What `--mount` names is mounted all the same."""
    return not m["write"] and not m["named"] and any(m["path"].startswith(o["path"] + "/") and m["source"] == o["source"] + m["path"][len(o["path"]):] for o in mounts)


def fit(root: Path) -> None:
    given, taken = json.load(sys.stdin), []
    for m in given:
        if why := unfit(m):
            left_out(m, why)
        else:
            taken.append(m)
    json.dump([{**m, "inside": inside(m, taken)} for m in taken], sys.stdout)


def up(root: Path) -> None:
    options = json.load(sys.stdin)
    mounts, first = options["mounts"], None
    while True:
        now = [m for m in mounts if not inside(m, mounts)]
        first = first or now
        try:
            docker.stack("up", {"environment": options["environment"], "mounts": [{k: m[k] for k in ("path", "source", "write")} for m in now]})
            break
        except runtime.Refused as e:  # what only root's program can tell, by the image: nothing was changed
            m = next((m for m in now if repr(m["path"]) in str(e)), None)
            if m is None:
                raise
            left_out(m, str(e).removeprefix("refused: "))
            mounts = [o for o in mounts if o is not m]
    for m in now:
        if m not in first:  # it was inside one that root's program left out
            ok(f"{m['path']} (read alone)")
    ok("the containers (claude-sandbox-stack.service)")
    try:
        tidy()
    except PortError as e:
        warn(COMPONENT, f"earlier host images not removed: {e}; they are tried again the next time")


def ready(root: Path) -> None:
    until = time.monotonic() + READY
    while left := [name for name, c in docker.stack("status")["containers"].items() if not c["ready"]]:
        if time.monotonic() >= until:
            raise Die(f"not every container of the sandbox's is ready within {READY} s:" + "".join(
                f"\n   {name}: see systemctl status claude-sandbox-stack.service, sudo journalctl -t claude-sandbox-{name}" for name in left))
        time.sleep(LOOK)
    ok("every container is ready")


def tidy() -> None:
    """STK-13, INST-135: the user's earlier host images removed, which no container uses: the runtime keeps one that is used."""
    port, mine = runtime.Runtime(), str(os.getuid())
    images = [i for i in port.ask("image.list", {"built": True}) if HOST_LABEL in i["labels"] and i["labels"].get(OWNER, mine) == mine]
    now = named(images)
    if now is not None and (old := [i["id"] for i in images if i["id"] != now["id"]]):
        port.ask("image.remove", {"ids": old})


def main(argv: list[str]) -> int:
    steps = {"check": check, "fit": fit, "build": build, "up": up, "ready": ready}
    if len(argv) != 2 or argv[0] not in steps:
        say(__doc__, file=sys.stderr)
        return 2
    try:
        steps[argv[0]](Path(argv[1]))
    except Die as e:
        return refuse(e, COMPONENT)
    except (PortError, OSError) as e:
        return refuse(Die(str(e)), COMPONENT)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
