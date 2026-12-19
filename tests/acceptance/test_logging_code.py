"""Acceptance tests of REQUIREMENTS.md › Logging's code-wide rules, checked over the checkout's source
tree: the host's Python code writes user output and diagnostics only through `common.host` (LOG-01,
LOG-08) and no stack trace or bare exception class to user output (LOG-06); the web UI writes nothing
to the browser's console (LOG-07); the host's shell scripts take say, warn and die from one shared
helper (LOG-38) and say what they warn of and die of as `⚠️  COMPONENT: MESSAGE` and
`❌ COMPONENT: MESSAGE` (LOG-39; their behaviour: test_logging_installers.py).

The host's Python code is every .py file under src/, drivers/, plugins/ and agents/ but the tests
and what runs in the container (a `container/` or `bin/` folder: the image's helpers, LOG-14's);
src/common/host is where the functions are, so it is the one place allowed to write itself."""
import ast
import re
from pathlib import Path

from support.harness import REPO

COMMON = REPO / "src/common/host"
TOPS = ("src", "drivers", "plugins", "agents")


def host_python() -> list[Path]:
    found = []
    for top in TOPS:
        for f in sorted((REPO / top).rglob("*.py")):
            parts = f.relative_to(REPO).parts
            if {"tests", "container", "bin", "node_modules", "__pycache__"} & set(parts):
                continue
            if COMMON in f.parents:
                continue
            found.append(f)
    return found


def rel(f: Path) -> str:
    return str(f.relative_to(REPO))


def parents(tree: ast.AST) -> dict:
    up = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            up[child] = node
    return up


def is_stderr(node: ast.AST) -> bool:
    """`sys.stderr` (or a bare `stderr` imported from sys)."""
    return (isinstance(node, ast.Attribute) and node.attr == "stderr" and isinstance(node.value, ast.Name)
            and node.value.id == "sys") or (isinstance(node, ast.Name) and node.id == "stderr")


# --- LOG-01: no module's own say, warn, log or die ------------------------------------------------

OWN = re.compile(r"^_*(say|warn|log|die)$")


def test_LOG_01_no_host_module_defines_a_say_warn_log_or_die_of_its_own():
    """LOG-01: the host's Python code defines no function of its own that writes user output (no
    module's own `say`, `warn`, `log` or `die`, at module level or within a function): it takes them
    from common.host."""
    found = []
    for f in host_python():
        tree = ast.parse(f.read_text(), str(f))
        up = parents(tree)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and OWN.match(node.name) \
                    and not isinstance(up.get(node), ast.ClassDef):
                found.append(f"{rel(f)}:{node.lineno} def {node.name}")
    assert not found, "LOG-01: functions of their own that write user output:\n" + "\n".join(found)


# --- LOG-01, LOG-08: nothing written to standard error but through common.host ----------------------

def test_LOG_01_LOG_08_no_host_module_writes_to_standard_error_itself():
    """LOG-01, LOG-08: what goes to standard error is a warning or refusal (warn, Die: LOG-01) or a
    diagnostic line (get_logger: LOG-08), each through common.host: no `print(…, file=sys.stderr)` and
    no `sys.stderr.write(…)` of the host's code itself."""
    found = []
    for f in host_python():
        tree = ast.parse(f.read_text(), str(f))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            if isinstance(fn, ast.Name) and fn.id == "print" and any(k.arg == "file" and is_stderr(k.value) for k in node.keywords):
                found.append(f"{rel(f)}:{node.lineno} print(…, file=sys.stderr)")
            elif isinstance(fn, ast.Attribute) and fn.attr in ("write", "writelines") and is_stderr(fn.value):
                found.append(f"{rel(f)}:{node.lineno} sys.stderr.{fn.attr}(…)")
    assert not found, "LOG-01, LOG-08: standard error written past common.host:\n" + "\n".join(found)


