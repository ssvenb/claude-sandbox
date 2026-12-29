#!/usr/bin/env python3
"""install.sh's and run.sh's part of the stack, through the runtime port (ARCHITECTURE.md › The stack, One image for each trust boundary): a program,
run as the user with the system's `python3 -I`, since the runtime is layer 2's to ask. The stack itself root's broker brings up,
from root's compose file (src/broker/stack.py); nothing here says what is in it.

    stack.py check ROOT    whether root has set up a broker and a compose file of the version of the checkout ROOT's, on an
                           Engine that will do (STK-09, STK-15): changes nothing
    stack.py options ROOT  what the drivers' flags on its input say about the stack, {without: the drivers skipped, given: {option: {flag, values}}, flags}, as root's program
                           takes it, on its output, {options: {without, flags, certificates, images, authorities, and how the published driver is reached, under its name}, flags: those of the last run}
                           (STK-28, INST-161): the images' digests where ROOT is what CI's archive was unpacked to (STK-05), none in a clone; the authorities that the host trusts now (STK-16) and the certificates that were added to it by hand (STK-37); or why install.sh stops: each value is looked at here, its files and variables read, before anything is changed
    stack.py build ROOT    in a clone each image that the stack is to run, unless there is one of the same inputs (STK-39): the sandbox's own (STK-38), and each of a driver's own that has a recipe in
                           its manifest (CMP-14), but for the drivers left out, {without} on its input
    stack.py up ROOT       the stack brought up by the options on its input, {without, certificates, environment, flags, images, authorities} and the published driver's (STK-28); then earlier
                           ones of these images that no container uses, removed (STK-06, STK-13)
    stack.py ready ROOT    once every container of the stack says that it is ready, for READY s at most (STK-06)
    stack.py token NAME    the driver's token, on its output, for run.sh, which is called NAME: as root's broker gives it to whose process this is (SEC-125)
    stack.py export NAME   all that the user has entered, one JSON object on its output, likewise (CFG-31): it holds secrets, and is written nowhere else
    stack.py import NAME   such an object, on its input, handed to the sandbox: what was put there, a JSON list, or why nothing was (CFG-30, CFG-32)

Exit status 1, and why on standard error, where it cannot. The standard library alone.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import pwd
import re
import shlex
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __name__ == "__main__":  # run as a script: src, for common.host and this package
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from common.host import Die, ok, refuse, say, warn  # noqa: E402
from orchestration.host import PortError, docker, docker_stack, runtime  # noqa: E402
from orchestration.host.image import HOST_LABEL, LABEL, OF_THE_SANDBOX, OWNER  # noqa: E402

COMPONENT = "install.sh"  # who speaks (LOG-03)
TEMPLATE = "src/broker/compose.yml"
VERSION = re.compile(r"^x-claude-sandbox-version:\s*(\d+)\s*$", re.M)
READY = 60  # seconds the containers have to be ready
LOOK = 1.0  # seconds between two looks at them
ENGINE = (28, 0)  # Docker's oldest (STK-15)
RECIPE = Path(__file__).with_name("images.Dockerfile")
LISTED = "images.json"  # in what the archive was unpacked to: {image: its digest} (STK-05)
# Where systems keep the authorities they trust (STK-16): the first there is.
STORES = ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem")
CERTIFICATES = Path("/usr/local/share/ca-certificates")  # where root adds one by hand (STK-37)
DRIVERS = "drivers"  # each one's manifest, driver.json, says which containers it has, and the recipe of an image of its own (CMP-14)
NOT_PAGES = {"node_modules", "dist", "tests", "spec", "README.md", "__pycache__"}  # what an image of a driver's takes nothing of (CMP-13)
IMPORTED = re.compile(r"""\bfrom\s+['"](\.\./[^'"]+)['"]""")  # what a web part takes from beside its folder
# How the driver that is published is reached where no flag says otherwise (stack.py of root's), and the variables that the sign-in's secrets are in.
LOOPBACK = {"address": "127.0.0.1", "port": 8787, "names": [], "demo_ports": False}
SIGN_IN = {"port": 4180, "domain": "levatioai.com", "flags": [], "names": []}
CLIENT = {"client_id": "OAUTH2_PROXY_CLIENT_ID", "client_secret": "OAUTH2_PROXY_CLIENT_SECRET", "cookie_secret": "OAUTH2_PROXY_COOKIE_SECRET"}
PACKAGE = re.compile(r"[a-z0-9][a-z0-9+.-]+")
TOKEN = re.compile(r"driver\.[0-9a-f]{64}")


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
        said = docker_stack.stack("status")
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


# --- the sandbox's own images (STK-38, STK-39) -------------------------------------------------------------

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


def lay_out(root: Path, into: Path, image: str) -> None:
    """The image's context in `into`: the recipe, what the image holds of the checkout (contents.py) and the Python environment's lock. Of a file's mode that it is a program alone, whatever
    the clone was made with: whoever the container runs as reads it."""
    from orchestration.host import contents  # in a clone alone
    shutil.copyfile(RECIPE, into / "Dockerfile")
    for file in contents.files(root, image):
        at = into / "checkout" / file
        at.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / file, at, follow_symlinks=False)
        if not at.is_symlink():
            at.chmod(0o755 if os.stat(root / file).st_mode & 0o100 else 0o644)
    for folder in (into / "checkout", *(f for f in (into / "checkout").rglob("*") if f.is_dir() and not f.is_symlink())):
        folder.chmod(0o755)
    (into / "environment").mkdir()
    for name in ("pyproject.toml", "uv.lock"):
        shutil.copyfile(root / name, into / "environment" / name)


def authorities() -> str:
    """What the host's system store of certificate authorities holds, as text (STK-16); nothing where it has none."""
    store = next((s for s in STORES if os.path.isfile(s)), None)
    return in_pem(Path(store).read_bytes()).decode(errors="replace") if store else ""


