"""The architecture, as rules a test holds the code to (ARCHITECTURE.md).

    5  the driver interface        src/interfaces/driver          drivers/<name> are written against it
    4  the plugin interface        src/interfaces/plugin          plugins/<name> are written against it
       the agent interface         src/interfaces/agent           agents/<name> are written against it
       the service client          src/interfaces/service         the base of layer 4: both are built on it
    3  services                    src/services/<name>
       the service interface       src/services/interface         the base of layer 3: every service is built on it
    2  the runtime port            src/orchestration
       the storage port            src/orchestration/host/storage.py, apart from it
    1  the broker                  src/broker
       the storage's backends      src/storage
    beside them: src/common, what every layer writes with (a refusal, a line, diagnostics); it uses nothing

A layer uses only the one below it, without exception (rule 7, SVC-68): layer 5 the plugin and the
agent interface and the service client, layer 4 the services through the service client alone, the
services layer 2, layer 2 the broker and the storage's backends. Components of one layer do not use each other but for its base
(rule 8). A plugin or an agent uses its own interface and what that may use; a driver its interface alone
(rule 10).

Every core component keeps what runs on the host (host/) apart from what runs in the image
(container/), and only container/ directories are copied into the image; the broker and the storage's
backends, which only ever run on the host, have no such split (HOST_ONLY). In the image no service runs: what a service has
there (its container/) is what the service client is made of on that side, and counts as its
(services_side).

"Uses" is what can be read off the code without running it: a Python import, a path to another
component's files, a shell function another component defines. A comment or a docstring may name
anything. And of host code, RTM-06 is held line by line: what uses the runtime port, the broker, the
broker's own names for the port's operations, or the `docker` command. So is STO-14: what uses the storage
port or its backends, and what reaches a service's state past it.

Plugins and the agent share one process on the host and the container's environment, so they could
also talk through variables. They may not: a plugin or an agent reads only variables of its own (it
sets them, or its manifest declares them), what the core hands every stage (STAGE_ENV), and the
host's or the container's own environment. A variable another plugin or agent sets or declares is
theirs. And a driver learns what the sandbox ships from the driver interface, which runs an agent's
hooks for it too: it reads no manifest (plugin.json, agent.json, kernel.json) and runs no hook itself.
"""
from __future__ import annotations

import ast
import json
import fnmatch
import os
import re
import shlex
import shutil
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

LAYER = {"broker": 1, "storage": 1, "orchestration": 2, "interfaces/service": 4, "interfaces/plugin": 4, "interfaces/agent": 4,
         "interfaces/driver": 5}
SERVICE_LAYER = 3
# What each kind of implementation is written against.
INTERFACE = {"plugins": "interfaces/plugin", "agents": "interfaces/agent", "drivers": "interfaces/driver"}
# Modules imported by their bare name, with their directory on sys.path, and whose they are.
FLAT_MODULES = dict.fromkeys(("sandbox_api", "broker", "mounts", "stack"), "broker")
# Beside the layers: every layer may use it (rule 11), and it uses nothing.
COMMON = "common"
# The bases of layers 3 and 4, components of neither (rule 8).
SERVICE_INTERFACE = "services/interface"
SERVICE_CLIENT = "interfaces/service"
# The service interface's parts, in place of a component's host/ and container/ sides: the server
# half, the wire, the sealed connection and a greeted one (its client half is SERVICE_CLIENT).
INTERFACE_PARTS = {"server", "wire.py", "sealed.py", "connection.py", "__init__.py"}
# What a service declares of its unit beside its sides (SVC-02).
SERVICE_MANIFEST = "service.json"
CODE = {".py", ".sh", ".mjs", ""}  # "" : a script without an extension (bin/)
# Components that only ever run on the host: no host/ and container/ in them, and none in the image.
HOST_ONLY = {"broker", "storage"}


def layer(component: str):
    """A core component's layer; None for a plugin, an agent or a driver, and for src/common."""
    return SERVICE_LAYER if component.startswith("services/") else LAYER.get(component)


def allowed(user: str, used: str) -> bool:
    """Whether code of `user` may use `used` (both: components, as component_of names them)."""
    if user == used:
        return True
    if ".github" in (user, used) or "examples" in (user, used):  # CI runs and builds them all, the examples set them up; nothing is built on either (CMP-22)
        return user == ".github" or user == "examples" and used != ".github"
    kind = user.split("/")[0]
    if kind == "drivers":
        return used == INTERFACE[kind]
    if kind in INTERFACE:  # a plugin or an agent: its interface, and what that may use
        return used == INTERFACE[kind] or allowed(INTERFACE[kind], used)
    a, b = layer(user), layer(used)
    if a is None:  # src/common uses nothing
        return False
    if used == COMMON:  # rule 11: every layer
        return True
    if b is None:  # nothing in the core uses a plugin, an agent or a driver
        return False
    if a == b:  # one layer: its base alone
        return used in (SERVICE_INTERFACE, SERVICE_CLIENT) and user not in (SERVICE_INTERFACE, SERVICE_CLIENT)
    if user == SERVICE_INTERFACE:  # the base is no service: it runs no container
        return False
    if a == SERVICE_LAYER + 1:  # layer 4 reaches a service through its base
        return b == SERVICE_LAYER and user == SERVICE_CLIENT
    return b == a - 1


def services_side(component: str, container: bool) -> str:
    """Whose a used file, module or function of `component` is: the service client's, of a service's container side."""
    return SERVICE_CLIENT if container and component.startswith("services/") else component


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


def checked(paths: list[str]) -> list[str]:
    """lab/ is no component and CI checks none of its files (CMP-01): leave it out."""
    return [p for p in paths if p.split("/", 1)[0] != "lab"]


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    return checked([p for p in out.splitlines() if (REPO / p).is_file() and not (REPO / p).is_symlink()])


def test_lab_files_are_not_checked():
    assert checked(["lab/x/run.sh", "lab/x/helper.py", "labels/a.sh", "src/a/lab/b.sh"]) == [
        "labels/a.sh", "src/a/lab/b.sh"]
    assert host_shell_scripts(checked(["lab/x/run.sh"])) == []  # rule 32 no longer sees lab/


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


def imports_at(text: str, path: str = "") -> list[tuple[int, str]]:
    """Every module a Python file imports, as (line, its whole name); a relative import's worked out
    from `path`."""
    found = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                package = path.split("/")[1:-1]  # src/a/b/c.py is in the package a.b
                module = ".".join(filter(None, [*package[:len(package) - node.level + 1], module]))
            if module:
                found += [(node.lineno, module)] + [(node.lineno, f"{module}.{alias.name}") for alias in node.names]
    return found


def component_of_module(module: str):
    """The component a Python module is of; None for none of ours."""
    parts = module.split(".")
    if parts[0] in FLAT_MODULES:
        return FLAT_MODULES[parts[0]]
    if parts[0] in ("services", "interfaces") and len(parts) > 1:
        return services_side("/".join(parts[:2]), parts[2:3] == ["container"])
    return parts[0] if parts[0] in LAYER or parts[0] == COMMON else None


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
    """Every public shell function the core defines, and whose it is as another's use of it counts."""
    owners = {}
    for path in files:
        if not path.startswith("src/") or not path.endswith(".sh"):
            continue
        for name in re.findall(r"^\s*([a-z][a-z0-9_]*)\(\)\s*\{", (REPO / path).read_text(), flags=re.M):
            owner = services_side(component_of(path), "/container/" in path)
            assert owners.setdefault(name, owner) == owner, f"{name}() is defined by both {owners[name]} and {owner}"
    return owners


def uses(path: str, text: str, patterns, functions) -> dict[str, str]:
    """The components `path` uses besides its own: {component: how}."""
    own, found = component_of(path), {}
    code = code_of(path, text)
    if is_python(path):
        for _, module in sorted(imports_at(text, path), key=lambda m: m[1]):
            used = component_of_module(module)
            if used and "/".join(module.split(".")[:2]) != own:
                found.setdefault(used, f"imports {module}")
    else:
        defined = set(re.findall(r"^\s*([a-z][a-z0-9_]*)\(\)\s*\{", text, flags=re.M))
        for name in set(re.findall(r"[a-z][a-z0-9_]*", code)) - defined:
            if name in functions:
                found.setdefault(functions[name], f"calls {name}")
    for used, pattern in patterns.items():
        for m in pattern.finditer(code) if used != own else ():
            found.setdefault(services_side(used, m.group(0).endswith("/container") or "/container" in code[m.end():m.end() + 10]),
                             f"names the path {m.group(0)}")
    found.pop(own, None)
    return found


# --- the rules -----------------------------------------------------------------------------------

# The one path past a layer: install.sh's part for the services reads the files a service's daemon loads, in whichever layer they are; and it has the
# runtime port's own program for the services' stack run, a process of its own (STK-05, STK-06). It loads none of them, so only a
# path is excepted here, never an import; and it has them from nowhere else, as it runs before there is any service to ask. run.sh has that program run
# too, for its token (rule 28, SEC-125): it can prove itself to no service before it has it, and the Docker adapter alone opens the broker's socket (SVC-88).
RUN_SH = (REPO / "run.sh").resolve().relative_to(REPO)  # the driver's that has the commands at the checkout's top: a link to its launcher
# And the sandbox service names the programs of a run's containers, the driver interface's in the runs' image, which it has the runtime start there; in its own image there is no such file (STK-38).
MAY_NAME_A_PATH_OF = {"src/interfaces/driver/host/installer.py": {SERVICE_INTERFACE, "orchestration", "broker", "storage"}, f"{RUN_SH.parent}/main.py": {"orchestration"},
                          "src/services/sandbox/host/contained.py": {"interfaces/driver"}}


def excepted(path: str, used: str, how: str) -> bool:
    return used in MAY_NAME_A_PATH_OF.get(path, ()) and how.startswith("names the path")


def violations() -> list[str]:
    patterns, functions = path_patterns(COMPONENTS), shell_functions(FILES)
    wrong = []
    for path in FILES:
        for used, how in uses(path, (REPO / path).read_text(), patterns, functions).items():
            if not allowed(component_of(path), used) and not excepted(path, used, how):
                wrong.append(f"{path} ({component_of(path)}) {how}: it may not use {used}")
    return sorted(wrong)


def test_every_layer_uses_only_what_it_may():
    wrong = violations()
    assert not wrong, "The layering (ARCHITECTURE.md) is broken:\n  " + "\n  ".join(wrong)


def test_the_installers_exception_is_for_paths_alone_and_for_what_it_names():
    path = "src/interfaces/driver/host/installer.py"
    patterns, functions = path_patterns(COMPONENTS), shell_functions(FILES)
    for text, passes in (('X = "src/orchestration"\n', True), ('X = "src/broker"\nY = "src/services/interface"\nZ = "src/storage"\n', True),
                         ('from orchestration.host import runtime\nX = "src/orchestration"\n', False),
                         ("from services.interface import wire\n", False), ('X = "src/services/sandbox/host/sandbox.py"\n', False)):
        assert all(excepted(path, used, how) for used, how in uses(path, text, patterns, functions).items()) is passes, text
    assert not excepted("src/interfaces/driver/host/runs.py", "orchestration", "names the path src/orchestration")
    runs = f"{RUN_SH.parent}/main.py"
    assert excepted(runs, "orchestration", "names the path src/orchestration") and not excepted(runs, "orchestration", "imports orchestration.host")
    assert not excepted(runs, "broker", "names the path src/broker") and not excepted("drivers/a-driver/main.py", "orchestration", "names the path src/orchestration")


def test_every_component_is_one_the_rules_know():
    """A new directory under src/ is a decision about its layer: it is made here, not by default."""
    core = sorted(c for c in COMPONENTS if c.split("/")[0] not in INTERFACE)
    assert COMMON in core
    core.remove(COMMON)  # beside the layers
    assert all(layer(c) for c in core), [c for c in core if not layer(c)]
    assert {c for c in core if layer(c) != SERVICE_LAYER} == set(LAYER)
    assert HOST_ONLY <= set(core)


def test_every_core_component_keeps_its_host_side_apart_from_its_container_side():
    """host/ on your machine, container/ in the image, the same way in every component that has
    both; one that only ever runs on the host (HOST_ONLY) has neither."""
    def side(p):
        return p.split("/")[len(component_of(p).split("/")) + 1]
    core = [p for p in tracked() if p.startswith("src/") and component_of(p) and side(p) not in ("spec", "README.md")]  # what is said of it (CMP-02)
    parts = {SERVICE_INTERFACE: INTERFACE_PARTS}
    misplaced = [p for p in core if component_of(p) not in HOST_ONLY
                 and side(p) not in parts.get(component_of(p), ("host", "container", "__init__.py"))
                 and not (component_of(p).startswith("services/") and side(p) == SERVICE_MANIFEST)]
    assert not misplaced, f"neither under host/ nor under container/: {misplaced}"
    split = [p for p in core if component_of(p) in HOST_ONLY and side(p) in ("host", "container")]
    assert not split, f"a component that only runs on the host, with a side: {split}"
    # Neither side reaches into the other: what crosses does so as a mount, a variable or a file.
    crossing = []
    for path in FILES:
        if not path.startswith("src/") or component_of(path) in HOST_ONLY:
            continue
        other = {"host": "container", "container": "host"}.get(side(path))
        code = code_of(path, (REPO / path).read_text())
        if other and re.search(rf"(?:{'|'.join(map(re.escape, [*LAYER, COMMON]))}|services/[a-z]+)/{other}(?![\w-])", code):
            crossing.append(path)
    assert not crossing, f"a {'/'.join(('host', 'container'))} side naming the other's files: {crossing}"


# Of the service interface, which has no sides, the client half's files: what the service client's container side calls a service with
# (SVC-47). The server half, `server`, is the services' alone.
CLIENT_HALF = {f"src/{SERVICE_INTERFACE}/{name}" for name in INTERFACE_PARTS - {"server"}}


def test_the_image_takes_only_container_sides():
    """And the client half of the service interface."""
    copied = [w for line in (REPO / "Dockerfile").read_text().replace("\\\n", " ").splitlines()
              if line.split()[:1] == ["COPY"] and "--from" not in line
              for w in line.split()[1:-1] if w.startswith("src/")]
    assert CLIENT_HALF <= set(copied) and all("/container" in p and "/host" not in p for p in set(copied) - CLIENT_HALF), copied
    # And every container side there is: one nobody copies would be missing at boot.
    sides = {str(p.relative_to(REPO)) for p in (REPO / "src").glob("**/container") if "tests" not in p.parts}
    assert sides <= {p.rstrip("/") for p in copied}, sides - set(copied)


# --- RTM-06: no host code reaches past the runtime port ---------------------------------------------------

ADAPTER = ("src/orchestration/host/docker.py", "src/orchestration/host/docker_stack.py")  # the port's Docker adapter, the services' half and the installers': the one user of the broker


def python_literals(text: str) -> list[tuple[int, str]]:
    """Each string literal of a Python file but its docstrings: (line, its value)."""
    tree = ast.parse(text)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docstrings.add(id(first.value))
    return [(n.lineno, n.value) for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def brokers_own_names() -> set[str]:
    """The broker's operations the port has under no such name (sandbox.create, …)."""
    import sys
    for path in ("src", "src/broker"):
        if str(REPO / path) not in sys.path:
            sys.path.insert(0, str(REPO / path))
    import sandbox_api
    from orchestration.host import runtime
    return set(sandbox_api.OPS) - set(runtime.OPS)


def is_host_python(path: str) -> bool:
    return component_of(path) is not None and not runs_in_the_container(path) and is_python(path)


def past_the_port(path: str, text: str, names: set[str]) -> list[str]:
    """Each line of host code `path` that uses the port outside layer 3, or, outside its Docker adapter and
    layer 1, uses the broker, names an operation as the broker alone does, or starts `docker`:
    "path:line what it does"."""
    own = component_of(path)
    if own == "broker":
        return []
    found = set()
    for line, module in imports_at(text, path):
        used = component_of_module(module)
        if used == "orchestration" and own != "orchestration" and layer(own) != SERVICE_LAYER and module != PORT_MODULE:
            found.add((line, f"imports {module}, the runtime port"))
        if used == "broker" and path not in ADAPTER:
            found.add((line, f"imports {module}, the broker"))
    if path not in ADAPTER:
        spelled = re.compile(rf"(?<![\w.-])(?:{'|'.join(map(re.escape, sorted(names)))})(?![\w-])")
        found |= {(line, f"names the broker's {m.group(0)}") for line, value in python_literals(text) for m in spelled.finditer(value)}
        found |= {(line, "starts docker") for line in docker_started(text)}
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def docker_started(text: str) -> list[int]:
    """The lines of a Python file that start the `docker` command: an argv that begins with it, a shell's
    command line that has it for a command, an os.exec* or os.spawn* of it."""
    def is_docker(word) -> bool:
        return isinstance(word, str) and os.path.basename(word) == "docker"

    def in_a_shell(script: str) -> bool:
        return any(is_docker((command.split() or [""])[0]) for command in re.split(r"[;&|\n()`]|\$\(", script))
    tree = ast.parse(text)
    aliases, found = _aliases(tree), []
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            words = [_text(e) for e in node.elts]
            while words and isinstance(words[0], str) and os.path.basename(words[0]) in WRAPPERS:
                words.pop(0)
            if words and (is_docker(words[0]) or (os.path.basename(words[0] or "") in SHELLS
                                                  and any(isinstance(w, str) and in_a_shell(w) for w in words[1:]))):
                found.append(node.lineno)
        elif isinstance(node, ast.Call) and node.args:
            name, words = _dotted(node.func, aliases), [_text(a) for a in node.args[:2]]
            if (name in STARTS and isinstance(words[0], str) and in_a_shell(words[0])) or \
                    (re.fullmatch(r"os\.(?:exec|spawn|posix_spawn)\w*", name) and any(map(is_docker, words))):
                found.append(node.lineno)
    return sorted(set(found))


def test_RTM_06_no_host_code_reaches_past_the_runtime_port():
    names = brokers_own_names()
    assert "sandbox.create" in names and "host.info" in names and "image.build" not in names
    wrong = [w for p in FILES if is_host_python(p) for w in past_the_port(p, (REPO / p).read_text(), names)]
    assert not wrong, "Past the runtime port (RTM-06):\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("path, text, lines", [
    ("plugins/a/host/x.py", "import os\nfrom orchestration.host import runtime\n", [2]),
    ("src/services/a/host/x.py", "from orchestration.host import runtime\n", []),
    ("src/services/a/host/x.py", "import sandbox_api\n", [1]),
    ("src/orchestration/host/image.py", "from sandbox_api import OWNER\n", [1]),
    (ADAPTER[0], 'import sandbox_api\nsubprocess.run(["docker", "ps"])\nX = "sandbox.create"\n', []),
    ("agents/a/agent.py", '"""sandbox.exec."""\n# sandbox.exec\nX = "sandbox.exec"\nY = "my-sandbox.executor image.build"\n', [3]),
    ("drivers/a/x.py", 'import subprocess as sp\nsp.Popen(["/usr/bin/docker", "ps"])\nsp.run(["sudo", "docker", "ps"])\n', [2, 3]),
    ("drivers/a/x.py", 'import os\nos.system("cd /; docker ps")\nos.execvp("docker", ["x"])\nos.system("echo docker")\n', [2, 3]),
    ("drivers/a/x.py", 'X = ["podman", "docker"]\nY = "docker"\nprint("docker run is what it does")\n', []),
    ("drivers/a/x.py", 'run(["sh", "-c", "docker ps"])\nrun(["bash", "-c", "ls docker"])\n', [1]),
])
def test_RTM_06_a_reach_past_the_port_is_reported_with_its_line(path, text, lines):
    found = past_the_port(path, text, {"sandbox.create", "sandbox.exec"})
    assert sorted({int(w.split(" ")[0].rsplit(":", 1)[1]) for w in found}) == lines, found