def test_LOG_08_no_host_module_has_a_logger_of_its_own():
    """LOG-08: diagnostics only through get_logger(COMPONENT) of common.host: no module imports the
    standard library's `logging` to log with a logger of its own (getLogger, basicConfig, a handler)."""
    found = []
    for f in host_python():
        tree = ast.parse(f.read_text(), str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import) and any(a.name == "logging" or a.name.startswith("logging.") for a in node.names):
                found.append(f"{rel(f)}:{node.lineno} import logging")
            elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "logging":
                found.append(f"{rel(f)}:{node.lineno} from {node.module} import …")
    assert not found, "LOG-08: loggers of their own:\n" + "\n".join(found)


def test_LOG_08_get_logger_is_what_the_host_code_logs_with():
    """LOG-08: the host's code writes diagnostics through get_logger(COMPONENT) of common.host, its
    component named as a string: the credentials service (LOG-22, TOK-74) and the gcp-vm plugin
    (LOG-23) among them."""
    using = set()
    for f in host_python():
        tree = ast.parse(f.read_text(), str(f))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", None)) == "get_logger":
                assert node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str), \
                    f"LOG-08: {rel(f)}:{node.lineno}: get_logger's component is named as it is, a string"
                using.add(rel(f))
    for where in ("src/services/credentials/", "plugins/gcp-vm/"):
        assert any(u.startswith(where) for u in using), f"LOG-08: nothing under {where} logs with get_logger"


# --- LOG-06: no stack trace, no bare exception class, in user output --------------------------------

def test_LOG_06_no_stack_trace_and_no_exception_class_name_in_user_output():
    """LOG-06: no stack trace written by the host's code (traceback.print_exc, print_exception,
    print_tb, print_stack), and no refusal or warning (Die, warn) or line said (say) whose text is an
    exception's class name in place of a reason (`type(e).__name__`, `e.__class__.__name__`, `e` an
    exception caught)."""
    found = []
    for f in host_python():
        tree = ast.parse(f.read_text(), str(f))
        caught = {h.name for h in ast.walk(tree) if isinstance(h, ast.ExceptHandler) and h.name}  # `except … as e`
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = getattr(fn, "attr", getattr(fn, "id", None))
            if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name) and fn.value.id == "traceback" \
                    and name in ("print_exc", "print_exception", "print_tb", "print_stack", "print_last"):
                found.append(f"{rel(f)}:{node.lineno} traceback.{name}()")
            if name in ("Die", "warn", "say", "step", "ok"):
                for arg in [*node.args, *(k.value for k in node.keywords)]:
                    for sub in ast.walk(arg):
                        if not (isinstance(sub, ast.Attribute) and sub.attr == "__name__"):
                            continue
                        of = sub.value.args[0] if isinstance(sub.value, ast.Call) and getattr(sub.value.func, "id", None) == "type" \
                            and sub.value.args else sub.value.value if isinstance(sub.value, ast.Attribute) \
                            and sub.value.attr == "__class__" else None
                        if isinstance(of, ast.Name) and of.id in caught:
                            found.append(f"{rel(f)}:{node.lineno} {name}(… {ast.unparse(sub)} …)")
    assert not found, "LOG-06: in user output:\n" + "\n".join(found)


# --- LOG-07: the web UI writes nothing to the browser's console --------------------------------------

def test_LOG_07_the_web_uis_code_writes_nothing_to_the_browsers_console():
    """LOG-07: web/src, plugins/*/web and agents/*/web call no console.log, .info, .warn, .error or
    .debug (their tests aside)."""
    roots = [REPO / "web/src", *sorted(REPO.glob("plugins/*/web")), *sorted(REPO.glob("agents/*/web"))]
    call = re.compile(r"\bconsole\s*\.\s*(log|info|warn|error|debug)\b")
    found = []
    for root in roots:
        for f in sorted(root.rglob("*")):
            if f.suffix not in (".ts", ".tsx", ".js", ".jsx", ".mjs") or not f.is_file():
                continue
            if {"node_modules", "dist", "tests", "__tests__"} & set(f.relative_to(REPO).parts) or ".test." in f.name:
                continue
            for n, line in enumerate(f.read_text(errors="replace").splitlines(), 1):
                if call.search(line) and not line.lstrip().startswith(("//", "*")):
                    found.append(f"{rel(f)}:{n} {line.strip()}")
    assert not found, "LOG-07: the browser's console written:\n" + "\n".join(found)


