"""The architecture, as rules a test holds the code to (README: "Architecture").

    5  the driver interface        src/interfaces/driver          drivers/<name> are written against it
    4  the plugin interface        src/interfaces/plugin          plugins/<name> are written against it
       the agent interface         src/interfaces/agent           agents/<name> are written against it
    3  services                    src/services/<name>
    2  Docker orchestration        src/orchestration
    1  the broker                  src/broker

A layer uses only the one below it; layers 4 and 5 may use layer 2 as well, and nothing but layer
2 uses the broker. Components of one layer do not use each other: no service another service, no
plugin another plugin or the agent, no agent a plugin, no driver another driver. A plugin, an
agent or a driver uses its own interface and what that interface may use; a driver, its interface
alone. Every core component keeps what runs on the host (host/) apart from what runs in the image
(container/), and only container/ directories are copied into the image.

"Uses" is what can be read off the code without running it: a Python import, a path to another
component's files (sourced, run or read), and a call of a shell function another component defines.
Comments and docstrings may name anything.
"""
from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

LAYER = {"broker": 1, "orchestration": 2, "interfaces/plugin": 4, "interfaces/agent": 4, "interfaces/driver": 5}
SERVICE_LAYER = 3
# What each kind of implementation is written against.
INTERFACE = {"plugins": "interfaces/plugin", "agents": "interfaces/agent", "drivers": "interfaces/driver"}
# Modules imported by their bare name, with their directory on sys.path, and whose they are.
FLAT_MODULES = {"sandbox_docker": "orchestration", "sandbox_api": "broker", "broker": "broker"}
CODE = {".py", ".sh", ".mjs", ""}  # "" : a script without an extension (bin/)


def layer(component: str):
    """A core component's layer; None for a plugin, an agent or a driver."""
    return SERVICE_LAYER if component.startswith("services/") else LAYER.get(component)


def allowed(user: str, used: str) -> bool:
    """Whether code of `user` may use `used` (both: components, as component_of names them)."""
    if user == used:
        return True
    kind = user.split("/")[0]
    if kind == "drivers":
        return used == INTERFACE[kind]
    if kind in INTERFACE:  # a plugin or an agent: its interface, and what that may use
        return used == INTERFACE[kind] or allowed(INTERFACE[kind], used)
    a, b = layer(user), layer(used)
    if a is None or b is None:  # nothing in the core uses a plugin, an agent or a driver
        return False
    return b == a - 1 or (a in (4, 5) and b == 2)


def component_of(path: str):
    """The component a file of the checkout belongs to, None for what is none's (the installers,
    the pages, the tests)."""
    parts = path.split("/")
    if "tests" in parts:
        return None
    if parts[0] == "src" and parts[1] in ("services", "interfaces"):
        return "/".join(parts[1:3]) if len(parts) > 3 else None  # src/interfaces/__init__.py is nobody's
    if parts[0] == "src" and len(parts) > 2:
        return parts[1]
    if parts[0] in INTERFACE and len(parts) > 2:
        return "/".join(parts[:2])
    return None


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    return [p for p in out.splitlines() if (REPO / p).is_file() and not (REPO / p).is_symlink()]


FILES = [p for p in tracked() if component_of(p) and Path(p).suffix in CODE]
COMPONENTS = sorted({component_of(p) for p in tracked() if component_of(p)})


# --- what a file uses ----------------------------------------------------------------------------

def is_python(path: str) -> bool:
    return path.endswith(".py") or (not Path(path).suffix and (REPO / path).read_text(errors="replace").startswith("#!/usr/bin/env python"))


def code_of(path: str, text: str) -> str:
    """The text without its comments: what is executed, sourced or named as a path."""
    if is_python(path):
        tree = ast.parse(text)
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
                first = node.body[0]
                if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                    docstrings.add(id(first.value))
        return "\n".join(n.value for n in ast.walk(tree)
                         if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings)
    comment = r"^\s*//.*$|\s//\s.*$" if path.endswith(".mjs") else r"^\s*#.*$|\s#\s.*$"
    return re.sub(comment, "", text, flags=re.M)


def imports_of(text: str) -> set[str]:
    """Every module a Python file imports, as it names it."""
    found = set()
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module)
            found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def component_of_module(module: str):
    parts = module.split(".")
    if parts[0] in FLAT_MODULES:
        return FLAT_MODULES[parts[0]]
    if parts[0] in ("services", "interfaces") and len(parts) > 1:
        return "/".join(parts[:2])
    return parts[0] if parts[0] in LAYER else None


# A path into a component: src/<component>/…, or as the image and the libraries name it
# (<component>/host/…, <component>/container/…), or a plugin's, an agent's or a driver's directory.
def path_patterns(components) -> dict[str, re.Pattern]:
    patterns = {}
    for c in components:
        kind, _, name = c.partition("/")
        if kind in INTERFACE:  # plugins/<name>, or as a stage names it: $PLUGIN_ROOT/<name>, $AGENT_ROOT/<name>
            root = rf"\$\{{?{kind[:-1].upper()}_ROOT\}}?\"?"
            patterns[c] = re.compile(rf"(?:(?<![\w-]){kind}|{root})/{re.escape(name)}(?![\w-])")
        else:
            patterns[c] = re.compile(rf"(?<![\w-])(?:src/{re.escape(c)}(?![\w-])|{re.escape(c)}/(?:host|container)(?![\w-]))")
    return patterns