# --- STK-14: the containers of the stack, as root's file has them of the template and of the drivers' manifests (CMP-14) ----------

TEMPLATE = "src/broker/compose.yml"
HOME_, ROOTS = "/home/sandbox", "/var/lib/claude-sandbox/@UID@"  # STK-40; what root keeps of the stack (STK-29)
# What a container of the stack is, key by key (SEC-107, SEC-110, STK-02, STK-04): a key that is not here opens it, and so does another value.
SERVICE_IS = {
    "pull_policy": "@PULL_POLICY@", "user": "@UID@:@GID@", "cap_drop": ["ALL"],
    "security_opt": ["no-new-privileges:true"], "read_only": True,
    "tmpfs": ["/tmp"], "init": True, "restart": "unless-stopped", "networks": ["services"],
    "sysctls": {"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.rp_filter": "1", "net.ipv4.conf.default.rp_filter": "1"},
}


# What the sandbox service has mounted (ARCHITECTURE.md, The stack): of the stack's volume, by the place there; and the directory of the Docker broker's socket, by its own path (SEC-111).
SANDBOX_HAS = {"state/sessions": ".local/state/claude-sandbox/sessions", "state/runs": ".local/state/claude-sandbox/runs", "state/volumes": ".local/state/claude-sandbox/volumes",
               "state/homes": ".local/state/claude-sandbox/agent/homes", "workspaces": ".agent-workspaces", "data": ".local/share/claude-sandbox"}
# The containers that are no service's (STK-30): their image (STK-38), their program, and the one token each has, with where.
BESIDE = {"jobs": ("claude-sandbox-runs", "src/interfaces/driver/host/executor.py", "executor.token", "/run/stack"),
          "sweep": ("claude-sandbox-drivers", "src/interfaces/driver/host/sweeper.py", "driver.token", ".local/state/claude-sandbox")}
ASKED = {"interval": "30s", "timeout": "10s", "retries": 3, "start_period": "60s", "start_interval": "1s"}  # when a container is asked whether it is ready (STK-06)
OF_A_REGISTRY = re.compile(r"claude-sandbox-[a-z-]+|[a-z0-9./-]+:[A-Za-z0-9_.-]+@sha256:[0-9a-f]{64}")  # an image of a driver's own (STK-30)
HANDED = {"settings", "authorities", "certificate", "key"}  # the files root hands a sign-in, and nothing else of the host's
ISOLATED = {"internal": True, "driver_opts": {f"com.docker.network.bridge.gateway_mode_ipv{v}": "isolated" for v in (4, 6)}}  # RTM-08
BROKER = {"type": "bind", "source": "/run/claude-sandbox", "target": "/run/claude-sandbox", "read_only": True, "bind": {"create_host_path": False}}


def bound(name: str, target: str) -> dict:
    """What root keeps, by its name there, to be read alone."""
    return {"type": "bind", "source": f"{ROOTS}/{name}", "target": target if target.startswith("/") else f"{HOME_}/{target}", "read_only": True, "bind": {"create_host_path": False}}


def placed(place: str, target: str) -> dict:
    """A directory of the stack's volume, by its place there (SEC-109)."""
    return {"type": "volume", "source": "stack", "target": f"{HOME_}/{target}", "volume": {"subpath": place, "nocopy": True}}


OF_ITSELF = [bound("passwd", "/etc/passwd"), bound("authorities.crt", "/etc/ssl/certs/ca-certificates.crt")]  # what each container from the sandbox's own images is handed of itself (STK-40, STK-16)
OF_NAME = "uid=@UID@,gid=@GID@,mode=0500"  # a directory made anew with the container, NAME's and nobody's to write to


def rendered(drivers=REPO / "drivers") -> str:
    """The file that install-host.sh writes of this checkout's template and these drivers, its user's IDs, home and networks still to come."""
    text, _ = root_stack().with_drivers((REPO / TEMPLATE).read_text(), root_stack().manifests(drivers))
    return text


def root_stack():
    from orchestration.host import docker_stack
    return docker_stack.root_stack


def wanted_of_a_driver(driver: str, name: str, its: dict) -> dict:
    """What a container that a driver's manifest declares is to be (CMP-14), by what may differ between two of them."""
    networks = its.get("networks", ["services"])
    labels = {"claude-sandbox.owner": "@UID@", **({"claude-sandbox.kind": "relay", "claude-sandbox.service": "relay"} if its.get("relay") else {})}
    found = {**SERVICE_IS, "networks": networks, **({"dns_opt": ["ndots:0"]} if networks != ["services"] else {}), **({"depends_on": its["after"]} if "after" in its else {})}
    if "image" not in its:
        from interfaces.driver.host import environment
        from services.interface import wire
        program, *more = its["command"]
        return {**found, "image": "claude-sandbox-drivers", "environment": {"HOME": HOME_, "CLAUDE_SANDBOX_SERVICES": wire.named()}, "labels": {**labels, "claude-sandbox.mounted": "@MOUNTED_FILES@"},
                "command": ["/opt/venv/bin/python", f"/opt/claude-sandbox/drivers/{driver}/{program}", *more], "healthcheck": {**ASKED, "test": ["CMD", "test", "-e", str(environment.READY)]},
                "volumes": [*OF_ITSELF, bound("driver.token", f"{wire.STATE}/driver.token"), bound("environment", environment.FILE)]}
    handed = its.get("handed", {})
    assert OF_A_REGISTRY.fullmatch(its["image"]) and set(handed) <= HANDED and not any(name.startswith("CLAUDE_SANDBOX") for name in its.get("environment", {})), name
    return {**found, "image": its["image"], **({"pull_policy": "missing"} if "@" in its["image"] else {}), "labels": {**labels, **({"claude-sandbox.mounted": "@MOUNTED_FILES@"} if handed else {})}, **{k: its[k] for k in ("command", "environment") if k in its},
            **({"healthcheck": {**ASKED, "test": ["CMD", *its["asked"]]}} if "asked" in its else {}),
            **({"extra_hosts": ["host.docker.internal:host-gateway"],  # NET-09
                "volumes": [bound(f"sign-in/{what}", at) for what, at in handed.items()]} if handed else {})}


def opened_containers(text: str, drivers=REPO / "drivers") -> list[str]:
    """What of the file `text`, with the containers of these drivers, opens a container of the stack (STK-14), or is not what ARCHITECTURE.md, The stack, lists for it: "service: key: …" each."""
    import yaml
    from interfaces.driver.host import environment
    from services.interface import wire
    file, manifests = yaml.safe_load(text), root_stack().manifests(drivers)
    of_drivers = {name: (driver, its) for driver, one in manifests.items() for name, its in one["containers"].items()}
    own = {name: ISOLATED if how.get("isolated") else {} for one in manifests.values() for name, how in one.get("networks", {}).items()}
    state, wrong = wire.STATE, []
    above = [f"{HOME_}/{state}:{OF_NAME}"]  # the directory in which each service has its own (SVC-11, SEC-94)
    for name, has in file["services"].items():
        manifest = wire.manifest(name) if name in wire.SERVICES else {}
        keeps = [*(placed(n, at) for n, at in SANDBOX_HAS.items()), BROKER] if name == "sandbox" else [placed(f"state/{at}", f"{state}/{at}")] if (at := wire.DIRECTORIES.get(name)) else []
        keeps += [placed("state/homes", f"{state}/agent/homes")] if name == "agent" else []
        wanted = {
            **SERVICE_IS, "image": BESIDE[name][0], "environment": {"HOME": HOME_, "CLAUDE_SANDBOX_SERVICES": wire.named()}, "labels": {"claude-sandbox.owner": "@UID@", "claude-sandbox.mounted": "@MOUNTED_FILES@"},
            "command": ["/opt/venv/bin/python", f"/opt/claude-sandbox/{BESIDE[name][1]}"], "healthcheck": {**ASKED, "test": ["CMD", "test", "-e", str(environment.READY)]},
            "volumes": [*OF_ITSELF, bound(BESIDE[name][2], f"{BESIDE[name][3]}/{BESIDE[name][2]}"), {**bound("environment", environment.FILE), **({"target": str(environment.ELSEWHERE)} if name == "jobs" else {})},
                        *([{**bound("certificates", ""), "target": str(environment.ELSEWHERE.with_name("certificates"))}] if name == "jobs" else [])],  # STK-37
            **({"extra_hosts": ["host.docker.internal:host-gateway"]} if name == "jobs" else {}),  # NET-09
        } if name in BESIDE else wanted_of_a_driver(of_drivers[name][0], name, of_drivers[name][1]) if name in of_drivers else {
            **SERVICE_IS, "image": "claude-sandbox-services", "environment": {"HOME": HOME_, "CLAUDE_SANDBOX_LOG": "@LOG_LEVEL@", **({"CLAUDE_SANDBOX_BESIDE": "@BESIDE@"} if name == "sandbox" else {})},
            "tmpfs": ["/tmp", *above, *([f"{HOME_}/{state}/agent:{OF_NAME}"] if name == "sandbox" else [])],
            "healthcheck": {**ASKED, "test": ["CMD", "/opt/venv/bin/python", "/opt/claude-sandbox/src/services/interface/server/ready.py", name]},
            "labels": {"claude-sandbox.owner": "@UID@", "claude-sandbox.kind": "service", "claude-sandbox.log": "@LOG_LEVEL@", "claude-sandbox.service": name, "claude-sandbox.mounted": "@MOUNTED_FILES@"},
            "command": ["/opt/venv/bin/python", f"/opt/claude-sandbox/src/services/{name.replace('-', '_')}/{manifest.get('command')}"],
            **({"ports": [f"127.0.0.1:{manifest.get('port')}:{manifest.get('port')}"]} if name == "sandbox" else {}),
            "volumes": [*OF_ITSELF, bound("service.key", f"{state}/{wire.KEY}"), *keeps],
            **({"depends_on": ["sandbox"]} if name != "sandbox" else {}),  # NET-06
            **({"extra_hosts": ["host.docker.internal:host-gateway"]} if name == "credproxy" else {}),  # NET-09
        }
        wanted["logging"] = {"driver": "journald", "options": {"tag": f"claude-sandbox-{name}"}}
        for key in sorted({*has, *wanted}):
            if key not in wanted:
                wrong.append(f"{name}: {key}: {json.dumps(has[key])}: a container of the stack has none")
            elif has.get(key) != wanted[key]:
                wrong.append(f"{name}: {key}: {json.dumps(has.get(key))}, not {json.dumps(wanted[key])}")
    for name in sorted(set(file["services"]) ^ {*wire.SERVICES, *BESIDE, *of_drivers}):
        wrong.append(f"{name}: {'no service of the stack' if name in file['services'] else 'it has no container'}")
    for name in sorted({*file["networks"], "services", *own}):
        its = {"labels": {"claude-sandbox.owner": "@UID@"}, **own.get(name, {}), "ipam": {"config": [{"subnet": f"@{name.upper()}@"}]}}
        if name not in ("services", *own) or file["networks"].get(name) != its:
            wrong.append(f"networks: {name}: {json.dumps(file['networks'].get(name))}: " + (f"not {json.dumps(its)}" if name in ("services", *own) else "the stack has none"))
    if file.get("volumes") != {"stack": {"name": "claude-sandbox-@UID@", "external": True}}:
        wrong.append(f"volumes: {json.dumps(file.get('volumes'))}: the stack has its own alone, which no command of Compose's removes (STK-22)")
    unknown = {k for k in file if not k.startswith("x-")} - {"name", "services", "networks", "volumes"}
    return wrong + inside_another(file["services"]) + [f"{key}: the stack has none" for key in sorted(unknown)]


def inside_another(services: dict) -> list[str]:
    """STK-48, SEC-109: each directory of the stack's volume that a container has and that lies inside one which a container, the same or another, can write to: whoever has that could leave a link in the inner one's place."""
    has = [(name, m["volume"]["subpath"], bool(m.get("read_only"))) for name, its in services.items() for m in its.get("volumes") or [] if isinstance(m, dict) and m.get("type") == "volume"]
    return [f"{one}: volumes: it has {at} of the stack's volume, which lies inside {of}, and that {other} can write to" for one, at, _ in has for other, of, readonly in has if not readonly and at.startswith(f"{of}/")]


@pytest.mark.parametrize("name, at, other, of", [("agent", "state/agent/homes", "agent", "state/agent"), ("poll", "state/credentials/runs", "credentials", "state/credentials"), ("poll", "data/data", "sandbox", "data")])
@pytest.mark.parametrize("read_only", [True, False])
def test_STK_48_a_directory_inside_one_that_a_container_can_write_to_is_named_with_both(name, at, other, of, read_only):
    import yaml
    services = yaml.safe_load(rendered())["services"]
    assert inside_another(services) == []
    services[name].setdefault("volumes", []).append({**placed(at, "x"), "read_only": read_only})
    assert inside_another(services) == [f"{name}: volumes: it has {at} of the stack's volume, which lies inside {of}, and that {other} can write to"]


def test_STK_48_one_inside_a_directory_that_is_only_read_or_beside_one_of_a_longer_name_is_none():
    assert inside_another({"a": {"volumes": [{**placed("state/x", "x"), "read_only": True}, placed("state/xy", "y")]}, "b": {"volumes": [placed("state/x/y", "z")]}}) == []


def test_STK_14_the_compose_file_opens_no_container():
    wrong = opened_containers(rendered())
    assert not wrong, f"{TEMPLATE} and the drivers' manifests (STK-14):\n  " + "\n  ".join(wrong)


def test_STK_14_CMP_14_whatever_drivers_there_are_their_containers_are_held_to_the_same():
    from support.standins import A_DRIVER, A_PUBLISHED_DRIVER, DRIVERS
    text = rendered(DRIVERS)
    assert not opened_containers(text, DRIVERS)
    for name in (A_DRIVER, A_PUBLISHED_DRIVER):
        assert f"{name}: cap_add: [\"ALL\"]: a container of the stack has none" in opened_containers(text.replace(f"  {name}:\n", f"  {name}:\n    cap_add: [ALL]\n", 1), DRIVERS)


@pytest.mark.parametrize("container, says", [
    ({"command": ["main.py"], "privileged": True}, "there is no field privileged"), ({"command": ["main.py"], "volumes": ["/:/host"]}, "there is no field volumes"),
    ({"command": ["../../other.py"]}, "a program of the driver's folder"), ({"command": ["/bin/sh"]}, "a program of the driver's folder"), ({}, "a program of the driver's folder"),
    ({"command": ["main.py"], "environment": {"A": "1"}}, "no variables"), ({"command": ["main.py"], "networks": ["host"]}, "networks: each is"), ({"command": ["main.py"], "networks": []}, "networks: each is"),
    ({"image": "somebodys/image:latest"}, "a registry's by its digest"), ({"image": "claude-sandbox-web-server", "handed": {"service.key": "/x"}}, "root hands"),
    ({"command": ["main.py", "a\nb"]}, "no line of text"), ({"command": ["main.py", 1]}, "no line of text"),
])
def test_CMP_14_a_container_that_a_manifest_may_not_have_is_refused_naming_it(container, says):
    """Root writes the file, so what a manifest says is held to the few fields there are."""
    with pytest.raises(root_stack().Refused, match=re.escape("drivers/a/driver.json: containers: b: ")) as e:
        root_stack().of_a_driver("a", {"containers": {"b": container}})
    assert says in str(e.value)


@pytest.mark.parametrize("change, says", [
    (lambda m: m["containers"]["a-server"]["networks"].append("services"), "a-server: networks"), (lambda m: m["containers"]["sign-in"]["networks"].append("services"), "sign-in: networks"),
    (lambda m: m["containers"]["sign-in"]["networks"].append("pages"), "sign-in: networks"), (lambda m: m["containers"]["a-server"]["networks"].append("front"), "a-server: networks"),
    (lambda m: m["containers"]["a-published-driver"]["networks"].append("front"), "a-published-driver: networks"), (lambda m: m["containers"]["a-published-driver"]["networks"].append("signed"), "a-published-driver: networks"),
    (lambda m: m["containers"].update(more={"command": ["main.py"], "networks": ["services", "pages"]}), "more: networks"),
    (lambda m: m["networks"].update(pages={}), "networks: pages"), (lambda m: m["networks"].update(signed={"isolated": False}), "networks: signed"),
    (lambda m: (m["published"]["signIn"].update(network="pages"), m["containers"]["sign-in"].update(networks=["front", "pages"])), "published: signIn: network: pages"),
    (lambda m: (m["published"].update(network="pages"), m["containers"]["sign-in"].update(networks=["pages", "signed"])), "published: network: pages"),
])
def test_STK_14_NET_10_NET_11_a_published_drivers_containers_share_no_other_network_than_they_are_to(change, says):
    from support.standins import A_PUBLISHED_DRIVER, DRIVERS
    manifest = json.loads((DRIVERS / A_PUBLISHED_DRIVER / "driver.json").read_text())
    root_stack().of_the_drivers({"x": manifest})
    change(manifest)
    with pytest.raises(root_stack().Refused, match=says):
        root_stack().of_the_drivers({"x": manifest})


@pytest.mark.parametrize("name", ["pages", "signed", "front"])
def test_NET_10_NET_11_a_network_that_two_drivers_declare_is_refused_naming_both(name):
    """Regression: the later manifest's took the place of the other's, isolated or not, with the containers of both on it."""
    from support.standins import A_PUBLISHED_DRIVER, DRIVERS
    shown = json.loads((DRIVERS / A_PUBLISHED_DRIVER / "driver.json").read_text())
    other = {"networks": {name: {}}, "containers": {"z": {"command": ["main.py"], "networks": ["services", name]}}}
    root_stack().with_drivers((REPO / TEMPLATE).read_text(), {A_PUBLISHED_DRIVER: shown, "z": {**other, "networks": {"its-own": {}}, "containers": {"z": {"command": ["main.py"], "networks": ["services", "its-own"]}}}})
    with pytest.raises(root_stack().Refused, match=f"networks: {name}: drivers/{A_PUBLISHED_DRIVER}/driver.json and drivers/z/driver.json both declare it"):
        root_stack().with_drivers((REPO / TEMPLATE).read_text(), {A_PUBLISHED_DRIVER: shown, "z": other})