# --- LOG-38: one shared shell helper ------------------------------------------------------------------

DEFINES = re.compile(r"^\s*(?:function\s+)?(say|warn|die)\s*\(\s*\)", re.M)
CALLS = re.compile(r"(?:^|[;&|{(!]|\b(?:then|else|do)\b)\s*(say|warn|die)\b(?!\s*\()", re.M)
SOURCES = re.compile(r"^\s*(?:\.|source)\s+(\S+)", re.M)


def host_scripts() -> list[Path]:
    """The shell scripts that run on the host from a checkout, install.sh and install-host.sh aside:
    the drivers' install hooks and launchers, run.sh, configure-build-cache.sh."""
    found = [*sorted(REPO.glob("drivers/*/*.sh")), REPO / "run.sh", *sorted((REPO / "src/orchestration/host").glob("*.sh"))]
    return [f for f in found if f.is_file()]


def test_LOG_38_no_host_shell_script_defines_say_warn_or_die_of_its_own():
    """LOG-38: drivers/web/setup.sh and the other shell scripts that run on the host from a checkout
    (install.sh and install-host.sh aside) define no say, warn or die of their own."""
    found = [f"{rel(f)}: {m.group(1)}()" for f in host_scripts() for m in DEFINES.finditer(f.read_text())]
    assert not found, "LOG-38: their own say, warn or die:\n" + "\n".join(found)


def test_LOG_38_the_host_shell_scripts_take_say_warn_and_die_from_one_shared_helper():
    """LOG-38: each host shell script that says, warns or dies sources one shared shell helper of the
    checkout, the same for all, which defines say, warn and die."""
    helpers, users = set(), []
    for f in host_scripts():
        text = f.read_text()
        if not CALLS.search(text):
            continue
        users.append(rel(f))
        sourced = [s.strip("'\"") for s in SOURCES.findall(text)]
        named = {Path(s).name for s in sourced}
        candidates = [h for n in named for h in REPO.rglob(n) if h.is_file() and "node_modules" not in h.parts
                      and {"say", "warn", "die"} <= set(DEFINES.findall(h.read_text(errors="replace")))]
        assert candidates, f"LOG-38: {rel(f)} uses say, warn or die and sources no helper that defines them ({sourced})"
        helpers.add(Path(candidates[0]).name)
    assert users, "LOG-38: no host shell script uses say, warn or die (drivers/web/setup.sh dies)"
    assert len(helpers) == 1, f"LOG-38: not one shared helper: {sorted(helpers)} (sourced by {users})"


# --- LOG-39: what a shell script says when it warns or dies --------------------------------------------

LITERAL = re.compile(r"(❌|⚠️) {1,2}([A-Za-z\-][^'\"\n]*)")
COMPONENT = re.compile(r"^[a-z][a-z0-9._-]*(?: [a-z][a-z0-9._-]*)*: \S")


def test_LOG_39_each_shell_scripts_written_refusal_and_warning_names_its_component_first():
    """LOG-39: each `❌ …` and `⚠️  …` a host shell script (install.sh, install-host.sh, the launchers,
    the drivers' hooks, the shared helper) writes as it is (its text in the script) is
    `❌ COMPONENT: MESSAGE` or `⚠️  COMPONENT: MESSAGE`, COMPONENT the script's name or the component
    it speaks for (a lower-case name: `install.sh`, `run.sh`)."""
    scripts = [REPO / "install.sh", REPO / "install-host.sh", *host_scripts()]
    found = []
    for f in scripts:
        for n, line in enumerate(f.read_text().splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for m in LITERAL.finditer(line):
                if not COMPONENT.match(m.group(2)):
                    found.append(f"{rel(f)}:{n} {m.group(0)[:100]}")
    assert not found, "LOG-39: not `❌ COMPONENT: MESSAGE` / `⚠️  COMPONENT: MESSAGE`:\n" + "\n".join(found)