def shell_functions(files) -> dict[str, str]:
    """Every public shell function the core defines, and the component that defines it."""
    owners = {}
    for path in files:
        if not path.startswith("src/") or not path.endswith(".sh"):
            continue
        for name in re.findall(r"^\s*([a-z][a-z0-9_]*)\(\)\s*\{", (REPO / path).read_text(), flags=re.M):
            assert owners.setdefault(name, component_of(path)) == component_of(path), \
                f"{name}() is defined by both {owners[name]} and {component_of(path)}"
    return owners


def uses(path: str, text: str, patterns, functions) -> dict[str, str]:
    """The components `path` uses besides its own: {component: how}."""
    own, found = component_of(path), {}
    code = code_of(path, text)
    if is_python(path):
        for module in sorted(imports_of(text)):
            used = component_of_module(module)
            if used:
                found.setdefault(used, f"imports {module}")
    else:
        defined = set(re.findall(r"^\s*([a-z][a-z0-9_]*)\(\)\s*\{", text, flags=re.M))
        for name in set(re.findall(r"[a-z][a-z0-9_]*", code)) - defined:
            if name in functions:
                found.setdefault(functions[name], f"calls {name}")
    for used, pattern in patterns.items():
        m = pattern.search(code)
        if m:
            found.setdefault(used, f"names the path {m.group(0)}")
    found.pop(own, None)
    return found


# --- the rules -----------------------------------------------------------------------------------

def violations() -> list[str]:
    patterns, functions = path_patterns(COMPONENTS), shell_functions(FILES)
    wrong = []
    for path in FILES:
        for used, how in uses(path, (REPO / path).read_text(), patterns, functions).items():
            if not allowed(component_of(path), used):
                wrong.append(f"{path} ({component_of(path)}) {how}: it may not use {used}")
    return sorted(wrong)


def test_every_layer_uses_only_what_it_may():
    wrong = violations()
    assert not wrong, "The layering (README, Architecture) is broken:\n  " + "\n  ".join(wrong)


def test_every_component_is_one_the_rules_know():
    """A new directory under src/ is a decision about its layer: it is made here, not by default."""
    core = sorted(c for c in COMPONENTS if c.split("/")[0] not in INTERFACE)
    assert all(layer(c) for c in core), [c for c in core if not layer(c)]
    assert {c for c in core if layer(c) != SERVICE_LAYER} == set(LAYER)


def test_every_core_component_keeps_its_host_side_apart_from_its_container_side():
    """host/ on your machine, container/ in the image, the same way in every component."""
    misplaced = [p for p in tracked() if p.startswith("src/") and component_of(p)
                 and p.split("/")[len(component_of(p).split("/")) + 1] not in ("host", "container", "__init__.py")]
    assert not misplaced, f"neither under host/ nor under container/: {misplaced}"
    # Neither side reaches into the other: what crosses does so as a mount, a variable or a file.
    crossing = []
    for path in FILES:
        if not path.startswith("src/"):
            continue
        side = path.split("/")[len(component_of(path).split("/")) + 1]
        other = {"host": "container", "container": "host"}.get(side)
        code = code_of(path, (REPO / path).read_text())
        if other and re.search(rf"(?:{'|'.join(map(re.escape, LAYER))}|services/[a-z]+)/{other}(?![\w-])", code):
            crossing.append(path)
    assert not crossing, f"a {'/'.join(('host', 'container'))} side naming the other's files: {crossing}"


def test_the_image_takes_only_container_sides():
    copied = [w for line in (REPO / "Dockerfile").read_text().replace("\\\n", " ").splitlines()
              if line.split()[:1] == ["COPY"] and "--from" not in line
              for w in line.split()[1:-1] if w.startswith("src/")]
    assert copied and all("/container" in p and "/host" not in p for p in copied), copied
    # And every container side there is: one nobody copies would be missing at boot.
    sides = {str(p.relative_to(REPO)) for p in (REPO / "src").glob("**/container") if "tests" not in p.parts}
    assert sides <= {p.rstrip("/") for p in copied}, sides - set(copied)


def test_only_layer_two_reaches_the_broker():
    """The root boundary: the broker's API has one client."""
    patterns, functions = path_patterns(["broker"]), {}
    reaching = {component_of(p) for p in FILES if "broker" in uses(p, (REPO / p).read_text(), patterns, functions)}
    assert reaching <= {"orchestration"}, reaching


# --- the rules themselves, and that what breaks them is seen --------------------------------------