def test_NET_10_a_driver_declares_no_network_of_the_services():
    with pytest.raises(root_stack().Refused, match="drivers/z/driver.json: networks: services"):
        root_stack().with_drivers((REPO / TEMPLATE).read_text(), {"z": {"networks": {"services": {}}, "containers": {"z": {"command": ["main.py"]}}}})


def test_CMP_14_two_drivers_that_are_both_published_are_refused():
    shown = {"containers": {"a": {}}, "published": {"asks": "a"}}
    with pytest.raises(root_stack().Refused, match="drivers/a/driver.json and drivers/b/driver.json are both published"):
        root_stack().of_the_drivers({"a": shown, "b": shown})


@pytest.mark.parametrize("instead, by, named", [
    ("  poll:\n    <<: *service\n", "  poll:\n    <<: *service\n    network_mode: host\n", "poll: network_mode"),
    ("  poll:\n    <<: *service\n", "  poll:\n    <<: *service\n    cap_drop: []\n", "poll: cap_drop"),
    ("127.0.0.1:17810:17810", "17810:17810", "sandbox: ports"), ("  poll:\n    <<: *service\n", "  poll:\n    <<: *service\n    ports: [\"127.0.0.1:17816:17816\"]\n", "poll: ports"), ("tag: claude-sandbox-poll", "tag: other", "poll: logging"),
    ("  read_only: true\n", "  read_only: false\n", "agent: read_only"), ("target: /run/claude-sandbox, read_only: true", "target: /run/claude-sandbox", "sandbox: volumes"),
    ("  sandbox:\n    <<: *service\n", "  sandbox:\n    <<: *service\n    stop_grace_period: 1m\n", "sandbox: stop_grace_period"),
    ("    depends_on: [sandbox]\n", "", "agent: depends_on"), ("claude-sandbox.service: poll", "claude-sandbox.service: agent", "poll: labels"),
    ("claude-sandbox.kind: service, ", "", "delegation: labels"),
    ("  poll:\n    <<: *service\n", "  poll:\n    <<: *service\n    volumes_from: [sandbox]\n", "poll: volumes_from"), ("  init: true\n", "  init: true\n  privileged: true\n", "credentials: privileged"),
    ("subpath: state/agent,", "subpath: state,", "agent: volumes"), ("external: true", "external: false", "volumes: "), ("networks:\n  services:\n", "networks:\n  services:\n    external: true\n", "networks: "),
    ("  poll:\n", "  other: {}\n\n  poll:\n", "other: no service"),
    ("  sweep:\n    <<: *container\n", "  sweep:\n    <<: *container\n    ports: [\"127.0.0.1:1:1\"]\n", "sweep: ports"), ("@UID@/driver.token", "@UID@/service.key", "sweep: volumes"),
    ("  jobs:\n    <<: *container\n", "  jobs:\n    <<: *container\n    group_add: [docker]\n", "jobs: group_add"),
    ("@UID@/executor.token", "@UID@/driver.token", "jobs: volumes"),
    ("      # The certificates that were added", "      - {type: bind, source: /var/lib/claude-sandbox/@UID@/of-the-home, target: \"/home/sandbox/.an-agent\", read_only: true, bind: {create_host_path: false}}\n      # The certificates that were added", "jobs: volumes"),
])
def test_STK_14_what_opens_a_container_is_named_with_its_service_and_key(instead, by, named):
    text = rendered()
    assert text.count(instead) >= 1
    wrong = opened_containers(text.replace(instead, by, 1))
    assert [w for w in wrong if w.startswith(named)], wrong


# --- variables: what plugins and agents could otherwise say to each other ---------------------------

# What the core hands every stage, host or container (ARCHITECTURE.md): a plugin or an agent may
# read these whoever else sets them too. The host's and the container's own environment (HOME, PATH,
# …) are not anybody's: nothing in plugins/ or agents/ declares them.
STAGE_ENV = frozenset("""
    HOME PATH TMPDIR PWD
    REPO_URL RUN_ID RUN_DATE RESUME AGENT ENABLED_PLUGINS PROJECT_CONFIG_FILE PROJECT_CONFIG_JSON
    SANDBOX_SETTINGS_DIR SANDBOX_ROLE SANDBOX_DEMO SANDBOX_HOST_NAME PLUGIN_NAME PLUGIN_DIR AGENT_DIR
    SANDBOX_WEB_BIND SANDBOX_WEB_NAME SANDBOX_WEB_SUBDOMAINS
    HOST_UID RUN_BRANCH RUN_BASE TARGET_BRANCH AGENT_UI AGENT_TASK AGENT_PROMPT AGENT_LAUNCH_CMD AGENT_MCP_SERVERS SANDBOX_LIB SANDBOX_NODE
    SANDBOX_GROUP PUSH_PATHS PUSH_DENIED_PATHS AGENT_MODEL AGENT_EFFORT
""".split())
IMPLEMENTATIONS = ("plugins", "agents")

_SH_SET = re.compile(r"(?:^|[\s;&|(`]|export\s+|local\s+|declare\s+(?:-\w+\s+)*)([A-Z][A-Z0-9_]*)\+?=", re.M)
_SH_LOOP = re.compile(r"\b(?:for|read(?:\s+-\w+)*)\s+((?:[A-Z][A-Z0-9_]*\s*)+)")
_SH_READ = re.compile(r"\$\{?[#!]?([A-Z][A-Z0-9_]*)")
_PY_SET = re.compile(r"""environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]\s*=(?!=)|environ\.setdefault\(\s*["']([A-Z][A-Z0-9_]*)["']""")
# A plugin.py's run.env (and view.env) is the stage's environment: read as os.environ is.
_PY_READ = re.compile(r"""(?:environ\.get\(|environ\[|getenv\(|\benv\.get\(|\benv\[)\s*["']([A-Z][A-Z0-9_]*)["']""")
_JS_SET = re.compile(r"process\.env\.([A-Z][A-Z0-9_]*)\s*=(?!=)")
_JS_READ = re.compile(r"process\.env\.([A-Z][A-Z0-9_]*)")


def variables(path: str, text: str) -> tuple[set[str], set[str]]:
    """The variables a file sets and those it reads (upper case: the ones that outlive a function)."""
    if is_python(path):
        return {a or b for a, b in _PY_SET.findall(text)}, set(_PY_READ.findall(text))
    if path.endswith(".mjs"):
        code = code_of(path, text)
        return set(_JS_SET.findall(code)), set(_JS_READ.findall(code))
    code = code_of(path, text)
    looped = {n for names in _SH_LOOP.findall(code) for n in names.split()}
    return set(_SH_SET.findall(code)) | looped, set(_SH_READ.findall(code))


def declared_variables(manifests: dict[str, dict]) -> dict[str, set[str]]:
    """{variable: the components whose manifest declares it}: a setting's `env`, what an
    authentication `fills`, a kind's variable, `requiredEnv`."""
    found = {}

    def walk(node, owner):
        if isinstance(node, dict):
            names = [node.get("env")] + list((node.get("fills") or {}).values() if isinstance(node.get("fills"), dict) else [])
            for name in names:
                if isinstance(name, str):
                    found.setdefault(name, set()).add(owner)
            for value in node.values():
                walk(value, owner)
        elif isinstance(node, list):
            for value in node:
                walk(value, owner)
    for owner, manifest in manifests.items():
        walk(manifest, owner)
        for name in manifest.get("requiredEnv") or []:
            found.setdefault(name, set()).add(owner)
    return found


def manifests() -> dict[str, dict]:
    import json
    return {f"{m.parent.parent.name}/{m.parent.name}": json.loads(m.read_text())
            for m in [*REPO.glob("plugins/*/plugin.json"), *REPO.glob("agents/*/agent.json")]}


def variable_couplings(texts: dict[str, str], declared: dict[str, set[str]]) -> list[str]:
    """Each read, in a plugin's or an agent's file, of a variable only another plugin or agent sets
    or declares. `texts`: {path: its text}."""
    owners = {name: set(by) for name, by in declared.items()}
    reads = {}
    for path, text in texts.items():
        if path.split("/")[0] not in IMPLEMENTATIONS:
            continue
        sets, reads[path] = variables(path, text)
        for name in sets:
            owners.setdefault(name, set()).add(component_of(path))
    wrong = []
    for path, names in sorted(reads.items()):
        me = component_of(path)
        for name in sorted(names - STAGE_ENV):
            theirs = owners.get(name, set())
            if theirs and me not in theirs:
                wrong.append(f"{path} ({me}) reads ${name}, which is {', '.join(sorted(theirs))}'s")
    return wrong


def implementation_texts() -> dict[str, str]:
    return {p: (REPO / p).read_text() for p in FILES if p.split("/")[0] in IMPLEMENTATIONS}


def test_no_plugin_or_agent_reads_another_ones_variables():
    wrong = variable_couplings(implementation_texts(), declared_variables(manifests()))
    assert not wrong, "Plugins and agents talking through variables (ARCHITECTURE.md):\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("path, text, sets, reads", [
    ("plugins/a/agent-init.sh", 'FOO=1\nexport BAR="$FOO"\nlocal BAZ\ndeclare -A QUX=()\nX+=(y)\n', {"FOO", "BAR", "X", "QUX"}, {"FOO"}),
    ("plugins/a/agent-init.sh", 'for NAME in a b; do echo "${NAME} ${#LIST[@]} ${!REF}"; done\nread -r ONE TWO <f\n',
     {"NAME", "ONE", "TWO"}, {"NAME", "LIST", "REF"}),
    ("plugins/a/agent-init.sh", '# $COMMENTED=1 is no use\nlower=1; echo "$lower"\n', set(), set()),
    ("plugins/a/host/x.py", 'import os\nos.environ["SET"] = "1"\nos.environ.get("GOT"), os.environ["ALSO"], os.getenv("THIRD")\n',
     {"SET"}, {"SET", "GOT", "ALSO", "THIRD"}),
    ("plugins/a/plugin.py", 'def start(run):\n    run.env["GOT"], run.env.get("ALSO"), environment["NOT"]\n', set(), {"GOT", "ALSO"}),
    ("agents/a/chat.mjs", "// process.env.NOT\nprocess.env.SET = 1;\nconst x = process.env.GOT;\n", {"SET"}, {"SET", "GOT"}),
])
def test_what_a_file_sets_and_reads(path, text, sets, reads):
    assert variables(path, text) == (sets, reads)


def test_a_variable_is_its_setters_or_its_declarers():
    declared = declared_variables({"plugins/a": {"settings": [{"env": "A_SETTING", "fills": {"x": "A_FILLED"}},
                                                              {"kinds": {"k": {"env": "A_KIND"}}}],
                                                 "requiredEnv": ["A_REQUIRED"]}})
    assert declared == {n: {"plugins/a"} for n in ("A_SETTING", "A_FILLED", "A_KIND", "A_REQUIRED")}


def test_reading_another_ones_variable_is_reported_and_the_cores_or_ones_own_is_not():
    texts = {"plugins/setter/agent-init.sh": "SHARED_URL=https://x\nexport MINE=1\n",
             "plugins/reader/agent-init.sh": 'echo "$SHARED_URL $MINE $REPO_URL $HOME $UNKNOWN $THEIR_SETTING"\nMINE=2\n',
             "agents/a/host.sh": 'echo "${SHARED_URL:-}"\n',
             "src/services/x/host/x.sh": 'NOT_AN_IMPLEMENTATIONS=1\n'}
    declared = {"THEIR_SETTING": {"plugins/setter"}, "REPO_URL": {"plugins/setter"}}
    assert variable_couplings(texts, declared) == [
        "agents/a/host.sh (agents/a) reads $SHARED_URL, which is plugins/setter's",
        "plugins/reader/agent-init.sh (plugins/reader) reads $SHARED_URL, which is plugins/setter's",
        "plugins/reader/agent-init.sh (plugins/reader) reads $THEIR_SETTING, which is plugins/setter's"]


def test_a_coupling_of_two_plugins_beside_those_there_are_is_reported():
    """One plugin that mints for a variable that another sets: what the rule says of it, among the texts of every plugin and agent there is."""
    texts = {**implementation_texts(), "plugins/a-plugin/plugin.py": 'import os\nos.environ["WORKSPACE_REPO"] = "origin"\n',
             "plugins/another-plugin/plugin.py": 'def mint(request):\n    return request.env.get("WORKSPACE_REPO")\n'}
    assert variable_couplings(texts, declared_variables(manifests())) == [
        "plugins/another-plugin/plugin.py (plugins/another-plugin) reads $WORKSPACE_REPO, which is plugins/a-plugin's"]


# --- a driver and what the sandbox ships -----------------------------------------------------------

# The files a driver would read or run to know what the sandbox ships, or to run an agent's hooks.
MANIFEST_NAMES = re.compile(r"\b(?:(?:plugin|agent|kernel)\.json)\b")


def manifest_reads(path: str, text: str) -> list[str]:
    return MANIFEST_NAMES.findall(code_of(path, text))


def test_a_driver_reads_no_manifest_and_runs_no_hook_itself():
    """What the sandbox ships (plugins, agents, the sandbox's own settings) a driver asks the driver
    interface for (catalog.py), and an agent's hooks it has run there (agents.py): where they are,
    and how they are read or run, are not its business."""
    wrong = {p: found for p in FILES if p.startswith("drivers/") and (found := manifest_reads(p, (REPO / p).read_text()))}
    assert not wrong, wrong


@pytest.mark.parametrize("text, found", [
    ('for m in root.glob("*/plugin.json"):\n    pass\n', ["plugin.json"]),
    ('path = paths.AGENTS / name / "agent.json"\n', ["agent.json"]),
    ('"""Reads what agent.json says."""\n# kernel.json too\nx = 1\n', []),
])
def test_a_manifest_read_is_seen_and_a_docstring_is_not(text, found):
    assert manifest_reads("drivers/a-driver/domain/x.py", text) == found


# --- the rules themselves, and that what breaks them is seen --------------------------------------

MADE_UP = ("plugins/a-plugin", "plugins/another-plugin", "agents/an-agent", "drivers/a-driver")  # what the examples have beside the components there are


@pytest.mark.parametrize("user, used, ok", [
    ("orchestration", "broker", True),
    ("orchestration", "storage", True),                 # of layer 2 the storage port alone (STO-14)
    ("storage", "broker", False),
    ("services/agent", "storage", False),
    ("services/credproxy", "orchestration", True),
    ("services/sandbox", "orchestration", True),
    ("services/credproxy", "broker", False),            # strict: only layer 2
    ("services/credproxy", "services/agent", False),    # no service another service,
    ("services/credproxy", "services/sandbox", False),
    ("services/credentials", SERVICE_INTERFACE, True),  # but every one is built on the service interface,
    (SERVICE_INTERFACE, "services/credentials", False),  # which uses no service
    (SERVICE_INTERFACE, "orchestration", False),
    ("services/agent", SERVICE_CLIENT, False),          # never upwards
    ("services/agent", "interfaces/plugin", False),
    (SERVICE_CLIENT, "services/agent", True),           # layer 4 reaches layer 3 through its base alone
    (SERVICE_CLIENT, SERVICE_INTERFACE, True),
    (SERVICE_CLIENT, "orchestration", False),
    (SERVICE_CLIENT, "interfaces/plugin", False),
    (SERVICE_CLIENT, "interfaces/driver", False),
    ("interfaces/plugin", SERVICE_CLIENT, True),
    ("interfaces/agent", SERVICE_CLIENT, True),
    ("interfaces/plugin", "services/agent", False),
    ("interfaces/plugin", SERVICE_INTERFACE, False),
    ("interfaces/plugin", "orchestration", False),
    ("interfaces/plugin", "broker", False),
    ("interfaces/plugin", "interfaces/agent", False),   # the same layer
    ("interfaces/driver", "interfaces/plugin", True),   # layer 5: layer 4, whole
    ("interfaces/driver", SERVICE_CLIENT, True),
    ("interfaces/driver", "services/agent", False),     # and no exception for layer 3
    ("interfaces/driver", SERVICE_INTERFACE, False),
    ("interfaces/driver", "orchestration", False),
    ("interfaces/driver", "broker", False),
    ("orchestration", "services/agent", False),
    ("orchestration", SERVICE_INTERFACE, False),
    ("orchestration", "interfaces/plugin", False),
    ("services/agent", COMMON, True),                   # beside the layers, for every layer (rule 11)
    ("interfaces/plugin", COMMON, True),
    (SERVICE_CLIENT, COMMON, True),
    ("interfaces/driver", COMMON, True),
    ("plugins/a-plugin", COMMON, True),
    ("orchestration", COMMON, True),
    ("broker", COMMON, True),
    ("drivers/a-driver", COMMON, False),                     # a driver: its interface alone
    (COMMON, "orchestration", False),                   # it uses nothing
    (COMMON, "services/agent", False),
    ("plugins/a-plugin", "interfaces/plugin", True),
    ("plugins/a-plugin", SERVICE_CLIENT, True),    # what its interface may use
    ("plugins/a-plugin", "services/agent", False),
    ("plugins/a-plugin", SERVICE_INTERFACE, False),
    ("plugins/a-plugin", "orchestration", False),
    ("plugins/a-plugin", "broker", False),
    ("plugins/a-plugin", "plugins/another-plugin", False),
    ("plugins/a-plugin", "agents/an-agent", False),
    ("plugins/a-plugin", "interfaces/agent", False),
    ("plugins/a-plugin", "interfaces/driver", False),
    ("agents/an-agent", "interfaces/agent", True),
    ("agents/an-agent", SERVICE_CLIENT, True),
    ("agents/an-agent", "services/credproxy", False),
    ("agents/an-agent", "plugins/another-plugin", False),
    ("agents/an-agent", "interfaces/plugin", False),
    ("drivers/a-driver", "interfaces/driver", True),
    ("drivers/a-driver", SERVICE_CLIENT, False),
    ("drivers/a-driver", "services/sandbox", False),
    ("drivers/a-driver", "orchestration", False),
    ("drivers/a-driver", "drivers/another-driver", False),
    ("interfaces/driver", "drivers/another-driver", False),
    ("interfaces/plugin", "plugins/a-plugin", False),
    (".github", "examples", True), (".github", "plugins/a-plugin", True), (".github", COMMON, True),  # CI: on every other (CMP-22)
    ("examples", "plugins/a-plugin", True), ("examples", "drivers/a-driver", True), ("examples", "broker", True), ("examples", ".github", False),
    ("plugins/a-plugin", "examples", False), ("drivers/a-driver", ".github", False), ("interfaces/driver", "examples", False), (COMMON, ".github", False),
])
def test_what_may_use_what(user, used, ok):
    assert allowed(user, used) is ok