def in_pem(bundle: bytes) -> bytes:
    """The bundle with each certificate that it holds in DER as PEM: update-ca-certificates joins the files that were added to the host as they are, whatever their form (STK-45)."""
    at = 0
    while (at := bundle.find(b"0\x82", at)) >= 0:  # how a certificate in DER begins, its length in the two bytes after; no text has it
        der = bundle[at:at + 4 + int.from_bytes(bundle[at + 2:at + 4], "big")]
        try:
            ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT).load_verify_locations(cadata=der)
        except ssl.SSLError:  # it is none
            at += 1
            continue
        pem = ssl.DER_cert_to_PEM_cert(der).encode()
        bundle = bundle[:at] + pem + bundle[at + len(der):]
        at += len(pem)
    return bundle


def certificates(into: Path) -> None:
    """The host's authorities, an empty file where it has no store: for the steps of a build that fetch something, and in no layer (STK-39)."""
    (into / "certificates").mkdir()
    (into / "certificates/host.crt").write_text(authorities())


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


def named(images: list, name: str) -> dict | None:
    """The image of that name that the stack runs, among `images`."""
    return next((i for i in images if f"{name}:latest" in i["names"]), None)


def built(root: Path, name: str, what: str, context: Path, args: dict, labels: dict, target: str | None = None) -> None:
    """The image `name` of what is laid out in `context`, unless there is one of the same. The commit and the host's authorities are put beside it, and make it no other."""
    port, inputs = runtime.Runtime(), digest(context, args)
    there = named(port.ask("image.list", {"name": name}), name)
    if there is not None and there["labels"].get(LABEL) == inputs:
        ok(f"{name} (nothing it is built from has changed)")
        return
    (context / "commit").write_text(commit(root) + "\n")
    certificates(context)
    say(f"  🔨 Building {name}, {what}")
    if status := port.attached("image.build", {"name": name, "context": str(context), "args": args, "labels": {LABEL: inputs, **labels}, **({"target": target} if target else {})}):
        raise Die(f"the image {name} was not built (exit status {status}): see what its build said above; the sandbox's containers run on as they are")
    ok(f"{name} (built)")


