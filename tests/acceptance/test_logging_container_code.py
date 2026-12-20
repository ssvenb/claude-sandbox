"""Acceptance tests of REQUIREMENTS.md › Logging › Shell scripts for the container shell scripts,
checked over the checkout's source tree (LOG-42, LOG-43; the helper's behaviour: src/common's
test_container_output.py; the interfaces' loading of it and a dying stage: src/interfaces').

A container shell script (REQUIREMENTS.md's definition) is a shell script that runs in a run's
container or a sibling container: the core's container side (each `container/` directory under
`src/`), and a plugin's or an agent's `root-init.sh`, `agent-init.sh`, `launch.sh` and the scripts of
its `container/` and `bin/` directories; a plugin's or an agent's `install.sh` is none. A shell
script is a `.sh` file or one whose `#!` line names a shell."""
import re
from pathlib import Path

from support.harness import REPO

HELPER = REPO / "src/common/container/output.sh"
STAGES = ("root-init.sh", "agent-init.sh", "launch.sh")
SKIP = {"tests", "node_modules", "__pycache__", "dist"}
DEFINES = re.compile(r"^\s*(?:function\s+)?(warn|die)\s*\(\s*\)", re.M)
CALLS = re.compile(r"(?:^|[;&|{(!]|\b(?:then|else|do)\b)\s*(warn|die)\s", re.M)
# A line of its own starting with the mark: at the start of a quoted string, after a \n in one, or a
# here-document's line.
OWN_LINE = re.compile(r"(?:^|[\"']|\\n)\s*(⚠️|❌)")
PREFIX = r'(?:\$\{SANDBOX_LIB:-/usr/local/lib/sandbox\}|\$SANDBOX_LIB|\$\{SANDBOX_LIB\})'
LIBRARY = r"(?:common/container/output\.sh|interfaces/plugin/container/plugins\.sh|interfaces/agent/container/agents\.sh)"
LOADS = re.compile(rf'^\s*(?:\.|source)\s+"?{PREFIX}/{LIBRARY}"?\s*$', re.M)
DEFAULT = re.compile(r'^\s*(?:export\s+)?SANDBOX_LIB="?\$\{SANDBOX_LIB:-/usr/local/lib/sandbox\}"?\s*$', re.M)
SOURCED = re.compile(r"^\s*(?:\.|source)\s+(\S+)", re.M)


def is_shell(f: Path) -> bool:
    if f.suffix == ".sh":
        return True
    try:
        first = f.open("rb").readline().decode(errors="replace")
    except OSError:
        return False
    return first.startswith("#!") and re.search(r"\b(sh|bash|dash)\b", first) is not None


def container_scripts() -> list[Path]:
    found = set()
    for f in (REPO / "src").rglob("*"):
        parts = set(f.relative_to(REPO).parts)
        if f.is_file() and "container" in parts and not parts & SKIP and is_shell(f):
            found.add(f)
    for top in ("plugins", "agents"):
        for f in (REPO / top).rglob("*"):
            rel = f.relative_to(REPO / top).parts
            if not f.is_file() or set(rel) & SKIP or f.name == "install.sh":
                continue
            if (f.name in STAGES or {"container", "bin"} & set(rel[:-1])) and is_shell(f):
                found.add(f)
    return sorted(found - {HELPER})


def code(text: str) -> str:
    """The script without its comment lines."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def rel(f: Path) -> str:
    return str(f.relative_to(REPO))


def test_the_container_shell_scripts_are_found():
    """The definition's scripts are there to check: the stage scripts, the interfaces' libraries, the
    plugins' tools (dev-server's demo-server, LOG-42's example)."""
    names = {rel(f) for f in container_scripts()}
    for expected in ("src/interfaces/plugin/container/plugins.sh", "plugins/ca-certs/root-init.sh",
                     "plugins/dev-server/bin/demo-server", "agents/deepseek/launch.sh"):
        assert expected in names, f"{expected} is not among the container shell scripts found"


# --- LOG-43 ------------------------------------------------------------------------------------------

def test_LOG_43_no_container_shell_script_but_the_helper_defines_warn_or_die():
    """LOG-43: no container shell script but src/common/container/output.sh defines a function named
    warn or die."""
    found = [f"{rel(f)}: {m.group(1)}()" for f in container_scripts() for m in DEFINES.finditer(code(f.read_text()))]
    assert not found, "LOG-43: warn or die of their own:\n" + "\n".join(found)


def test_LOG_43_no_container_shell_script_writes_a_warning_or_refusal_line_itself():
    """LOG-43: no container shell script writes a line starting with ⚠️ or ❌ other than through warn
    and die (no `echo "⚠️  …"`, `printf '❌ …'`, nor such a line in a here-document)."""
    found = []
    for f in container_scripts():
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if not line.lstrip().startswith("#") and OWN_LINE.search(line):
                found.append(f"{rel(f)}:{n} {line.strip()[:110]}")
    assert not found, "LOG-43: ⚠️/❌ lines written past warn and die:\n" + "\n".join(found)


# --- LOG-42 ------------------------------------------------------------------------------------------

def standalone(f: Path) -> bool:
    """Runs on its own, not loaded by a stage: a `#!` line, and no stage script or library (the
    interfaces' and services' libraries under src/ are sourced; a stage script is sourced)."""
    return f.read_bytes().startswith(b"#!") and f.name not in STAGES


def warns_or_dies(text: str) -> bool:
    body = code(text)
    return bool(CALLS.search(body) or OWN_LINE.search(body))


def test_LOG_42_each_standalone_container_script_that_warns_or_dies_loads_the_helper_from_SANDBOX_LIB():
    """LOG-42: each container shell script that runs on its own (a plugin's tool such as
    dev-server's demo-server) and warns or dies loads the container helper from
    ${SANDBOX_LIB:-/usr/local/lib/sandbox}, directly or through plugins.sh or agents.sh."""
    found = []
    for f in container_scripts():
        text = f.read_text()
        if not standalone(f) or not warns_or_dies(text):
            continue
        loads = LOADS.search(code(text))
        if loads and "${SANDBOX_LIB:-" not in loads.group(0) and not DEFAULT.search(text):
            loads = None  # $SANDBOX_LIB with no default of /usr/local/lib/sandbox
        if not loads:
            found.append(rel(f))
    assert not found, "LOG-42: warn or die without loading ${SANDBOX_LIB:-/usr/local/lib/sandbox}'s helper:\n" + "\n".join(found)


def test_LOG_42_no_container_script_loads_the_helper_from_a_copy_or_a_path_of_its_own():
    """LOG-42: what a container shell script sources of output.sh is $SANDBOX_LIB's (default
    /usr/local/lib/sandbox), never a copy or another path."""
    found = []
    for f in container_scripts():
        for m in SOURCED.finditer(code(f.read_text())):
            target = m.group(1).strip("'\"")
            if target.endswith("output.sh") and not re.fullmatch(rf"{PREFIX}/common/container/output\.sh", target):
                found.append(f"{rel(f)}: . {target}")
    assert not found, "LOG-42: the helper loaded from elsewhere:\n" + "\n".join(found)