@pytest.mark.parametrize("path, text, used", [
    ("drivers/a-driver/domain/x.py", "from orchestration.host import runtime\n", {"orchestration": "imports orchestration.host"}),
    ("drivers/a-driver/domain/x.py", "from interfaces.driver.host import runs\n", {"interfaces/driver": "imports interfaces.driver.host"}),
    ("src/services/agent/host/x.py", "from interfaces.plugin.host import plugins\n", {"interfaces/plugin": "imports interfaces.plugin.host"}),
    ("src/services/agent/host/x.py", "from ...poll.host import daemon\n", {"services/poll": "imports services.poll.host"}),
    ("src/interfaces/driver/host/x.py", "from . import runs\nfrom .stage import Stage\n", {}),
    ("plugins/a-plugin/host/x.py", 'import sys\nsys.path.insert(0, "src/broker")\n', {"broker": "names the path src/broker"}),
    ("plugins/a-plugin/host/x.py", '"""Reads src/broker/broker.py."""\n# src/broker too\n', {}),
    ("plugins/a-plugin/agent-init.sh", "x=$(agent_meta .git)\n", {"interfaces/agent": "calls agent_meta"}),
    # What a service has in the image is the service client's there.
    ("plugins/a-plugin/agent-init.sh", "# agent_meta is the agent's\nagent_brief hi\n", {SERVICE_CLIENT: "calls agent_brief"}),
    ("src/interfaces/driver/container/agent-stage.sh", "credential_proxy_forward\n", {SERVICE_CLIENT: "calls credential_proxy_forward"}),
    ("agents/an-agent/chat.mjs", "// plugins/another-plugin\nimport(`${lib}/services/agent/container/chat-bridge.mjs`)\n",
     {SERVICE_CLIENT: "names the path services/agent/container"}),
    ("plugins/a-plugin/bin/a-tool.py", "#!/usr/bin/env python3\nfrom services.agent.container import mcp_tools\n",
     {SERVICE_CLIENT: "imports services.agent.container"}),
    ("src/services/agent/container/x.sh", 'ls "$SANDBOX_LIB/services/agent/container"\n', {}),  # its own
    ("plugins/a-plugin/agent-init.sh", '. "$PLUGIN_ROOT/another-plugin/agent-init.sh"\n', {"plugins/another-plugin": "names the path $PLUGIN_ROOT/another-plugin"}),
    ("plugins/a-plugin/agent-init.sh", 'jq .git /opt/agents/an-agent/agent.json\n', {"agents/an-agent": "names the path agents/an-agent"}),
    ("plugins/a-plugin/agent-init.sh", '. "$PLUGIN_ROOT/$name/agent-init.sh"; ls "$PLUGIN_DIR/host"\n', {}),
    ("agents/an-agent/agent.py", "from interfaces.plugin.host import mirror\n", {"interfaces/plugin": "imports interfaces.plugin.host"}),
    ("src/orchestration/container/entrypoint.sh", '. "$SANDBOX_LIB/interfaces/driver/container/root-stage.sh"\n',
     {"interfaces/driver": "names the path interfaces/driver/container"}),
    ("agents/an-agent/host/x.py", "from services.sandbox.host.spec import Spec\n", {"services/sandbox": "imports services.sandbox.host.spec"}),
    ("agents/an-agent/host.sh", 'ls "$SANDBOX/src/services/sandbox"\n', {"services/sandbox": "names the path src/services/sandbox"}),
    ("src/services/sandbox/host/sandbox.py", "from services.sandbox.host.spec import Spec\nfrom orchestration.host import image\n",
     {"orchestration": "imports orchestration.host"}),
    ("src/interfaces/driver/host/x.py", "from common.host import Die\n", {COMMON: "imports common.host"}),
    ("src/interfaces/driver/host/x.py", 'X = "src/services/sandbox/host/sandbox.py"\n', {"services/sandbox": "names the path src/services/sandbox"}),
    ("src/interfaces/driver/host/x.py", "from interfaces.service.host import client\n", {SERVICE_CLIENT: "imports interfaces.service.host"}),
])
def test_a_use_is_seen_and_a_comment_is_not(path, text, used):
    found = uses(path, text, path_patterns([*COMPONENTS, *MADE_UP]), shell_functions(FILES))
    assert {c: how for c, how in found.items()} == used


def test_a_break_of_the_layering_would_be_reported():
    """The examples above that break a rule are each a violation, by the same check the real files pass."""
    patterns, functions = path_patterns([*COMPONENTS, *MADE_UP]), shell_functions(FILES)
    for path, text in (("drivers/a-driver/domain/x.py", "from orchestration.host import runtime\n"),
                       ("plugins/a-plugin/agent-init.sh", "x=$(agent_meta .git)\n"),
                       ("src/orchestration/container/entrypoint.sh", '. "$SANDBOX_LIB/interfaces/driver/container/root-stage.sh"\n'),
                       ("src/interfaces/driver/host/x.py", "from orchestration.host import runtime\n"),
                       ("src/interfaces/driver/host/x.py", "from services.interface import wire\n"),
                       ("src/interfaces/plugin/host/x.py", "from orchestration.host import image\n"),
                       ("src/interfaces/service/host/x.py", "from interfaces.driver.host import runs\n"),
                       ("plugins/a-plugin/host/x.py", "from services.sandbox.host import sandbox\n"),
                       ("agents/an-agent/host/x.py", "from services.sandbox.host.daemon import Daemon\n"),
                       ("drivers/a-driver/domain/x.py", "from interfaces.service.host import client\n"),
                       ("src/services/credproxy/host/x.py", "from services.agent.host import x\n"),
                       ("src/services/credproxy/host/x.py", "from interfaces.service.host import client\n"),
                       ("src/common/host/x.py", "from orchestration.host import image\n"),
                       ("drivers/a-driver/domain/x.py", "from common.host import Die\n")):
        used = uses(path, text, patterns, functions)
        assert used and not all(allowed(component_of(path), c) for c in used), path


def test_every_agents_host_side_is_its_agent_py_alone():
    """AGT-82, rule 21: no agent under agents/ has a home.sh, a host.sh, an after-sign-in.sh or a
    forget-run.sh; each has its agent.py."""
    from interfaces.agent.host.agents import BASH_HOST_SIDE
    bash = sorted(str(p.relative_to(REPO)) for name in BASH_HOST_SIDE for p in (REPO / "agents").glob(f"*/{name}"))
    assert bash == []
    assert sorted(p.parent.name for p in (REPO / "agents").glob("*/agent.json")) == \
        sorted(p.parent.name for p in (REPO / "agents").glob("*/agent.py"))


# --- the host is Python; only the installation is bash (rule 32) ------------------------------------

# The installation (INST-100): the installers and what they run.
INSTALLATION = {"install.sh", "install-host.sh", "src/orchestration/host/configure-build-cache.sh"}
# The launchers (INST-101): POSIX sh that starts Python, and nothing else: a driver's run.sh and serve.sh, and run.sh at the top, a link to one of them.
LAUNCHERS = {"run.sh", *(p for p in tracked() if re.fullmatch(r"drivers/[^/]+/(run|serve)\.sh", p))}
# What runs in the container (the image's): a container side, a plugin's or an agent's container stages.
CONTAINER_STAGES = {"install.sh", "install-first.sh", "install-last.sh", "root-init.sh", "agent-init.sh", "launch.sh"}


def runs_in_the_container(path: str) -> bool:
    parts = path.split("/")
    if "container" in parts or "tests" in parts or path.startswith(("web/", "examples/")):
        return True
    if parts[0] in ("plugins", "agents"):
        return parts[-1] in CONTAINER_STAGES or "bin" in parts[2:-1]  # one in a directory of the plugin's too (an authentication type's)
    return False


def is_shell(path: str) -> bool:
    if path.endswith(".sh"):
        return True
    try:
        first = (REPO / path).read_text(errors="replace").split("\n", 1)[0]
    except (OSError, UnicodeDecodeError):
        return False
    return bool(re.match(r"#!\s*(?:/usr/bin/env\s+)?(?:/bin/|/usr/bin/)?(?:ba|da|z|k)?sh\b", first))


def host_shell_scripts(paths) -> list[str]:
    """The shell scripts of `paths` that would run on the host but for the installation and the launchers."""
    return sorted(p for p in paths if is_shell(p) and not runs_in_the_container(p)
                  and p not in INSTALLATION | LAUNCHERS and not re.fullmatch(r"drivers/[^/]+/setup\.sh", p))


def test_nothing_on_the_host_is_a_shell_script_but_the_installation_and_the_launchers():
    """INST-100, PLG-37, rule 32: everything else that runs on the host is Python."""
    assert host_shell_scripts(tracked()) == []


@pytest.mark.parametrize("paths, found", [
    (["src/services/x/host/stage.sh"], ["src/services/x/host/stage.sh"]),
    (["agents/an-agent/home.sh", "agents/an-agent/launch.sh"], ["agents/an-agent/home.sh"]),
    (["plugins/a/host.sh", "plugins/a/agent-init.sh", "src/services/x/container/x.sh"], ["plugins/a/host.sh"]),
    (["install.sh", "drivers/a-driver/setup.sh", str(RUN_SH)], []),
    (["drivers/a-driver/serve-oauth.sh"], ["drivers/a-driver/serve-oauth.sh"]),
])
def test_a_host_shell_script_is_seen(paths, found):
    assert host_shell_scripts(paths) == found


def test_the_launchers_are_posix_sh_that_start_python_and_nothing_else():
    """INST-101: #!/bin/sh, read by a POSIX shell (dash, where there is one), and their last word
    the exec of the program in the sandbox's Python environment."""
    for path in LAUNCHERS:
        text = (REPO / path).read_text()
        assert text.startswith("#!/bin/sh\n"), path
        lines = [line for line in code_of(path, text).splitlines() if line.strip()]
        assert re.match(r'(?:\w+=\S+ )?exec "\$here/\.venv/bin/python" "\$here/drivers/[a-z]+/main\.py" "\$@"$', lines[-1].strip()), path
        if shutil.which("dash"):
            assert subprocess.run(["dash", "-n", str(REPO / path)], capture_output=True).returncode == 0, path


# A host Python file that starts a shell, by its argv's first word. One that runs in a container (a
# `docker exec` into it) is the container side's business: what asks for `workload.exec` where it stands is told by that, the others are named here, each with why.
SHELL_WORDS = {"sh", "bash", "/bin/sh", "/bin/bash", "dash", "zsh"}
IN_A_CONTAINER = {"src/orchestration/host/docker.py",  # what ends a command there
                  "src/services/sandbox/host/signing.py"}  # what an agent's sign-in's container is asked to do (workload.exec)


def shells_started(text: str) -> list[int]:
    """The lines of a Python file where a list or tuple begins with a shell's name: an argv that starts one, but for that of a `workload.exec`, which runs in a container."""
    tree = ast.parse(text)
    there = {id(n) for call in ast.walk(tree) if isinstance(call, ast.Call) and any(isinstance(a, ast.Constant) and a.value == "workload.exec" for a in call.args) for n in ast.walk(call)}
    return sorted(n.lineno for n in ast.walk(tree) if isinstance(n, (ast.List, ast.Tuple)) and n.elts and id(n) not in there
                  and isinstance(n.elts[0], ast.Constant) and n.elts[0].value in SHELL_WORDS)


def test_no_host_python_starts_a_shell():
    """INST-99: what runs on the host starts no bash (nor sh): neither a stage, nor a hook, nor a service."""
    wrong = {p: lines for p in tracked() if p.endswith(".py") and not runs_in_the_container(p)
             and p not in IN_A_CONTAINER and (lines := shells_started((REPO / p).read_text()))}
    assert not wrong, wrong


@pytest.mark.parametrize("text, lines", [
    ('subprocess.run(["bash", str(script)])\n', [1]),
    ('subprocess.Popen(("sh", "-c", "sleep 1"))\n', [1]),
    ('x = ["python3", "sh"]\n# ["sh"]\n', []),
    ('run.runtime("workload.exec", {"name": n, "command": ["sh", "-c", c]})\nrun.runtime("workload.run", {"command": ["sh"]})\n', [2]),
])
def test_a_shell_started_is_seen(text, lines):
    assert shells_started(text) == lines


# --- a plugin.py and the run it is handed ---------------------------------------------------------

# Public of Run, but not the plugin API: what its docstring (api.py's, spec.py's) does not hand a
# plugin. `spec` is the run's spec the helpers add to (never run.spec: what a plugin hands goes
# through the helpers); `tokens` the token interface behind `token` and `has_token`; `who` the name
# the helpers refuse with; `plugins` the run's enabled plugins behind plugin_siblings. Run's methods
# are its API; of its instance attributes, these are not.
NOT_THE_PLUGIN_API = {"spec", "tokens", "who", "plugins"}
DOCUMENTED_ATTRIBUTES = {"env", "name", "dir"}  # Run's docstring: the stage's environment, the plugin's name and dir
HOOKS = {"on_start", "after_host_stages", "on_exit"}  # what register(api) hands a function the run with


def plugin_api() -> set[str]:
    """What a hook may use of the run: Run's public names (its own and Helpers'), derived from the
    class so they do not rot, and the instance attributes its docstring documents."""
    from interfaces.plugin.host.api import Run
    return ({n for n in dir(Run) if not n.startswith("_")} | DOCUMENTED_ATTRIBUTES) - NOT_THE_PLUGIN_API