def build(root: Path, image: str) -> None:
    """One image, by its name: of the sandbox's own, or of a driver's own that has a recipe. CI builds each by this too (.github/images.py)."""
    with tempfile.TemporaryDirectory(prefix=f"{image}-") as folder:
        context = Path(folder)
        if image not in OF_THE_SANDBOX:
            lay_out_pages(root, context, image)
            built(root, image, "which hands out the web pages", context, {}, {HOST_LABEL: image})
            return
        from orchestration.host import contents
        its = contents.described()[image]
        lay_out(root, context, image)
        built(root, image, its["what"], context, {"HOST_PACKAGES": " ".join(packages(root))} if its.get("hostPackages") else {}, {HOST_LABEL: image}, its["target"])


def build_all(root: Path) -> None:
    left_out = json.load(sys.stdin)["without"]
    for image in (*OF_THE_SANDBOX, *(c["image"] for name, one in docker_stack.root_stack.manifests(root / DRIVERS).items() if name not in left_out for c in one["containers"].values() if "recipe" in c)):
        build(root, image)


# --- an image of a driver's own (CMP-14) ------------------------------------------------------------------------

def recipe_of(root: Path, image: str) -> tuple[Path, list[str]]:
    """The recipe of an image that a driver's container runs, and what of the checkout it is built from, as the container has them in its driver's manifest."""
    for driver, manifest in docker_stack.root_stack.manifests(root / DRIVERS).items():
        for c in manifest["containers"].values():
            if c.get("image") == image and "recipe" in c:
                return root / DRIVERS / driver / c["recipe"], c.get("takes", [])
    raise Die(f"no driver's manifest has a container of the image {image} with a recipe")


def lay_out_pages(root: Path, into: Path, image: str) -> None:
    """Its context in `into`: the recipe, what the pages are built from, where the checkout has it, and what lies beside the recipe, which says how they are handed out."""
    recipe, takes = recipe_of(root, image)
    for file in recipe.parent.iterdir():
        shutil.copyfile(file, into / file.name)
    for pattern in takes:
        for source in sorted(root.glob(pattern)):
            shutil.copytree(source, into / "checkout" / source.relative_to(root), ignore=lambda at, names: NOT_PAGES & {*names})
    code = into / "checkout"
    for part in [p for p in sorted(code.glob("*/*/*/**/*")) if p.suffix in (".ts", ".tsx")]:
        for named_ in IMPORTED.findall(part.read_text()):
            wanted = Path(os.path.normpath(part.parent / named_))
            if not wanted.exists() and wanted.is_relative_to(code) and (beside := root / wanted.relative_to(code)).is_file():
                wanted.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(beside, wanted)


# --- what install.sh was asked for of the stack (STK-28) --------------------------------------------------------

def listed(root: Path) -> dict:
    """STK-05: {image: its digest} in what the archive was unpacked to; none in a clone."""
    try:
        return json.loads((root / LISTED).read_text())
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Die(f"{root / LISTED}, the archive's list of its images, cannot be read ({e}): unpack the archive anew") from None


def options(root: Path) -> None:
    asked = json.load(sys.stdin)
    try:
        drivers = docker_stack.root_stack.of_the_drivers(docker_stack.root_stack.manifests(root / DRIVERS))
    except docker_stack.root_stack.Refused as e:  # SEC-146
        raise Die(str(e)) from None
    found, shown = {"without": [name for name in asked["without"] if name in drivers["containers"]], "flags": asked["flags"], "images": listed(root), "authorities": authorities(), "certificates": added(CERTIFICATES)}, (drivers["published"] or {}).get("driver")
    if shown and shown not in found["without"]:
        found[shown] = reached(root, {option.removeprefix(f"{shown}."): its for option, its in asked["given"].items() if option.startswith(f"{shown}.")})
    json.dump({"options": found, "flags": docker_stack.stack("status")["options"].get("flags") or []}, sys.stdout)