@pytest.mark.parametrize("user, used, ok", [
    ("orchestration", "broker", True),
    ("services/credproxy", "orchestration", True),
    ("services/credproxy", "broker", False),            # strict: only layer 2
    ("services/credproxy", "services/agent", False),    # no service another service
    ("interfaces/plugin", "services/agent", True),
    ("interfaces/plugin", "orchestration", True),       # relaxed for layer 4
    ("interfaces/plugin", "broker", False),
    ("interfaces/plugin", "interfaces/agent", False),   # the same layer
    ("interfaces/driver", "interfaces/plugin", True),
    ("interfaces/driver", "orchestration", True),       # relaxed for layer 5
    ("interfaces/driver", "services/agent", False),
    ("interfaces/driver", "broker", False),
    ("orchestration", "services/agent", False),         # never upwards
    ("orchestration", "interfaces/plugin", False),
    ("plugins/git-workspace", "interfaces/plugin", True),
    ("plugins/git-workspace", "services/agent", True),
    ("plugins/git-workspace", "orchestration", True),
    ("plugins/git-workspace", "broker", False),
    ("plugins/git-workspace", "plugins/token-auth", False),
    ("plugins/git-workspace", "agents/claude", False),
    ("plugins/git-workspace", "interfaces/agent", False),
    ("agents/claude", "interfaces/agent", True),
    ("agents/claude", "services/credproxy", True),
    ("agents/claude", "plugins/token-auth", False),
    ("agents/claude", "interfaces/plugin", False),
    ("drivers/web", "interfaces/driver", True),
    ("drivers/web", "orchestration", False),            # a driver: its interface alone
    ("drivers/web", "drivers/cli", False),
    ("interfaces/driver", "drivers/cli", False),
    ("interfaces/plugin", "plugins/git-workspace", False),
])
def test_what_may_use_what(user, used, ok):
    assert allowed(user, used) is ok


@pytest.mark.parametrize("path, text, used", [
    ("drivers/web/domain/x.py", "import sandbox_docker\n", {"orchestration": "imports sandbox_docker"}),
    ("drivers/web/domain/x.py", "from interfaces.driver.host import runs\n", {"interfaces/driver": "imports interfaces.driver.host"}),
    ("src/services/agent/host/x.py", "from interfaces.plugin.host import plugins\n", {"interfaces/plugin": "imports interfaces.plugin.host"}),
    ("plugins/git-workspace/host/x.py", 'import sys\nsys.path.insert(0, "src/broker/host")\n', {"broker": "names the path src/broker"}),
    ("plugins/git-workspace/host/x.py", '"""Reads src/broker/host/broker.py."""\n# src/broker too\n', {}),
    ("plugins/git-workspace/agent-init.sh", "x=$(agent_meta .git)\n", {"interfaces/agent": "calls agent_meta"}),
    ("plugins/git-workspace/agent-init.sh", "# agent_meta is the agent's\nagent_brief hi\n", {"services/agent": "calls agent_brief"}),
    ("plugins/git-workspace/host.sh", '. "$PLUGIN_ROOT/token-auth/host.sh"\n', {"plugins/token-auth": "names the path $PLUGIN_ROOT/token-auth"}),
    ("plugins/git-workspace/agent-init.sh", 'jq .git /opt/agents/claude/agent.json\n', {"agents/claude": "names the path agents/claude"}),
    ("plugins/git-workspace/host.sh", '. "$PLUGIN_ROOT/$name/host.sh"; ls "$PLUGIN_DIR/host"\n', {}),
    ("agents/claude/host.sh", 'plugin_config .x\n', {"interfaces/plugin": "calls plugin_config"}),
    ("src/orchestration/container/entrypoint.sh", '. "$SANDBOX_LIB/interfaces/driver/container/root-stage.sh"\n',
     {"interfaces/driver": "names the path interfaces/driver/container"}),
    ("src/interfaces/driver/container/agent-stage.sh", "credential_proxy_forward\n", {"services/credproxy": "calls credential_proxy_forward"}),
    ("agents/claude/chat.mjs", "// plugins/token-auth\nimport(`${lib}/services/agent/container/chat-bridge.mjs`)\n",
     {"services/agent": "names the path services/agent/container"}),
])
def test_a_use_is_seen_and_a_comment_is_not(path, text, used):
    found = uses(path, text, path_patterns(COMPONENTS), shell_functions(FILES))
    assert {c: how for c, how in found.items()} == used


def test_a_break_of_the_layering_would_be_reported():
    """The examples above that break a rule are each a violation, by the same check the real files pass."""
    patterns, functions = path_patterns(COMPONENTS), shell_functions(FILES)
    for path, text in (("drivers/web/domain/x.py", "import sandbox_docker\n"),
                       ("plugins/git-workspace/agent-init.sh", "x=$(agent_meta .git)\n"),
                       ("src/orchestration/container/entrypoint.sh", '. "$SANDBOX_LIB/interfaces/driver/container/root-stage.sh"\n'),
                       ("src/interfaces/driver/container/agent-stage.sh", "credential_proxy_forward\n")):
        used = uses(path, text, patterns, functions)
        assert used and not all(allowed(component_of(path), c) for c in used), path