def run_accesses(text: str, api: set[str]) -> list[str]:
    """Every use, in a plugin.py, of an attribute of the run outside `api`, as "function: run.attr":
    on the first parameter of a function or lambda registered as a hook on what `register(api)` is
    handed (called, by `fn=`, or as a decorator; `run.on_exit(fn)` calls fn with nothing), on a
    parameter named `run`, and on the parameter of the plugin's own function the run is passed to."""
    tree = ast.parse(text)
    defs = {n.name: n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    def params(f):
        return [a.arg for a in f.args.posonlyargs + f.args.args + f.args.kwonlyargs]

    def passed(f, param):  # the plugin's own functions `param` is passed to, and their parameter it lands in
        for node in ast.walk(f):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in defs:
                callee = params(defs[node.func.id])
                for i, arg in enumerate(node.args):
                    if isinstance(arg, ast.Name) and arg.id == param and i < len(callee):
                        yield defs[node.func.id], callee[i]
                for kw in node.keywords:
                    if isinstance(kw.value, ast.Name) and kw.value.id == param and kw.arg in callee:
                        yield defs[node.func.id], kw.arg

    def hook(node, name):  # api.on_start, api.after_host_stages, api.on_exit
        return isinstance(node, ast.Attribute) and node.attr in HOOKS \
            and isinstance(node.value, ast.Name) and node.value.id == name

    # what register(api) is handed, and every function of the plugin's own it hands it on to
    todo = [(defs["register"], params(defs["register"])[0])] if "register" in defs and params(defs["register"]) else []
    seen, hooked = set(), []
    while todo:
        f, name = todo.pop()
        if (id(f), name) in seen:
            continue
        seen.add((id(f), name))
        todo += passed(f, name)
        for node in ast.walk(f):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(hook(d, name) for d in node.decorator_list):
                hooked.append(node)
            if isinstance(node, ast.Call) and hook(node.func, name):
                for fn in node.args[:1] + [kw.value for kw in node.keywords if kw.arg == "fn"]:
                    if isinstance(fn, ast.Lambda):
                        hooked.append(fn)
                    elif isinstance(fn, ast.Name) and fn.id in defs:
                        hooked.append(defs[fn.id])
    todo = [(f, "run") for f in defs.values() if "run" in params(f)]
    todo += [(f, params(f)[0]) for f in hooked if params(f)]
    seen, found = set(), set()
    while todo:
        f, param = todo.pop()
        if (id(f), param) in seen:
            continue
        seen.add((id(f), param))
        todo += passed(f, param)
        for node in ast.walk(f):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == param \
                    and node.attr not in api:
                found.add(f"{getattr(f, 'name', 'lambda')}: {param}.{node.attr}")
    return sorted(found)


def test_a_plugin_py_uses_the_plugin_api_of_its_run_alone():
    """ARCHITECTURE.md: of the run it is handed, a plugin.py uses the plugin API alone (api.py's
    Run), never run.stage or another attribute outside it."""
    api = plugin_api()
    wrong = {str(p.relative_to(REPO)): found for p in sorted((REPO / "plugins").glob("*/plugin.py"))
             if (found := run_accesses(p.read_text(), api))}
    assert not wrong, wrong


def test_the_plugin_api_is_runs_public_names_but_its_internals():
    api = plugin_api()
    assert {"pass_value", "config", "env", "name", "dir", "token", "has_token", "die", "on_exit"} <= api
    assert not api & ({"stage", "tokens", "who", "_current"})


HOOKED = "def register(api):\n    api.on_start(start)\n\n"


@pytest.mark.parametrize("text, found", [
    (HOOKED + "def start(run):\n    run.stage.get('WORKSPACE_MIRROR')\n", ["start: run.stage"]),
    (HOOKED + "def start(run):\n    run.on_exit(run._current(tidy))\n", ["start: run._current"]),
    (HOOKED + "def start(ctx):\n    return ctx.tokens.token('github-app', 'repo')\n", ["start: ctx.tokens"]),
    (HOOKED + "def start(run):\n    helper(1, run)\n\ndef helper(n, r):\n    r.stage.out('x')\n", ["helper: r.stage"]),
    (HOOKED + "def start(run):\n    helper(r=run)\n\ndef helper(r):\n    return r.who\n", ["helper: r.who"]),
    (HOOKED + "def start(run):\n    def tidy():\n        run.stage.call('x')\n    run.on_exit(tidy)\n", ["start: run.stage"]),
    ("def has_sysbox(run):\n    return run.stage\n", ["has_sysbox: run.stage"]),
    ("def register(api):\n    @api.on_exit\n    def tidy(ctx):\n        ctx.stage.call('x')\n", ["tidy: ctx.stage"]),
    ("def register(api):\n    api.on_start(lambda ctx: ctx.stage.get('X'))\n", ["lambda: ctx.stage"]),
    ("def register(api):\n    api.after_host_stages(fn=settle)\n\ndef settle(ctx):\n    return ctx.who\n",
     ["settle: ctx.who"]),
    ("def register(api):\n    hooks(a=api)\n\ndef hooks(a):\n    a.on_start(start)\n\ndef start(ctx):\n    ctx.stage.out('x')\n",
     ["start: ctx.stage"]),
    ("def register(plugin):\n    @plugin.on_start\n    def start(ctx):\n        return ctx.tokens\n", ["start: ctx.tokens"]),
    (HOOKED + "def start(run):\n    run.pass_value('X', run.config('.x', 1))\n    run.env['Y'] = run.name + str(run.dir)\n"
              "    if run.has_token('t'):\n        run.put_credential('c', run.token('t'))\n", []),
    (HOOKED + 'def start(run):\n    """Never run.stage."""\n    # nor run._current\n    run.die("run.stage")\n', []),
    (HOOKED + "def start(run):\n    other(run.env)\n\ndef other(env):\n    return env.stage\n", []),
    (HOOKED + "def start(run):\n    p = run.dir / 'x'\n    def tidy(path=p):\n        path.unlink()\n    run.on_exit(tidy)\n", []),
])
def test_a_use_of_the_run_outside_the_plugin_api_is_reported_and_the_api_is_not(text, found):
    assert run_accesses(text, plugin_api()) == found


# --- SVC-51: a service alone writes its files (part 1: the credentials service's) ----------------------

# What writes a file: opens one to write, replaces, removes or renames one, makes a directory or a
# link, changes a mode.
WRITES = re.compile(r"""(?x)
    \bopen\(.*,\s*["'][wax+]  |  \.write_(?:text|bytes)\(  |  \bos\.(?:replace|rename|unlink|remove|mkdir|makedirs|chmod|symlink|link)\(
    |  \.(?:unlink|mkdir|chmod|symlink_to|rename|replace|touch)\(  |  \bshutil\.(?:rmtree|copy\w*|move)\(""")
# What names the credentials service's place: /run/credentials's files on the host (its directory,
# credentials/), which the credentials service alone writes (SVC-50).
CREDENTIALS_PLACE = re.compile(r"claude-sandbox/credentials|credentials_dir|/run/credentials|credentials-dir")


def host_code() -> list[str]:
    """The host code SVC-51 holds: a plugin's or an agent's plugin.py, agent.py and host/ modules, and
    the interfaces' and services' modules on the host."""
    found = []
    for path in tracked():
        parts = path.split("/")
        if not path.endswith(".py") or "tests" in parts or "container" in parts:
            continue
        if parts[0] in ("plugins", "agents") and (parts[-1] in ("plugin.py", "agent.py") or "host" in parts):
            found.append(path)
        elif parts[0] == "src" and parts[1] in ("interfaces", "services") and "host" in parts:
            found.append(path)
    return found


def place_writes(path: str, text: str, place: re.Pattern, owner: str) -> list[str]:
    """Each line of `path` that writes a file in a service's place (what `place` names), as
    "path:line"; none in the service's own code (`owner`, its folder)."""
    if path.startswith(owner):
        return []
    found = []
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.split("#", 1)[0]
        if WRITES.search(stripped) and place.search(stripped):
            found.append(f"{path}:{i}")
    return found


def credential_writes(path: str, text: str) -> list[str]:
    """Each line of `path` that writes a file in the credentials service's place, as "path:line"."""
    return place_writes(path, text, CREDENTIALS_PLACE, "src/services/credentials/")


def test_SVC_51_no_host_code_but_the_credentials_service_writes_a_runs_credentials():
    """SVC-50, SVC-51 (part 1): the credentials a run's container gets go through the credentials
    service; no plugin, agent, interface or other service writes a file in its place."""
    wrong = [w for path in host_code() for w in credential_writes(path, (REPO / path).read_text())]
    assert not wrong, f"written in the credentials service's place by another than it (SVC-50): {wrong}"


@pytest.mark.parametrize("path, text, found", [
    ("plugins/a-plugin/host/worker.py", 'open(os.path.join(args.credentials_dir, "key"), "w").write(k)\n', ["plugins/a-plugin/host/worker.py:1"]),
    ("plugins/netbird/plugin.py", 'x = 1\nPath(home, ".local/state/claude-sandbox/credentials", "k").write_text(k)\n',
     ["plugins/netbird/plugin.py:2"]),
    ("agents/an-agent/agent.py", 'os.replace(tmp, "/run/credentials/token")\n', ["agents/an-agent/agent.py:1"]),
    ("plugins/netbird/plugin.py", 'run.put_credential("netbird-setup-key", key)\n', []),
    ("plugins/netbird/plugin.py", '# open(credentials_dir, "w")\nprint("/run/credentials")\n', []),
    ("src/services/credentials/host/daemon.py", 'os.replace(tmp, "/run/credentials/x")\n', []),
])
def test_SVC_51_a_write_in_the_credentials_services_place_is_reported_naming_file_and_line(path, text, found):
    assert credential_writes(path, text) == found


# --- SVC-51 (part 2: the plugin data service's: the web UI's items) -------------------------------------

# What names the plugin data service's place for the web UI's items: its directory (plugin-data/), and
# the items files that plugins kept themselves before (items.json, --items-file).
ITEMS_PLACE = re.compile(r"claude-sandbox/plugin-data|plugin_data_dir|items\.json|items_file|items-file")


def item_writes(path: str, text: str) -> list[str]:
    """Each line of `path` that writes a file in the plugin data service's place for the web UI's items."""
    return place_writes(path, text, ITEMS_PLACE, "src/services/plugin_data/")


def test_SVC_51_no_host_code_but_the_plugin_data_service_writes_the_web_uis_items():
    """SVC-50, SVC-51 (part 2): the web UI's items a plugin lists go through the plugin data service
    (DATA-09); no plugin, agent, interface or other service writes them in a file of its own."""
    wrong = [w for path in host_code() for w in item_writes(path, (REPO / path).read_text())]
    assert not wrong, f"the web UI's items written by another than the plugin data service (SVC-50): {wrong}"


@pytest.mark.parametrize("path, text, found", [
    ("plugins/a-plugin/plugin.py", 'os.replace(tmp, state / "items.json")\n', ["plugins/a-plugin/plugin.py:1"]),
    ("plugins/a-plugin/host/worker.py", 'x = 1\nwith open(self.items_file, "w") as fh:\n', ["plugins/a-plugin/host/worker.py:2"]),
    ("plugins/a-plugin/plugin.py", 'Path(home, ".local/state/claude-sandbox/plugin-data/x").write_text(t)\n', ["plugins/a-plugin/plugin.py:1"]),
    ("plugins/a-plugin/plugin.py", 'run.data.put("run", "items", json.dumps(items))\n', []),
    ("plugins/a-plugin/plugin.py", '# os.replace(tmp, "items.json")\nprint("items.json")\n', []),
    ("src/services/plugin_data/host/daemon.py", 'os.replace(tmp, folder / "items.json")\n', []),
])
def test_SVC_51_a_write_of_the_web_uis_items_is_reported_naming_file_and_line(path, text, found):
    assert item_writes(path, text) == found


# --- SVC-51 (part 5): no host code writes in a place another owns ---------------------------------------
#
# A plugin or an agent writes no file on the host itself (SVC-50): every write in its plugin.py,
# agent.py, host/ modules and the programs it ships there is one in another's place, but what of those runs in a
# container alone, which it says itself (IN_ONE_ALONE). A service writes its own directory alone: a
# write of a service's module (or an interface's) that names another service's place is one. A write
# is what Python does to the file system (WRITE_CALLS, WRITE_METHODS, an open to write) and each
# file-writing command the code starts (WRITING_COMMANDS: through subprocess, os.system, os.popen,
# os.exec*, os.spawn*, or a shell's -c).

WRITE_CALLS = {f"os.{f}" for f in ("replace", "rename", "renames", "remove", "unlink", "rmdir", "removedirs", "mkdir",
                                   "makedirs", "symlink", "link", "chmod", "lchmod", "chown", "lchown", "truncate",
                                   "mkfifo", "mknod")} | \
              {f"shutil.{f}" for f in ("copy", "copy2", "copyfile", "copytree", "copymode", "copystat", "move", "rmtree",
                                       "chown", "make_archive", "unpack_archive")}
# Path's methods that write (`replace` and `rename` with the one argument Path's take: str.replace takes two).
WRITE_METHODS = {"write_text", "write_bytes", "touch", "mkdir", "rmdir", "unlink", "symlink_to", "hardlink_to",
                 "link_to", "chmod", "lchmod"}
ONE_ARGUMENT_METHODS = {"replace", "rename"}
OPEN_TO_WRITE = re.compile(r"[rbtU]*[wax+][rwaxbtU+]*(?::\w*)?")  # a mode that writes: "w", "a", "xb", "r+", "w:gz"
WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND"}
WRITING_COMMANDS = {"mkdir", "rm", "rmdir", "ln", "chmod", "chown", "chgrp", "mv", "cp", "touch", "tee", "install",
                    "truncate", "unlink", "link", "mkfifo", "mknod", "shred", "rsync", "dd", "mktemp"}
STARTS = {f"subprocess.{f}" for f in ("run", "call", "check_call", "check_output", "Popen", "getoutput",
                                       "getstatusoutput")} | {"os.system", "os.popen"}
SHELLS = {"sh", "bash", "dash", "zsh", "ksh"}
WRAPPERS = {"sudo", "env", "nohup", "nice", "timeout", "exec", "command", "xargs"}  # what starts the command after it
# Each service's place (SVC-10: its directory under ~/.local/state/claude-sandbox, the sandbox service's
# the projects' data and the plugins' volumes too, SBX-09, SBX-37), by the folder of its modules.
SERVICE_PLACES = {
    "src/services/agent/": r"claude-sandbox/agent\b",
    "src/services/credentials/": r"claude-sandbox/credentials\b",
    "src/services/credproxy/": r"claude-sandbox/credproxy\b",
    "src/services/delegation/": r"claude-sandbox/delegation\b",
    "src/services/plugin_data/": r"claude-sandbox/plugin-data\b",
    "src/services/poll/": r"claude-sandbox/poll\b",
    "src/services/sandbox/": r"claude-sandbox/sessions\b|claude-sandbox/data\b|claude-sandbox/plugins\b",
}
# A function of a host/ program that writes no file on the host, for it runs in a container alone (its plugin's own, or that of its run's jobs), has this comment on its first line.
IN_ONE_ALONE = re.compile(r"^\s*(?:async )?def (\w+)\(.*# in a container alone \(SVC-50\)$", re.M)


def is_host_program(path: str) -> bool:
    """A Python file of the host code SVC-51 holds: a plugin's or an agent's plugin.py, agent.py and
    what is in its host/ (a module, or a program without .py it starts), a service's or an
    interface's modules on the host."""
    parts = path.split("/")
    if "tests" in parts or "container" in parts or "acceptance" in parts:
        return False
    if parts[0] in ("plugins", "agents") and len(parts) > 2:
        mine = parts[2] in ("plugin.py", "agent.py") if len(parts) == 3 else parts[2] == "host"
    else:
        mine = parts[0] == "src" and len(parts) > 2 and parts[1] in ("services", "interfaces")
    if not mine:
        return False
    if path.endswith(".py"):
        return True
    if Path(path).suffix:
        return False
    try:
        return bool(re.match(r"#!.*\bpython", (REPO / path).read_text(errors="replace").split("\n", 1)[0]))
    except OSError:
        return False


def _dotted(node, aliases: dict) -> str:
    """A called name as `module.name` (os.replace), through the file's imports; "" for none."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    parts.append(aliases.get(node.id, node.id))
    return ".".join(reversed(parts))


def _aliases(tree) -> dict:
    """What each name a file imports stands for: {"rmtree": "shutil.rmtree", "sp": "subprocess"}."""
    found = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                found[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for a in node.names:
                found[a.asname or a.name] = f"{node.module}.{a.name}"
    return found


def _text(node) -> str | None:
    """The text a string expression holds, as far as it is written out (an f-string's or a sum's
    constant parts; what is filled in, a word "X"); None for no string."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) else "X" for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Mod)):
        left, right = _text(node.left), _text(node.right)
        if left is None and right is None:
            return None
        return (left if left is not None else "X") + (right if right is not None else "X")
    return None


def _writes_command(words: list) -> bool:
    """Whether an argv (its words: str, or None for one not written out) starts a file-writing command."""
    words = list(words)
    while words and isinstance(words[0], str) and (os.path.basename(words[0]) in WRAPPERS or words[0].startswith("-")
                                                   or re.fullmatch(r"\w+=.*", words[0])):
        words.pop(0)
    if not words or not isinstance(words[0], str):
        return False
    first = os.path.basename(words[0])
    if first in SHELLS:
        return any(isinstance(w, str) and _writes_shell(w) for w in words[1:])
    return first in WRITING_COMMANDS


def _writes_shell(script: str) -> bool:
    """Whether a shell's command line starts a file-writing command (any of its commands)."""
    for command in re.split(r"[;&|\n()`]|\$\(|&&|\|\|", script):
        try:
            words = shlex.split(command, posix=True)
        except ValueError:
            words = command.split()
        if _writes_command(words):
            return True
    return False


def _argv(node) -> list | None:
    """An argv written out as a list or tuple: its words (None for one that is not a string)."""
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_text(e) for e in node.elts]
    return None


def _is_write(call: ast.Call, aliases: dict) -> bool:
    """Whether the call writes a file, or starts a command that does."""
    name = _dotted(call.func, aliases)
    args, kwargs = call.args, {k.arg: k.value for k in call.keywords}
    if name in WRITE_CALLS:
        return True
    if name in ("open", "io.open", "builtins.open") or (isinstance(call.func, ast.Attribute) and call.func.attr == "open"
                                                        and name not in ("os.open", "webbrowser.open")):
        modes = [kwargs.get("mode"), *args[:2]]
        return any(isinstance(m, ast.Constant) and isinstance(m.value, str) and OPEN_TO_WRITE.fullmatch(m.value)
                   for m in modes if m is not None)
    if name == "os.open":
        flags = args[1] if len(args) > 1 else kwargs.get("flags")
        return flags is not None and any(isinstance(n, ast.Attribute) and n.attr in WRITE_FLAGS for n in ast.walk(flags))
    if isinstance(call.func, ast.Attribute) and not name.startswith(("os.", "shutil.")):
        if call.func.attr in WRITE_METHODS:
            return True
        if call.func.attr in ONE_ARGUMENT_METHODS and len(args) == 1 and not kwargs:
            return True
    # A command started: its argv, or a shell's command line.
    if name in STARTS:
        first = args[0] if args else kwargs.get("args")
        if first is None:
            return False
        argv = _argv(first)
        if argv is not None:
            return _writes_command(argv)
        script = _text(first)
        return script is not None and _writes_shell(script)
    if re.fullmatch(r"os\.(?:exec|spawn)\w+|os\.posix_spawnp?|asyncio\.create_subprocess_(?:exec|shell)", name):
        rest = args[1:] if name.startswith("os.spawn") else args
        if not rest:
            return False
        if name.endswith("_shell"):
            script = _text(rest[0])
            return script is not None and _writes_shell(script)
        return _writes_command([_text(rest[0])] + [w for a in rest[1:2] for w in (_argv(a) or [])][1:])
    return False


def host_writes(path: str, text: str) -> list[tuple[int, str, str]]:
    """Each write of a host Python file: (line, the call's source, the function it is in)."""
    tree = ast.parse(text)
    aliases = _aliases(tree)
    found = []

    def visit(node, function):
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) else function
            if isinstance(child, ast.Call) and _is_write(child, aliases):
                found.append((child.lineno, ast.get_source_segment(text, child) or "", function))
            visit(child, inner)
    visit(tree, "")
    return found


def foreign_writes(path: str, text: str) -> list[str]:
    """Each line of host code `path` that writes in a place SVC-50 gives another owner, as "path:line"."""
    parts = path.split("/")
    found = []
    for line, source, function in host_writes(path, text):
        if parts[0] in ("plugins", "agents"):  # a plugin or an agent: no file on the host is its own
            if function in IN_ONE_ALONE.findall(text):
                continue
            found.append(f"{path}:{line}")
            continue
        others = [place for owner, place in SERVICE_PLACES.items() if not path.startswith(owner)]
        if any(re.search(place, source) for place in others):
            found.append(f"{path}:{line}")
    return sorted(set(found), key=lambda w: (w.rsplit(":", 1)[0], int(w.rsplit(":", 1)[1])))


def test_SVC_50_SVC_51_no_host_code_writes_in_a_place_another_owns():
    """SVC-50, SVC-51: a plugin or an agent writes no file on the host itself, nor starts a command that does; a service writes in no other
    service's place. Each write found is named by its file and line."""
    wrong = [w for path in tracked() if is_host_program(path) for w in foreign_writes(path, (REPO / path).read_text())]
    assert not wrong, "written on the host by another than the place's owner (SVC-50): " + " ".join(wrong)


# --- STO-14: a service's state is reached through the storage port alone -----------------------------------
#
# What uses the port (outside layer 3) or its backend (outside the port), and a service that opens another
# namespace than its own, is read off the imports and the calls. For the files, each path expression is worked
# out as far as the code writes it out (Places): a string, a sum, an f-string, a `/`, os.path.join, a constant or
# a variable of the file, a function of it that answers one, a service's own directory (self.dir, wire.directory)
# and a run's in it (run.dir). What is only known as it runs is an X, and matches a `*` alone.

STORAGE_PORT = "src/orchestration/host/storage.py"  # the one user of its backends
PORT_MODULE = "orchestration.host.storage"
STATE_PLACE = re.compile(r"(?:^|/)\.local/state/claude-sandbox(?:/+(.*))?$", re.S)
# Each service's working files (ARCHITECTURE.md › What stays out of the port), under claude-sandbox; `**`: and
# all below. The directories on the way to them are too.
WORKING = {
    "sandbox": ("sessions/*/log", "sessions/runs/*/sockets/**", "sessions/runs/*/plan/**", "sessions/runs/*/plan.next/**",
                "sessions/runs/*/page-logs/**"),
    "agent": ("agent/homes/**",),
    "credentials": ("credentials/runs/*/credentials/**", "credentials/runs/*/.put-*"),  # a credential, as it is put in place
    "plugin-data": ("plugin-data/files/**", "plugin-data/runs/*/files/**"),
    "credproxy": (),
    "delegation": ("delegation",),  # the directory itself, which it looks at as it starts (SEC-59)
    "poll": (),
    "interface": ("service.key", "*/runs/*/*/**"),  # what every service's server half does for it
}
ITEMS = ("run.json", "home.json", "tied.json", "meta.json", "state.json")  # files of kept items, beside working files
NAME = rf"(?!(?:{'|'.join(map(re.escape, ITEMS))})(?:/|$))[^/]*"  # what a `*` stands for: any name but those
# Files that name a place there and may, each with why.
NAMES_A_PLACE = {
    "src/broker/sandbox_api.py": "root's too: which directory of the stack's volume is which of the user's home in a container (STK-21)",
    "src/broker/broker.py": "root's (STO-14 is about drivers, plugins and agents): the directories a mount may come from (SEC-118)",
    "src/broker/stack.py": "root's: what no option has mounted, the state among it (SEC-122), and the keys, which it makes (STK-29)",
}
READ_CALLS = {"open", "io.open", "os.open", "os.listdir", "os.scandir", "os.walk", "os.stat", "os.lstat", "os.readlink", "os.access",
              "glob.glob", "glob.iglob"} | {f"os.path.{f}" for f in ("exists", "lexists", "isfile", "isdir", "islink", "getsize", "getmtime")}