def added(folder: Path) -> dict:
    """STK-37: {path below it: base64} of each file in that directory and those in it; Die where they are more than root's program takes."""
    found = {}
    for file in sorted(folder.rglob("*")):
        if file.is_file():
            try:
                found[file.relative_to(folder).as_posix()] = file.read_bytes()
            except OSError as e:
                raise Die(f"{file}: it cannot be read ({e.strerror}), and the sandbox is handed each certificate in {folder}") from None
    held, most = sum(map(len, found.values())), docker_stack.root_stack.MOST
    if held > most:
        raise Die(f"the certificates in {folder} hold {held / 1024:.1f} KiB together, and the sandbox takes {most >> 10} KiB at most: leave there those alone that it needs, and run ./install.sh again")
    return {name: base64.b64encode(data).decode() for name, data in found.items()}


def reached(root: Path, given: dict) -> dict:
    """Where and how the web UI is reached: what was given of the published driver's option, over what it is without; Die naming the flag whose value is not to be."""
    given = {field.removeprefix("sign_in.") if field.startswith("sign_in.") else f"/{field}": its for field, its in given.items()}
    behind = "host" in given
    if not behind and (alone := next((its["flag"] for field, its in given.items() if not field.startswith("/")), None)):
        raise Die(f"{alone} is the sign-in's, which is not asked for")
    if ("tls_cert" in given) != ("tls_key" in given):
        raise Die(f"{given['tls_cert' if 'tls_cert' in given else 'tls_key']['flag']} is given alone: a certificate and its key go together")
    if behind and "/port" in given:
        warn(COMPONENT, f"{given.pop('/port')['flag']} is ignored: with the sign-in the web UI is published at the sign-in's port alone.")
    if behind and "/names" in given:
        given["names"] = given.pop("/names")
    found = dict(SIGN_IN if behind else LOOPBACK)
    for field, its in given.items():
        field, value = field.removeprefix("/"), its["values"][-1]
        if field == "port":
            found[field] = int(value) if re.fullmatch("[0-9]{1,5}", value) else value
        elif field in ("names", "flags"):
            found[field] = [*found[field], *its["values"]]
        elif field == "address":
            found[field], found["demo_ports"] = at_host(value, its["flag"])
            if found[field] != value:
                found["names"] = [value, *found["names"]]  # its links and what it accepts keep the name
        elif field in ("tls_cert", "tls_key"):
            found[field] = held(value, its["flag"])
        else:
            found[field] = value
    if behind:
        found.update(client(given["host"]["flag"]))
        found = {"sign_in": found}
    if why := docker_stack.root_stack.unfit_reached(found, docker_stack.root_stack.own_ports(template(root))):
        its = given.get(why[0].removeprefix("sign_in.")) or given.get(f"/{why[0]}")
        raise Die(f"{its['flag'] if its else why[0]}: {why[1]}")
    return found


def at_host(name: str, flag: str) -> tuple[str, bool]:
    """(the address of this machine's that a name or an address leads to, whether it is off loopback); Die where it leads to none."""
    try:
        found = list(dict.fromkeys(i[4][0] for i in socket.getaddrinfo(name.strip("[]"), None, type=socket.SOCK_STREAM)))
    except (OSError, UnicodeError):
        found = []
    here = [a for a in sorted(found, key=lambda a: ":" in a) if docker_stack.root_stack.is_there(a)]
    if not here:
        raise Die(f"{flag} {name}: " + (f"{', '.join(found)} is no address of this machine's" if found else "it leads to no address") + ": name one it has")
    return here[0], not ipaddress.ip_address(here[0]).is_loopback


def held(file: str, flag: str) -> str:
    """What the file holds now."""
    try:
        return Path(file).read_text()
    except (OSError, ValueError) as e:
        raise Die(f"{flag} {file}: it cannot be read ({getattr(e, 'strerror', None) or e})") from None