READ_METHODS = {"open", "read_text", "read_bytes", "iterdir", "glob", "rglob", "exists", "is_file", "is_dir", "is_symlink", "stat",
                "lstat", "readlink", "walk"}
# What may be done to a directory on the way to a working file: made, closed to others, looked at, entered, removed once empty.
ON_THE_WAY = {"mkdir", "makedirs", "chmod", "rmdir", "exists", "lexists", "isdir", "is_dir", "is_symlink", "islink", "stat", "lstat", "open"}


class Places:
    """The paths of a Python file: `of(node)`, the texts an expression may be."""

    def __init__(self, path: str, tree):
        from services.interface import wire
        self.wire, self.aliases = wire, _aliases(tree)
        self.service = path.split("/")[2].replace("_", "-") if path.startswith("src/services/") else ""
        own = "*" if self.service == "interface" else wire.DIRECTORIES.get(self.service, "X")
        self.own = f"~/{wire.STATE}/{own.replace('*', 'X')}"
        self.inside, self.functions = {}, {}  # node: the function and the class it is in; a function's name: it

        def visit(node, function, cls):
            for child in ast.iter_child_nodes(node):
                self.inside[child] = (function, cls)
                is_function = isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                if isinstance(child, ast.FunctionDef):
                    self.functions[child.name] = child
                visit(child, child if is_function else function, child if isinstance(child, ast.ClassDef) else cls)
        visit(tree, tree, None)
        self.assigned = {}  # (the function or the class it is in, a name or "self.name"): the expressions it is given
        for node, (function, cls) in self.inside.items():
            targets = node.targets if isinstance(node, ast.Assign) else [node.target] if isinstance(node, (ast.AnnAssign, ast.For, ast.comprehension)) else []
            value = node.iter if isinstance(node, (ast.For, ast.comprehension)) else getattr(node, "value", None)
            for target in targets if value is not None else ():
                where = cls if isinstance(target, ast.Attribute) else function
                if isinstance(target, (ast.Name, ast.Attribute)):
                    self.assigned.setdefault((where, ast.unparse(target)), []).append(value)
        self.tree, self.working_on = tree, set()

    def of(self, node) -> set:
        if node is None or node in self.working_on or len(self.working_on) > 40:
            return {"X"}
        self.working_on.add(node)
        try:
            return set(sorted(self._of(node))[:50]) or {"X"}
        finally:
            self.working_on.discard(node)

    def join(self, *parts) -> set:
        texts = {""}
        for part in parts:
            texts = {b if b.startswith(("/", "~")) else f"{a}/{b}".strip("/") if not a.startswith(("/", "~")) else f"{a}/{b}"
                     for a in texts for b in self.of(part)}
        return texts

    def named(self, node, name: str) -> set | None:
        """What a name, or a `self.name`, was given: in its function (or class), else in the module."""
        function, cls = self.inside.get(node, (self.tree, None))
        given = self.assigned.get((cls if "." in name else function, name)) or ([] if "." in name else self.assigned.get((self.tree, name)))
        return set().union(*map(self.of, given)) if given else None

    def _of(self, node) -> set:
        if isinstance(node, ast.Constant):
            return {node.value} if isinstance(node.value, str) else {"X"}
        if isinstance(node, (ast.Tuple, ast.List)):  # what a loop goes over
            return set().union(*map(self.of, node.elts))
        if isinstance(node, ast.IfExp):
            return self.of(node.body) | self.of(node.orelse)
        if isinstance(node, ast.BoolOp):
            return set().union(*map(self.of, node.values))
        if isinstance(node, ast.JoinedStr):
            texts = {""}
            for v in node.values:
                texts = {a + b for a in texts for b in self.of(v.value if isinstance(v, ast.FormattedValue) else v)}
            return texts
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Div):
                return self.join(node.left, node.right)
            if isinstance(node.op, ast.Add):
                return {a + b for a in self.of(node.left) for b in self.of(node.right)}
            if isinstance(node.op, ast.Mod):
                return {re.sub(r"%[sd]", "X", a) for a in self.of(node.left)}
        if isinstance(node, ast.Name):
            return self.named(node, node.id) or {"X"}
        if isinstance(node, ast.Attribute):
            return self._attribute(node)
        if isinstance(node, ast.Call):
            return self._call(node)
        return {"X"}

    def _attribute(self, node) -> set:
        text, dotted = ast.unparse(node), _dotted(node, self.aliases)
        if dotted.startswith("services.interface.wire.") and isinstance(getattr(self.wire, node.attr, None), str):
            return {getattr(self.wire, node.attr)}
        if node.attr == "parent":
            return {t.rsplit("/", 1)[0] for t in self.of(node.value)}
        found = self.named(node, text) if text.startswith("self.") else None
        if found and any(STATE_PLACE.search(t) for t in found):
            return found
        if node.attr == "dir" and self.service:  # a service's directory, or a run's in it
            return {f"{self.own}/runs/X"} if re.search(r"(?:^|\.)run\.dir$", text) else {self.own} if text in ("self.dir", "sessions.dir") else {"X"}
        return found or {"X"}

    def _call(self, node) -> set:
        name, args = _dotted(node.func, self.aliases), node.args
        last = name.rsplit(".", 1)[-1] if name else getattr(node.func, "attr", "")
        if name in ("pathlib.Path.home", "Path.home"):
            return {"~"}
        if name in ("pathlib.Path", "pathlib.PurePath", "os.path.join"):
            return self.join(*args)
        if name in ("str", "os.fspath", "os.path.expanduser", "os.path.abspath", "os.path.realpath", "os.path.normpath", "sorted", "reversed", "list") and args:
            return self.of(args[0])
        if name.startswith("services.interface.wire."):
            root = f"~/{self.wire.STATE}"
            return {"state": {root}, "key_file": {f"{root}/{self.wire.KEY}"}}.get(last) or (
                {f"{root}/{self.wire.DIRECTORIES.get(t, t)}" for t in self.of(args[0])} if last == "directory" and args else {"X"})
        if isinstance(node.func, ast.Attribute):
            on = node.func.value
            if last == "joinpath":
                return self.join(on, *args)
            if last in ("with_name", "with_suffix") and args:
                return {f"{t.rsplit('/', 1)[0]}/{b}" for t in self.of(on) for b in (self.of(args[0]) if last == "with_name" else {"X"})}
            if last in ("resolve", "absolute", "expanduser", "strip", "rstrip"):
                return self.of(on)
            if last == "run_dir" and self.service:
                return {f"{self.own}/runs/X"}
        function = self.functions.get(last) if not name or name in self.functions or name == f"self.{last}" else None
        if function is not None:  # one of this file's: what it answers
            return set().union({"X"}, *(self.of(r.value) for r in ast.walk(function) if isinstance(r, ast.Return) and r.value is not None))
        return {"X"}


def in_state(texts) -> set[str]:
    """Of an expression's texts, the places under claude-sandbox: the rest of each path ("" for the directory
    itself), without what a message goes on with after it."""
    return {re.sub(r"/+", "/", re.match(r"[^\s:()]*", m[1] or "")[0]).strip("/") for t in texts if (m := STATE_PLACE.search(t))}


def matches(place: str, pattern: str) -> bool:
    """Whether `place` is one `pattern` names: a `*` any name or a part of one, a last `**` whatever is below."""
    deep = pattern.endswith("/**")
    regex = NAME.join(map(re.escape, pattern.removesuffix("/**").split("*"))) + ("(?:/.*)?" if deep else "")
    return re.fullmatch(regex, place) is not None


def leads_to(place: str, pattern: str) -> bool:
    """Whether `place` is a directory on the way to what `pattern` names."""
    names, wanted = place.split("/") if place else [], pattern.removesuffix("/**").split("/")
    return len(names) < len(wanted) and all(matches(n, w) for n, w in zip(names, wanted))


def past_a_services_state(path: str, text: str) -> list[str]:
    """STO-14: each line of host code `path` that uses the storage port or its backend and may not, opens a
    namespace that is not its service's, or reaches or names a place under claude-sandbox it may not:
    "path:line what it does"."""
    own = component_of(path)
    if own == "storage":
        return []
    tree, found = ast.parse(text), set()
    places, serves = Places(path, tree), layer(own) == SERVICE_LAYER
    for line, module in imports_at(text, path):
        if component_of_module(module) == "storage" and path != STORAGE_PORT:
            found.add((line, f"imports {module}, the storage port's backend"))
        if (module == PORT_MODULE or module.startswith(PORT_MODULE + ".")) and not serves and own != "orchestration":
            found.add((line, f"imports {module}, the storage port"))
    uses_port = any(v.startswith(PORT_MODULE) for v in places.aliases.values())
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "over" and uses_port and path != STORAGE_PORT:
            found.add((node.lineno, "names the storage port's backend"))
        if isinstance(node, ast.Call) and _dotted(node.func, places.aliases) == f"{PORT_MODULE}.Storage":
            given = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == "service"), None)
            if places.of(given) != {places.service}:
                found.add((node.lineno, "opens a namespace that is not its service's, or that it does not write out"))
    if serves:
        found |= _reached(tree, places)
    elif path not in NAMES_A_PLACE and own != "orchestration":
        found |= _named(tree, places, own == SERVICE_CLIENT)
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def _reached(tree, places: Places) -> set:
    """Of a service's module: each call that reads, lists, writes, renames or removes a file under claude-sandbox
    that is no working file of its service's (WORKING)."""
    working = WORKING.get(places.service, ())
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func, places.aliases)
        method = node.func.attr if isinstance(node.func, ast.Attribute) else name
        by_method = isinstance(node.func, ast.Attribute) and not name.startswith(("os.", "shutil.", "glob.", "io."))
        if not (_is_write(node, places.aliases) or name in READ_CALLS or (by_method and method in READ_METHODS)):
            continue
        if by_method and method == "glob" and node.args:  # in a working directory, or of names no kept item has
            for on, pattern in ((o, p) for o in in_state(places.of(node.func.value)) for p in places.of(node.args[0])):
                kept = any(fnmatch.fnmatch(item, pattern) for item in ITEMS)
                if not any(matches(on, w) for w in working) and (kept or not any(matches(f"{on}/{pattern}", w) for w in working)):
                    found.add((node.lineno, f"lists claude-sandbox/{on}/{pattern}, not working files of its own alone"))
            continue
        operands = [node.func.value] if by_method and method != "open" else [*node.args[:2], *([node.func.value] if by_method else [])]
        for place in {p for o in [*operands, *(node.args[:1] if by_method and method in ONE_ARGUMENT_METHODS else [])] for p in in_state(places.of(o))}:
            on_the_way = method.rsplit(".", 1)[-1] in ON_THE_WAY and any(leads_to(place, w) for w in working)
            if not on_the_way and not any(matches(place, w) for w in working):
                found.add((node.lineno, f"reaches claude-sandbox/{place}, no working file of its own"))
    return found


def _named(tree, places: Places, client: bool) -> set:
    """Of other host code: each expression that names a place under claude-sandbox; but the service client (`client`), which reads the one of the
    driver's and the stack's executor's tokens that its container has (SEC-100), may name these and their directory."""
    found, inner = set(), set()
    may = {"", "X", *places.wire.TOKENS.values()} if client else set()
    docstrings = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                  and n.body and isinstance(n.body[0], ast.Expr)}
    for node in ast.walk(tree):  # outermost first: a part of a path that was looked at whole is not looked at again
        if id(node) in inner or id(node) in docstrings or not isinstance(node, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Call, ast.Attribute)):
            continue
        named = in_state(places.of(node))
        if named:
            inner |= {id(n) for n in ast.walk(node)}
            if named - may:
                found.add((node.lineno, f"names claude-sandbox/{sorted(named - may)[0]}"))
    return found


def test_STO_14_a_services_state_is_reached_through_the_storage_port_alone():
    import sys
    if str(REPO / "src") not in sys.path:
        sys.path.insert(0, str(REPO / "src"))
    wrong = [w for p in FILES if is_host_python(p) for w in past_a_services_state(p, (REPO / p).read_text())]
    assert not wrong, "Past the storage port (STO-14):\n  " + "\n  ".join(wrong)
    assert all((REPO / p).is_file() for p in NAMES_A_PLACE)


SVC = "src/services/{}/host/x.py"
HOME_STATE = 'os.path.expanduser("~/.local/state/claude-sandbox/{}")'


@pytest.mark.parametrize("path, text, lines", [
    # the port and its backend
    ("plugins/a/host/x.py", "import os\nfrom orchestration.host.storage import Storage\n", [2]),
    ("drivers/a-driver/infra/x.py", "from infra import storage\n", []),
    (SVC.format("agent"), "from storage import files\nimport storage.files\n", [1, 2]),
    ("src/orchestration/host/docker.py", "from storage import files\n", [1]),
    (STORAGE_PORT, "import storage as backends\nfrom storage import files\n", []),
    (SVC.format("agent"), 'from orchestration.host.storage import Storage as S\nS.over("files", "agent", {})\n', [2]),
    # a namespace
    (SVC.format("plugin_data"), 'from orchestration.host.storage import Storage\nStorage("plugin-data", {})\nStorage("agent", {})\n', [3]),
    (SVC.format("agent"), 'from orchestration.host import storage\nME = "agent"\nstorage.Storage(ME, {})\ndef f(who):\n    storage.Storage(who, {})\n', [5]),
    # a service's files, however their path is put together
    (SVC.format("agent"), f"import os\nopen({HOME_STATE.format('agent/runs/a/home.json')})\nopen({HOME_STATE.format('agent/homes/a/x')})\n", [2]),
    (SVC.format("credentials"), 'class C:\n    def f(self, run, name):\n        (run.dir / "credentials" / name).unlink()\n        (run.dir / "run.json").unlink()\n', [4]),
    (SVC.format("credentials"), 'from pathlib import Path\nTOP = Path.home() / ".local" / "state"\ndef f():\n    at = TOP / "claude-sandbox" / "credentials"\n    return list((at / "runs").iterdir())\n', [5]),
    (SVC.format("sandbox"), 'FILES = ("sock", "exit")\nclass S:\n    def __init__(self, sessions):\n        self.dir = sessions.dir / self.id\n'
                            '    def f(self):\n        for name in FILES:\n            (self.dir / name).unlink()\n        (self.dir / "log").unlink()\n', [7]),
    (SVC.format("sandbox"), 'class S:\n    def f(self, run):\n        self.run_dir(run).mkdir()\n        (run.dir / "sockets").iterdir()\n        self.dir.iterdir()\n', [5]),
    (SVC.format("agent"), 'class D:\n    def folder(self, run):\n        return self.dir / "homes" / f"{run}"\n    def f(self, run):\n'
                               '        self.folder(run).rmdir()\n        (self.dir / f"other-{run}").rmdir()\n', [6]),
    (SVC.format("credentials"), 'from services.interface import wire\nimport os\nos.listdir(wire.directory("agent"))\n(wire.directory("credentials") / "runs" / "a" / "credentials" / "x").read_text()\n', [3]),
    (SVC.format("sandbox"), 'class C:\n    def f(self, run):\n        list(run.dir.glob("sockets"))\n        list(run.dir.glob("*"))\n        list(run.dir.glob("*.json"))\n'
                              '        list((run.dir / "sockets").glob("*"))\n', [4, 5]),
    ("src/services/interface/server/x.py", 'class S:\n    def f(self, run, n):\n        (run.dir / n).unlink()\n        (run.dir / "run.json").read_text()\n', [4]),
    # everyone else's names of them
    ("plugins/a/host/x.py", 'import os\nX = os.path.join(os.path.expanduser("~"), ".local/state", "claude-sandbox", "sessions", "offers.json")\n', [2]),
    ("agents/a/agent.py", 'X = f"{home}/.local/state/claude-sandbox/driver.token"\nY = f"{home}/.local/state/claude-sandbox/agent"\n', [1, 2]),
    ("drivers/a/x.py", '"""~/.local/state/claude-sandbox/runs"""\n# ~/.local/state/claude-sandbox/runs\nX = "~/.local/share/claude-sandbox/data"\n', []),
    ("src/interfaces/service/host/x.py", 'from services.interface import wire\nclass C:\n    def __init__(self, folder):\n        self.dir = folder or wire.directory("sandbox")\n'
                                         '    def f(self, run):\n        return self.dir / "runs" / run / "run.json"\n', [4, 6]),
    ("src/interfaces/driver/host/installer.py", 'X = "~/.local/state/claude-sandbox/driver.token"\n', [1]),
    ("src/interfaces/service/host/x.py", 'X = "~/.local/state/claude-sandbox/driver.token"\nY = "~/.local/state/claude-sandbox/service.key"\n', [2]),
])
def test_STO_14_a_reach_past_the_storage_port_is_reported_with_its_line(path, text, lines):
    found = past_a_services_state(path, text)
    assert sorted({int(w.split(" ")[0].rsplit(":", 1)[1]) for w in found}) == lines, found


# --- USR-01: nobody opens the user's own files -----------------------------------------------------------------
#
# What lies in the user's home, or is named by a setting or by a variable of the user's, no code of the sandbox's opens, lists or looks at. Each path expression is worked out as for
# STO-14 (UserPlaces: a variable of an environment too). Held to it is all host code: the services, the driver interface with its jobs, the drivers, the plugins and the agents; but for what is the
# sandbox's own in a home (OF_THE_SANDBOXS), what a run's plan has for a hook, which finds it by the variables of PLANNED, and MAY_OPEN. A service or a driver is in a container whose home has nothing of the user's anyway.

OF_THE_SANDBOXS = re.compile(r"~/\.(?:local/state/claude-sandbox|local/share/claude-sandbox|agent-workspaces|config/claude-sandbox/environment)(?:/.*)?", re.S)
PLANNED = {"SANDBOX_SETTINGS_DIR", "SANDBOX_HOST_CERTIFICATES"}  # AUTH-24, USR-03
OF_THE_USERS = {"SANDBOX_SETTINGS_DIR", "PROJECT_CONFIG_FILE", "GOOGLE_APPLICATION_CREDENTIALS", "CLOUDSDK_CONFIG"}  # what would name a file or a directory of the user's
[CARRIES] = [p for p in FILES if re.fullmatch(r"drivers/[^/]+/carry\.py", p)]
MAY_OPEN = {  # {file: ({the functions in it that may}, why)}
    CARRIES: ({"place", "written", "taken"}, "the file that run.sh's export and import name (CFG-30, CFG-31)"),
    "src/orchestration/host/stack.py": ({"held", "added"}, "what install.sh's flags name, and the host's certificates (STK-37)"),
    "src/interfaces/driver/host/installer.py": ({"link", "launchers"}, "the commands that install.sh links into ~/.local/bin"),
    "src/storage/files.py": ({"_top"}, "the directories on the way to the sandbox's own"),
}
# What the run's process, its executor's jobs and the drivers take from the plan, or ask a service for (USR-02, USR-19), and so do not work out of what the user has entered themselves.
OF_A_RUN = {f"src/interfaces/driver/host/{name}.py" for name in (
    "run_job", "stages", "stage", "container", "holds", "run_jobs", "credentials", "plugin_data", "executor")}
ASKED_BY_DRIVERS = tuple(f"src/interfaces/driver/host/{name}.py" for name in ("sessions", "settings", "offered", "records", "agents", "delegation", "suggest", "pages", "views"))
DRIVERS = ("drivers/", *ASKED_BY_DRIVERS)
# The functions of the driver interface that do: called by none of OF_A_RUN or DRIVERS, nor by what of runs.py is the run's process's (carry_out and what it calls).
READERS = {"config.load_project", "config.load_group_agent", "config.group_agent", "config.project_file", "config.project_group",
           "checks.check_config", "checks.check_role", "checks.groups", "checks.known", "settings_job.answer",
           "scopes.load_system", "scopes.load_group", "scopes.load_roles", "auth.load", "auth.apply_auth", "entered.of", "entered.read",
           "plan.gathered", "plan.known", "runs.plan_of"}
IN_RUNS_PY = {"carry_out", "_run_staged"}


class UserPlaces(Places):
    """Places, a variable read from an environment being a place of its own: "/$NAME", HOME "~"."""

    def _of(self, node) -> set:
        name = None
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and self._environment(node.value):
            name = node.slice.value
        elif isinstance(node, ast.Call) and node.args and isinstance(node.args[0], ast.Constant) and (
                isinstance(node.func, ast.Attribute) and node.func.attr == "get" and self._environment(node.func.value)
                or _dotted(node.func, self.aliases) == "os.getenv"):
            name = node.args[0].value
        if isinstance(name, str):
            return {"~" if name == "HOME" else f"/${name}"}
        return super()._of(node)

    @staticmethod
    def _environment(node) -> bool:
        return re.search(r"(?:^|\.)(?:env|environ|stage_env)$", ast.unparse(node)) is not None


def users_file(text: str, hook: bool, named: set) -> str | None:
    """What of the user's own the path `text` is, for code that is a plugin's or an agent's (`hook`) or not; None: nothing, or what it may open. `named`: the variables that hold a path a setting names."""
    text = re.sub(r"(?<!^)/+", "/", text)
    if text.startswith("~/"):  # one that cannot be told ("X") is a place that is worked out: the sandbox's own (STO-14's to look at)
        return None if text.startswith("~/X") or OF_THE_SANDBOXS.fullmatch(text) else f"{text} of the user's home"
    variable = re.match(r"/\$(\w+)", text)
    if variable is None or hook and variable[1] in PLANNED:
        return None
    return f"what {variable[1]} names" if variable[1] in OF_THE_USERS else f"the path a setting names, {variable[1]}" if variable[1] in named else None


def manifest_of(path: str) -> dict:
    top, name, *_ = path.split("/")
    file = REPO / top / name / {"plugins": "plugin.json", "agents": "agent.json"}[top]
    return json.loads(file.read_text()) if file.is_file() else {}


def named_paths(manifests: list[dict]) -> set[str]:
    """The variables of the settings that name a path."""
    return {s["env"] for m in manifests for s in m.get("settings") or [] if s.get("type") == "path" and s.get("env")}