def client(flag: str) -> dict:
    """The OAuth client and the cookie's secret, of this process's environment, which sets nothing else of oauth2-proxy's."""
    if other := next((name for name in os.environ if name.startswith("OAUTH2_PROXY_") and name not in CLIENT.values()), None):
        raise Die(f"{other} is set, and with {flag} no variable of oauth2-proxy's but {', '.join(CLIENT.values())} is let through: unset it")
    if missing := next((name for name in CLIENT.values() if not os.environ.get(name)), None):
        raise Die(f"{missing} is not set: {flag} takes the OAuth client from {', '.join(CLIENT.values())}")
    return {field: os.environ[name] for field, name in CLIENT.items()}


# --- the stack (STK-06, STK-13, STK-28) ------------------------------------------------------------------------

def up(root: Path) -> None:
    docker_stack.stack("up", json.load(sys.stdin))
    ok("the containers (claude-sandbox-stack.service)")
    try:
        tidy()
    except PortError as e:
        warn(COMPONENT, f"earlier images not removed: {e}; they are tried again the next time")


def ready(root: Path) -> None:
    until = time.monotonic() + READY
    while left := [name for name, c in docker_stack.stack("status")["containers"].items() if not c["ready"]]:
        if time.monotonic() >= until:
            raise Die(f"not every container of the sandbox's is ready within {READY} s:" + "".join(
                f"\n   {name}: see systemctl status claude-sandbox-stack.service, sudo journalctl -t claude-sandbox-{name}" for name in left))
        time.sleep(LOOK)
    ok("every container is ready")


def token(_) -> None:
    """SEC-125: nothing else is said of an answer that is no token."""
    try:
        found = docker_stack.stack("token")
    except (PortError, ValueError, TypeError) as e:  # an answer that is not the broker's
        raise Die(f"the Docker broker gives no token, by which the sandbox's services know you ({str(e).removeprefix('refused: ')}): run ./install.sh") from None
    if not isinstance(found, str) or not TOKEN.fullmatch(found):
        raise Die("the Docker broker's answer is no token, by which the sandbox's services know you: run ./install.sh")
    sys.stdout.write(found)


def handed(op: str, args: dict, kind: type):
    """What the broker answers to that operation for run.sh, one of that type."""
    try:
        found = docker_stack.stack(op, args)
    except PortError as e:
        raise Die(str(e).removeprefix("refused: ")) from None
    if not isinstance(found, kind):
        raise Die(f"the Docker broker's answer is no {op}: run ./install.sh")
    return found


def export(_) -> None:
    json.dump(handed("export", {}, dict), sys.stdout)


def import_(_) -> None:
    json.dump(handed("import", {"what": json.load(sys.stdin)}, list), sys.stdout)


def tidy() -> None:
    """STK-13, INST-135: the user's earlier ones of the stack's images removed, which no container uses: the runtime keeps one that is used."""
    port, mine, old = runtime.Runtime(), str(os.getuid()), []
    images = [i for i in port.ask("image.list", {"built": True}) if HOST_LABEL in i["labels"] and i["labels"].get(OWNER, mine) == mine]
    for name in {i["labels"][HOST_LABEL] for i in images}:
        its = [i for i in images if i["labels"][HOST_LABEL] == name]
        if now := named(its, name):
            old += [i["id"] for i in its if i["id"] != now["id"]]
    if old:
        port.ask("image.remove", {"ids": old})


def main(argv: list[str]) -> int:
    steps = {"check": check, "options": options, "build": build_all, "up": up, "ready": ready, "token": token, "export": export, "import": import_}
    if len(argv) != 2 or argv[0] not in steps:
        say(__doc__, file=sys.stderr)
        return 2
    speaks = argv[1] if argv[0] in ("token", "export", "import") else COMPONENT
    try:
        steps[argv[0]](Path(argv[1]))
    except Die as e:
        return refuse(e, speaks)
    except (PortError, OSError) as e:
        return refuse(Die(str(e)), speaks)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