def opened_of_the_users(path: str, text: str, named: set) -> list[str]:
    """USR-01: each line of host code `path` that opens, lists or looks at one of the user's own files and may not: "path:line what"."""
    tree, found = ast.parse(text), set()
    places, hook = UserPlaces(path, tree), path.startswith(("plugins/", "agents/"))
    may = {id(n) for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) and f.name in MAY_OPEN.get(path, (set(),))[0] for n in ast.walk(f)}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or id(node) in may:
            continue
        name = _dotted(node.func, places.aliases)
        by_method = isinstance(node.func, ast.Attribute) and not name.startswith(("os.", "shutil.", "glob.", "io."))
        if not (_is_write(node, places.aliases) or name in READ_CALLS or name.startswith("shutil.") or by_method and node.func.attr in READ_METHODS):
            continue
        for place in {p for o in [*([node.func.value] if by_method else []), *node.args[:2]] for p in places.of(o)}:
            what = users_file(place, hook, named)
            if what is not None:
                found.add((node.lineno, f"opens {what}"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def reads_as_a_driver(path: str, text: str) -> list[str]:
    """Each line of the run's own code in the driver interface, or of a driver's, that works out what the user has entered: "path:line what it calls"."""
    tree, found = ast.parse(text), set()
    aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for a in node.names:
                within = (node.module or "").rsplit(".", 1)[-1]
                aliases[a.asname or a.name] = a.name if within in ("", "host") else f"{within}.{a.name}"
    module = Path(path).stem
    parts = [tree] if path in OF_A_RUN or path.startswith(DRIVERS) else [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in IN_RUNS_PY]
    for part in parts:
        for node in ast.walk(part):
            if isinstance(node, ast.Call):
                name = _dotted(node.func, aliases)
                name = name if "." in name else f"{module}.{name}"
                if name in READERS:
                    found.add((node.lineno, f"calls {name}, which goes by what the user has entered"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def test_USR_01_no_code_of_the_sandboxs_opens_a_file_of_the_users():
    host = sorted({p for p in tracked() if p.startswith(("src/", "drivers/", "plugins/", "agents/")) and (is_host_python(p) or is_host_program(p))})
    assert OF_A_RUN | set(ASKED_BY_DRIVERS) | set(MAY_OPEN) <= set(host)
    owners = {"/".join(p.split("/")[:2]) for p in host if p.startswith(("plugins/", "agents/"))}
    named = named_paths([manifest_of(o + "/") for o in owners])
    wrong = [w for path in host for w in opened_of_the_users(path, (REPO / path).read_text(), named)]
    assert not wrong, "The user's own files are nobody's to open (USR-01):\n  " + "\n  ".join(wrong)


def test_USR_02_USR_19_the_run_and_the_drivers_go_by_the_plan_and_by_what_the_services_answer():
    drivers = {p for p in tracked() if is_host_python(p) and p.startswith(DRIVERS)}
    runs = "src/interfaces/driver/host/runs.py"
    wrong = [w for path in sorted(OF_A_RUN | drivers | {runs}) for w in reads_as_a_driver(path, (REPO / path).read_text())]
    assert IN_RUNS_PY <= set(re.findall(r"^def (\w+)", (REPO / runs).read_text(), re.M))
    assert not wrong, "What the user has entered is worked out by the stack's executor alone:\n  " + "\n  ".join(wrong)


@pytest.mark.parametrize("path, text, lines", [
    (SVC.format("poll"), 'import os\nopen(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))\nprint(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "x"))\n', [2]),
    (SVC.format("poll"), 'import os\nTOP = os.path.expanduser("~/.config/claude-sandbox")\ndef f():\n    return os.listdir(TOP + "/projects")\n', [4]),
    (SVC.format("poll"), 'from pathlib import Path\n(Path.home() / ".config/claude-sandbox/environment").read_text()\n(Path.home() / ".local/state/claude-sandbox/poll/x").read_text()\n', []),
    (SVC.format("agent"), 'def f(env):\n    return open(env.get("A_DIR") + "/x")\n', [2]),
    ("src/interfaces/driver/host/plan.py", 'from pathlib import Path\ndef f(env):\n    (Path(env["HOME"]) / ".an-agent").iterdir()\n    open(env["GOOGLE_APPLICATION_CREDENTIALS"])\n', [3, 4]),
    (CARRIES, 'import os\nHERE = os.path.expanduser("~/x")\ndef taken():\n    return open(HERE)\ndef other():\n    return open(HERE)\n', [6]),
    ("plugins/a/plugin.py", 'def start(run):\n    open(run.env["SANDBOX_SETTINGS_DIR"] + "/auth.json")\n    open(run.env["A_DIR"])\n    open(run.env["SANDBOX_HOST_CERTIFICATES"])\n', [3]),
    ("plugins/a/host/x.py", 'import os\nfrom pathlib import Path\ndef f(run):\n    d = Path(run.env["HOME"], ".ssh")\n    d.exists()\n    str(d)\n', [5]),
])
def test_USR_01_a_user_s_file_opened_is_reported_with_its_line(path, text, lines):
    found = opened_of_the_users(path, text, {"A_DIR"})
    assert [int(w.split(" ")[0].rsplit(":", 1)[1]) for w in found] == lines, found


def test_USR_01_a_driver_that_works_a_run_out_or_opens_a_file_for_one_is_reported():
    cli, asks = "drivers/a-driver/main.py", ASKED_BY_DRIVERS[0]
    assert reads_as_a_driver(cli, "from interfaces.driver.host import runs, scopes\nruns.parse([])\nruns.plan_of({}, {})\nscopes.load_roles({})\n") == [
        f"{cli}:3 calls runs.plan_of, which goes by what the user has entered", f"{cli}:4 calls scopes.load_roles, which goes by what the user has entered"]
    assert [w.split(" ")[0] for w in reads_as_a_driver(asks, "from . import runs\ndef planned(a, env):\n    return runs.plan_of(runs.parse(a), env)\n")] == [f"{asks}:3"]
    for path in (cli, asks, "drivers/a-driver/domain/x.py", "src/interfaces/driver/host/records.py"):
        assert reads_as_a_driver(path, "from interfaces.driver.host import auth\nauth.load({})\n") == [f"{path}:2 calls auth.load, which goes by what the user has entered"]
        assert len(opened_of_the_users(path, 'import os\nopen(os.path.join(os.environ["SANDBOX_SETTINGS_DIR"], "auth.json"))\n', set())) == 1


def test_USR_01_the_run_s_process_that_works_its_plan_out_again_is_reported():
    text = "from .config import load_project\nfrom . import auth\ndef carry_out(p):\n    load_project(p)\ndef _run_staged(p):\n    auth.load(p)\ndef plan_of(o):\n    load_project(o)\n"
    assert [w.split(" ")[0] for w in reads_as_a_driver("src/interfaces/driver/host/runs.py", text)] == [f"src/interfaces/driver/host/runs.py:{n}" for n in (4, 6)]


# --- no process ID, no plugin code, no address, no key where it does not belong ------------------------
#
# SVC-82, SVC-83, SVC-84 and SEC-101 (ARCHITECTURE.md, rules 13, 35, 41, 43, 44): read off the calls, the literals
# and the imports of each host Python file, comments and docstrings aside. Every exception is named here, with why.

CROSSING = ("src/services/", "src/interfaces/", "drivers/", "plugins/", "agents/")  # what SVC-82 holds
PROCESS_ARG = re.compile(r"(?:.*_)?(?:p?pids?|process_ids?)")  # an op's argument that is a process ID, by its name
# Where a process ID may go in the process that has it: a call on the process itself, a line of its own diagnostics, a
# temporary file's name (with_name), which nobody reads it from; and a function of the same file (goes_to).
OWN_USE = re.compile(r"os\.(?:kill|killpg|waitpid|setpgid|getpgid|getsid)|(?:.*\.)?(?:debug|info|warning|error|with_name)|say|warn")
# What hands on what it is given: the call around it says where it goes.
PASSES_ON = re.compile(r"str|int|repr|dict|list|tuple|set|sorted|json\.dumps|.*\.(?:encode|format|join|get)")
SUPERVISORS = {  # whose processes adopt what a job, or a call in one, leaves, and look for their own descendants (SVC-42, SVC-82)
    "src/interfaces/driver/host/executor.py": "one for each job (JOB-01, POLL-36)",
    "src/interfaces/plugin/host/api.py": "in_process: one for a call within a job",
}


def _parents(tree) -> dict:
    return {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}


def _is_pid(node, aliases, tainted) -> bool:
    if isinstance(node, ast.Call):
        return _dotted(node.func, aliases) in ("os.getpid", "os.getppid", "os.fork")
    if isinstance(node, ast.Attribute):
        return node.attr == "pid" and isinstance(node.ctx, ast.Load)
    return isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load) and node.id in tainted


def process_ids_crossing(path: str, text: str) -> list[str]:
    """SVC-82: each line of host code `path` that declares a process ID as an op's argument, hands one on, looks a
    process up under /proc by one, or signals a process nobody says it started: "path:line what it does"."""
    tree = ast.parse(text)
    aliases, parents, found = _aliases(tree), _parents(tree), set()
    given = {}  # a name: what it is given
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    given.setdefault(target.id, []).append(node.value)
    tainted = {name for name, values in given.items() for v in values if _is_pid(v, aliases, ())}
    here = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}

    def goes_to(node) -> str | None:
        """The call a process ID is handed to, None where it stays."""
        while (above := parents.get(node)) is not None:
            if isinstance(above, ast.Call) and node is not above.func:
                name = _dotted(above.func, aliases) or f"X.{getattr(above.func, 'attr', '')}"
                if OWN_USE.fullmatch(name) or name in here:
                    return None
                if not PASSES_ON.fullmatch(name):
                    return name
            elif isinstance(above, (ast.Compare, ast.stmt, ast.comprehension, ast.Subscript)):
                return None
            node = above
        return None

    for node in ast.walk(tree):
        if _is_pid(node, aliases, tainted) and (to := goes_to(node)):
            found.add((node.lineno, f"hands a process ID to {to}"))
        if not isinstance(node, ast.Call):
            continue
        name, method = _dotted(node.func, aliases), getattr(node.func, "attr", "")
        if method == "op":
            found |= {(node.lineno, f"declares the process ID '{k.value}' as an op's argument") for part in (*node.args, *(k.value for k in node.keywords))
                      for d in ast.walk(part) if isinstance(d, ast.Dict) for k in d.keys
                      if isinstance(k, ast.Constant) and isinstance(k.value, str) and PROCESS_ARG.fullmatch(k.value)}
        if path in SUPERVISORS:
            continue
        for arg in node.args[:1]:
            said = _text(arg)
            by_id = isinstance(arg, (ast.JoinedStr, ast.BinOp)) and re.match(r"/proc/X", said or "")
            if by_id or (said is not None and re.fullmatch(r"/proc/?", said)):
                found.add((node.lineno, "looks processes up under /proc"))
        if name in ("os.kill", "os.killpg", "signal.pidfd_send_signal") and node.args:
            who = node.args[0]
            if not (_is_pid(who, aliases, tainted) and _dotted(getattr(who, "func", who), aliases) != "os.getppid"):
                found.add((node.lineno, "signals a process by an ID it was given or found"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


LOADERS = {"interfaces.plugin.host.api.load", "interfaces.agent.host.agents.load", "interfaces.service.host.provider.load_provider"}
RUNS_A_FILE = re.compile(r"(?:runpy|importlib)\..*|exec|compile|os\.(?:exec|spawn|posix_spawn)\w*")
PLUGIN_CODE = re.compile(r"(?:^|/)(?:plugin|agent)\.py$")
DECLARED_COMMANDS = {"signIn", "signedIn", "suggest", "models"}  # the keys of a manifest that name a program
REGISTERED_COMMANDS = {"server_argv", "on_status_argv", "commands"}  # what register(api) kept of one
ROOTS_OF_CODE = {"plugin_root", "agent_root"}  # a program under these is a plugin's or an agent's


def starts_code(path: str, text: str) -> list[str]:
    """SVC-83: each line of `path` that loads a plugin.py or an agent.py, or starts a program of a plugin's or an
    agent's or a command its manifest or its register(api) names: "path:line what it does"."""
    tree, found = ast.parse(text), set()
    aliases = _aliases(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _dotted(node.func, aliases)
        if name in LOADERS:
            found.add((node.lineno, f"loads plugin or agent code ({name})"))
        if not (name in STARTS or RUNS_A_FILE.fullmatch(name)):
            continue
        for part in [n for a in (*node.args, *(k.value for k in node.keywords)) for n in ast.walk(a)]:
            if isinstance(part, ast.Constant) and isinstance(part.value, str) and PLUGIN_CODE.search(part.value):
                found.add((node.lineno, f"runs a {part.value.rsplit('/', 1)[-1]}"))
            elif isinstance(part, ast.Subscript) and isinstance(part.slice, ast.Constant) and part.slice.value in DECLARED_COMMANDS:
                found.add((node.lineno, f"starts the command a manifest declares as {part.slice.value}"))
            elif isinstance(part, ast.Attribute) and part.attr in REGISTERED_COMMANDS:
                found.add((node.lineno, "starts a command a register(api) named"))
            elif isinstance(part, ast.Call) and _dotted(part.func, aliases).rsplit(".", 1)[-1] in ROOTS_OF_CODE:
                found.add((node.lineno, "starts a program of a plugin's or an agent's"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


DRIVER_INTERFACE = "src/interfaces/driver/host/"
RUNS_PROCESS = f"{DRIVER_INTERFACE}__main__.py"  # a run as a process of its own


def not_run_as_a_script(text: str) -> str:
    """The text of a Python file without what it does only where it is itself the program (`if __name__ == "__main__"`):
    what importing it does, its line numbers kept."""
    lines = text.splitlines()
    for node in ast.parse(text).body:
        if isinstance(node, ast.If) and "__main__" in ast.unparse(node.test) and "__name__" in ast.unparse(node.test):
            lines[node.lineno - 1:node.end_lineno] = [""] * (node.end_lineno - node.lineno + 1)
    return "\n".join(lines) + "\n"


def imported_by_drivers(texts: dict[str, str]) -> set[str]:
    """The modules of the driver interface (of `texts`: {path: text}) that a driver or a run's process imports, directly or
    through another of them."""
    def of(path: str, text: str) -> set[str]:
        found = set()
        for _, module in imports_at(not_run_as_a_script(text) if path != RUNS_PROCESS else text, path):
            if module.startswith("interfaces.driver.host"):
                rel = "src/" + module.replace(".", "/")
                found |= {p for p in (f"{rel}.py", f"{rel}/__init__.py") if p in texts}
        return found
    looking = [p for p in texts if p.startswith("drivers/") or p == RUNS_PROCESS]
    reached = set(looking)
    while looking:
        path = looking.pop()
        new = of(path, texts[path]) - reached
        reached |= new
        looking += new
    return {p for p in reached if p.startswith(DRIVER_INTERFACE)}


def service_ports() -> set[int]:
    return {json.loads(f.read_text())["port"] for f in REPO.glob("src/services/*/service.json")}


CONNECTS = "services.interface.connection"  # what opens a connection to a service
MAY_CONNECT = {"src/interfaces/service/host/client.py": "the client half", "src/interfaces/service/host/poll.py": "its polling service's"}
ADDRESS_VARIABLE = "CLAUDE_SANDBOX_SERVICES"


def names_an_address(path: str, text: str, ports: set[int]) -> list[str]:
    """SVC-84: each line of host code outside the service interface that names a service's port, the variable that says where
    the services are or a daemon.sock, or opens a connection to a service itself: "path:line what it does"."""
    tree, found = ast.parse(text), set()
    number = re.compile(rf"(?<!\d)(?:{'|'.join(map(str, sorted(ports)))})(?!\d)")
    for line, value in python_literals(text):
        if m := number.search(value):
            found.add((line, f"names a service's port ({m[0]})"))
        for word in (ADDRESS_VARIABLE, "daemon.sock"):
            if word in value:
                found.add((line, f"names {word}"))
    found |= {(n.lineno, f"names a service's port ({n.value})") for n in ast.walk(tree)
              if isinstance(n, ast.Constant) and type(n.value) is int and n.value in ports}
    if path not in MAY_CONNECT:
        found |= {(line, f"imports {module}, which connects to a service") for line, module in imports_at(text, path)
                  if module == CONNECTS or module.startswith(CONNECTS + ".")}
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def names_the_key(path: str, text: str) -> list[str]:
    """SEC-101: each line of host code that names the service key's file, or makes a token: "path:line what it does"."""
    tree = ast.parse(text)
    aliases = _aliases(tree)
    found = {(line, "names the service key's file") for line, value in python_literals(text) if "service.key" in value}
    for node in ast.walk(tree):
        if isinstance(node, (ast.Attribute, ast.Name)) and (name := _dotted(node, aliases)).startswith("services.interface.wire."):
            what = {"sign": "makes a token", "verify": "works out a token", "key_file": "names the service key's file",
                    "KEY": "names the service key's file"}.get(name.rsplit(".", 1)[-1])
            if what:
                found.add((node.lineno, what))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def host_texts() -> dict[str, str]:
    return {p: (REPO / p).read_text() for p in FILES if is_host_python(p)}


def test_SVC_82_no_process_id_crosses_from_one_component_to_another():
    wrong = [w for p, text in host_texts().items() if p.startswith(CROSSING) for w in process_ids_crossing(p, text)]
    assert not wrong, "A process ID crosses, or is looked up (SVC-82):\n  " + "\n  ".join(wrong)
    assert all((REPO / p).is_file() for p in SUPERVISORS)


def test_SVC_83_no_driver_and_no_service_runs_plugin_or_agent_code():
    texts = host_texts()
    held = imported_by_drivers(texts) | {p for p in texts if p.startswith(("drivers/", "src/services/"))}
    wrong = [w for p in sorted(held) for w in starts_code(p, texts[p])]
    assert not wrong, "Plugin or agent code outside a job executor's jobs (SVC-83):\n  " + "\n  ".join(wrong)
    # The jobs' own modules do load it: were they seen as nobody's to import, or the check blind, this would say so.
    assert not {f"{DRIVER_INTERFACE}{m}.py" for m in ("jobs", "stages", "run_jobs", "view_jobs", "agent_jobs", "executor")} & held
    assert starts_code(f"{DRIVER_INTERFACE}stages.py", texts[f"{DRIVER_INTERFACE}stages.py"])


def test_SVC_84_only_the_service_interface_knows_where_a_service_is():
    ports = service_ports()
    wrong = [w for p, text in host_texts().items() if component_of(p) != SERVICE_INTERFACE for w in names_an_address(p, text, ports)]
    assert not wrong, "A service's address outside the service interface (SVC-84):\n  " + "\n  ".join(wrong)
    assert all((REPO / p).is_file() for p in MAY_CONNECT)


def test_SEC_101_only_the_services_and_roots_program_read_the_service_key():
    wrong = [w for p, text in host_texts().items() if layer(component_of(p)) != SERVICE_LAYER and p not in NAMES_A_PLACE
             for w in names_the_key(p, text)]
    assert not wrong, "The service key outside the services and root's program (SEC-101):\n  " + "\n  ".join(wrong)


def lines_of(found: list[str]) -> list[int]:
    return sorted({int(w.split(" ")[0].rsplit(":", 1)[1]) for w in found})


@pytest.mark.parametrize("path, text, lines", [
    ("plugins/a/plugin.py", "import os\nme = os.getpid()\nrun.data.put('run', 'k', json.dumps({'pid': me}))\n", [3]),
    ("plugins/a/plugin.py", "import os, subprocess\np = subprocess.Popen(['a', str(os.getpid())])\np.send_signal(15)\nos.killpg(p.pid, 9)\nlog.info(f'{p.pid}')\n", [2]),
    ("src/services/a/host/x.py", 'service.op("open", args={"run": "string", "owner_pid": "integer"})\nservice.op("x", args={"id": "string"})\n', [1]),
    ("drivers/a/x.py", 'import os\nfrom pathlib import Path\nPath("/proc").glob("[0-9]*")\nPath(f"/proc/{n}/stat").read_text()\nopen("/proc/self/cgroup")\nopen(f"/proc/self/fd/{n}")\n', [3, 4]),
    ("drivers/a/x.py", "import os\nos.kill(os.getppid(), 1)\nos.kill(os.getpid(), 15)\npid = os.fork()\nos.kill(pid, 9)\ndef f(who):\n    os.kill(who, 0)\n", [2, 7]),
    ("src/interfaces/driver/host/executor.py", 'import os\nos.listdir("/proc")\nos.kill(found, 9)\nask(pid=os.getpid())\n', [4]),
])
def test_SVC_82_a_process_id_that_crosses_is_reported_with_its_line(path, text, lines):
    assert lines_of(process_ids_crossing(path, text)) == lines


@pytest.mark.parametrize("text, lines", [
    ("from interfaces.plugin.host.api import load, plugin_config\nload(p, root)\nplugin_config({}, 'a')\n", [2]),
    ("import subprocess\nsubprocess.run([sys.executable, str(folder / 'agent.py')])\nsubprocess.run([sys.executable, 'main.py'])\n", [2]),
    ("import subprocess\nsubprocess.Popen(api.server_argv)\nsubprocess.Popen(manifest['signIn'])\nsubprocess.Popen(manifest['name'])\n", [2, 3]),
    ("import os\nfrom interfaces.plugin.host.plugins import plugin_root\nos.execv(plugin_root() / 'a' / 'b', [])\nprint(plugin_root())\n", [3]),
])
def test_SVC_83_plugin_code_loaded_or_started_is_reported_with_its_line(text, lines):
    assert lines_of(starts_code("drivers/a/x.py", text)) == lines


def test_SVC_83_what_a_driver_imports_is_followed_but_not_what_a_program_does_as_itself():
    of = DRIVER_INTERFACE
    found = imported_by_drivers({
        "drivers/a/main.py": "from interfaces.driver.host import one\n", f"{of}one.py": "from . import two\n", f"{of}two.py": "import os\n"
        "if __name__ == '__main__':\n    from interfaces.driver.host import jobs\n", f"{of}jobs.py": "", f"{of}three.py": "from . import one\n",
        RUNS_PROCESS: "from interfaces.driver.host import runs\n", f"{of}runs.py": "def f():\n    from .late import x\n", f"{of}late.py": ""})
    assert found == {f"{of}{m}.py" for m in ("one", "two", "runs", "late", "__main__")}


@pytest.mark.parametrize("path, text, lines", [
    ("drivers/a/x.py", '"""17810"""\nX = "http://127.0.0.1:17810/"\nY = 17811\nZ = 178101\nW = "117810"\n', [2, 3]),
    ("plugins/a/plugin.py", 'import os\nos.environ.get("CLAUDE_SANDBOX_SERVICES")\nX = "a/daemon.sock"\n', [2, 3]),
    ("src/interfaces/driver/host/x.py", "from services.interface import connection\n", [1]),
    ("src/interfaces/service/host/client.py", "from services.interface.connection import greet\n", []),
])
def test_SVC_84_an_address_is_reported_with_its_line(path, text, lines):
    assert lines_of(names_an_address(path, text, {17810, 17811})) == lines


@pytest.mark.parametrize("text, lines", [
    ('from services.interface import wire\nwire.sign("driver", key)\nwire.encode({})\nwire.key_file()\n', [2, 4]),
    ('from services.interface.wire import sign as made\nmade("driver", key)\nX = "/service.key"\nY = "driver.token"\n', [2, 3]),
])
def test_SEC_101_a_use_of_the_key_is_reported_with_its_line(text, lines):
    assert lines_of(names_the_key("src/interfaces/service/host/x.py", text)) == lines


# --- SVC-88: nothing of the host's crosses a container's boundary ------------------------------------------
#
# ARCHITECTURE.md, rule 45, read off each host Python file as the checks above; the host's few shell scripts are the installation and the
# launchers, which start Python and nothing else (test_the_launchers_are_posix_sh_that_start_python_and_nothing_else).

# What SVC-88 leaves out and does use such a thing: the broker (layer 1) and these. The rest that it leaves out (the installers' other Python,
# the stack's executor's own jobs, USR-04) uses none, and is held to it like all other code.
MAY_NAME_THE_HOSTS = {
    ADAPTER[0]: "the Docker adapter, which hands the broker a volume's directory over the broker's socket",
}
SOCKET_SERVERS = re.compile(r"socketserver\.(?:Threading|Forking)?Unix\w+|(?:.*\.)?(?:start_unix_server|open_unix_connection|create_unix_server|create_unix_connection)")
SYSTEMD_RUN = re.compile(r"(?<![\w.-])systemd-run(?![\w-])")
PATH_MADE = re.compile(r"str|(?:pathlib\.)?(?:Pure)?(?:Posix)?Path|os\.fspath|os\.path\.\w+")  # a call that answers a path


def _is_path(node) -> bool:
    """Whether an expression is a path as it is written (a text put together among them), not a value that came from elsewhere."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str) and node.value.startswith(("/", "~"))
    return _text(node) is not None or isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) or \
        isinstance(node, ast.Call) and PATH_MADE.fullmatch(_dotted(node.func, {})) is not None


def _given(node) -> dict:
    """What a map that is written out has under each name: {"source": …} and dict(source=…)."""
    if isinstance(node, ast.Dict):
        return {k.value: v for k, v in zip(node.keys, node.values) if isinstance(k, ast.Constant)}
    if isinstance(node, ast.Call) and _dotted(node.func, {}) == "dict":
        return {k.arg: k.value for k in node.keywords}
    return {}


def of_the_host(path: str, text: str) -> list[str]:
    """SVC-88: each line of host code `path` that names a path of the host as a mount's source, uses a unix socket that has a path or a name,
    or starts systemd-run: "path:line what it does"."""
    tree = ast.parse(text)
    aliases, found = _aliases(tree), set()
    paired = {id(n) for call in ast.walk(tree) if isinstance(call, ast.Call) and _dotted(call.func, aliases) == "socket.socketpair" for n in ast.walk(call)}
    for line, value in python_literals(text):
        if value == "host_path":
            found.add((line, "names a path of the host as a mount's source"))
        if value == "AF_UNIX":  # multiprocessing.connection's family
            found.add((line, "uses a unix socket"))
        if SYSTEMD_RUN.search(value):
            found.add((line, "starts systemd-run"))
    for node in ast.walk(tree):
        if isinstance(node, ast.keyword) and node.arg == "host_path":
            found.add((node.value.lineno, "names a path of the host as a mount's source"))
        given = _given(node)
        if {"source", "target"} <= set(given) and _is_path(given["source"]):
            found.add((given["source"].lineno, "names a path of the host as a mount's source"))
        if isinstance(node, (ast.Attribute, ast.Name)) and id(node) not in paired:
            name = _dotted(node, aliases)
            if name == "socket.AF_UNIX" or SOCKET_SERVERS.fullmatch(name):
                found.add((node.lineno, "uses a unix socket"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


# What starts a process and returns while it runs, and what waits for it: a method of what it answered, or an os.wait*() of the ID it did.
LEAVES_RUNNING = re.compile(r"subprocess\.Popen|asyncio\.create_subprocess_(?:exec|shell)|os\.popen|multiprocessing\.Process|os\.(?:fork|forkpty|posix_spawnp?|spawn\w+)|pty\.fork")
WAITS_FOR = {"wait", "communicate", "join"}
IN_THE_BACKGROUND = re.compile(r"(?<![&<>|])&(?![&>])")  # a shell's


def _within(scope):
    """The nodes of a function (or a file) but for those of the functions in it, which run at another time."""
    for child in ast.iter_child_nodes(scope):
        if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            yield child
            yield from _within(child)


def left_running(path: str, text: str) -> list[str]:
    """SVC-88: each line of a plugin's or an agent's host code where a function starts a process that it does not wait for: "path:line what it does"."""
    tree = ast.parse(text)
    aliases, parents, found = _aliases(tree), _parents(tree), set()
    for scope in [tree, *(n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))]:
        calls = [n for n in _within(scope) if isinstance(n, ast.Call)]
        waited = {ast.unparse(c.func.value) for c in calls if isinstance(c.func, ast.Attribute) and c.func.attr in WAITS_FOR}
        waited |= {ast.unparse(c.args[0]) for c in calls if re.fullmatch(r"os\.waitpid|os\.wait4", _dotted(c.func, aliases)) and c.args}
        for call in calls:
            name = _dotted(call.func, aliases)
            if name in STARTS and any(IN_THE_BACKGROUND.search(_text(a) or "") for a in call.args[:1]):
                found.add((call.lineno, "leaves a process of a shell's running"))
            if not LEAVES_RUNNING.fullmatch(name) or name.startswith("os.spawn") and call.args and _dotted(call.args[0], aliases) == "os.P_WAIT":
                continue
            node = call
            while isinstance(parents.get(node), ast.Await):
                node = parents[node]
            above = parents.get(node)
            if isinstance(above, ast.Assign):
                names = {ast.unparse(t) for t in above.targets}
            elif isinstance(above, (ast.AnnAssign, ast.NamedExpr)):
                names = {ast.unparse(above.target)}
            else:
                names = set()
            at_once = isinstance(above, ast.Attribute) and above.attr in WAITS_FOR and isinstance(parents.get(above), ast.Call)  # as it is started
            if not at_once and not names & waited and not (isinstance(above, ast.withitem) and name == "subprocess.Popen"):  # whose end waits for it
                found.add((call.lineno, f"starts a process ({name}) that it does not wait for: run.start_process is for one that outlives the call"))
    return [f"{path}:{line} {what}" for line, what in sorted(found)]


def test_SVC_88_nothing_of_the_hosts_crosses_a_containers_boundary():
    texts = host_texts()
    held = {p: text for p, text in texts.items() if component_of(p) != "broker" and p not in MAY_NAME_THE_HOSTS}
    wrong = [w for p, text in held.items() for w in of_the_host(p, text)]
    wrong += [w for p, text in held.items() if p.startswith(("plugins/", "agents/")) for w in left_running(p, text)]
    assert not wrong, "A path or a unix socket of the host, systemd-run, or a process left running (SVC-88):\n  " + "\n  ".join(wrong)
    assert all(of_the_host(p, texts[p]) for p in MAY_NAME_THE_HOSTS if p != ADAPTER[0]) and "AF_UNIX" in texts[ADAPTER[0]]  # each still needs to be named


@pytest.mark.parametrize("text, lines", [
    ('"""host_path"""\nX = {"source": {"host_path": "/etc"}, "target": "/m"}\nY["source"] = dict(host_path=p)\n', [2, 3]),
    ('X = [{"source": "/etc", "target": "/m"}]\nY = {"source": f"{home}/x", "target": "/m"}\nZ = dict(source=str(home), target="/m")\nW = {"source": home / "x", "target": "/m"}\n', [1, 2, 3, 4]),
    ('X = {"source": {"volume": v}, "target": "/m"}\nY = {"source": given["source"], "target": "/m"}\nZ = {"source": "a-forge"}\nop("copy", args={"source": "string", "target": "string"})\n', []),
    ("import socket\nsocket.socket(socket.AF_UNIX).bind(p)\na, b = socket.socketpair()\na, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)\nsocket.socket().bind(('', 0))\n", [2]),
    ("import socket as s\nfrom socket import AF_UNIX as U, socket\ns.socket(s.AF_UNIX)\nsocket(U)\n", [3, 4]),
    ("import asyncio, socketserver\nfrom socketserver import ThreadingUnixStreamServer as T\nT(p, h)\nsocketserver.UnixDatagramServer(p, h)\nasyncio.open_unix_connection(p)\nloop.create_unix_server(f, p)\n"
     "socketserver.TCPServer(a, h)\nListener(p, 'AF_UNIX')\n", [3, 4, 5, 6, 8]),
    ('run(["systemd-run", "x"])\nrun(["/usr/bin/systemd-run"])\nos.system("cd /; systemd-run x")\nX = "systemd-runs my-systemd-run"\n# systemd-run\n', [1, 2, 3]),
])
def test_SVC_88_what_is_the_hosts_is_reported_with_its_line(text, lines):
    assert lines_of(of_the_host("drivers/a/x.py", text)) == lines


@pytest.mark.parametrize("text, lines", [
    ("import subprocess as sp\nsp.run(a)\nsp.Popen(a)\nsp.Popen(a).wait()\nout, _ = sp.Popen(a).communicate()\n", [3]),
    ("from subprocess import Popen\ndef f():\n    p = Popen(a)\n    q = Popen(b)\n    p.wait()\ndef g():\n    q.wait()\n", [4]),
    ("import subprocess\ndef f(self):\n    self.p = subprocess.Popen(a)\n    self.p.communicate()\n    with subprocess.Popen(a) as r:\n        pass\n    if (s := subprocess.Popen(a)):\n        s.wait()\n", []),
    ("import subprocess\ndef f():\n    p = subprocess.Popen(a)\n    Thread(target=lambda: p.wait()).start()\n    return lambda: subprocess.Popen(a)\n", [3, 5]),
    ("import asyncio\nasync def f():\n    c = await asyncio.create_subprocess_exec(a)\n    await c.wait()\n    await asyncio.create_subprocess_exec(a)\n", [5]),
    ("import os\npid = os.fork()\nos.waitpid(pid, 0)\nchild = os.fork()\nos.spawnlp(os.P_NOWAIT, a, a)\nos.spawnlp(os.P_WAIT, a, a)\n", [4, 5]),
    ("import os, subprocess\nos.system('sleep 9 &')\nsubprocess.run('a && b 2>&1', shell=True)\nos.popen('ls')\n", [2, 4]),
])
def test_SVC_88_a_process_left_running_is_reported_with_its_line(text, lines):
    assert lines_of(left_running("plugins/a/plugin.py", text)) == lines
