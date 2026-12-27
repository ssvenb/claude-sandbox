"""Acceptance tests of what CI runs on a pull request into the default branch and into another branch
(REQUIREMENTS.md, "Tests in CI": CI-05, CI-11, CI-20, CI-21; SPEC-10, SPEC-11 for the model check), through .github/workflows/tests.yml as GitHub runs it:
the "What changed" job's path filter steps (dorny/paths-filter: each filter's patterns matched with
picomatch, `dot` on, a file matching a filter where it matches some of its patterns, or every one of them
under `predicate-quantifier: every`), the job's outputs from them, and each job's `if:` over those outputs,
for a pull request event that changes these files. The workflow is read as text: the standard library
has no YAML parser. Which unit tests a pull request runs (CI-05) is the "What changed" job's steps and the
unit job's run in a small repository of their own, with stand-ins for uv and npm that note what they run."""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
WORKFLOW = REPO / ".github/workflows/tests.yml"
DEFAULT = "main"
INTEG = "claude-code/20261218-integ"


# --- the workflow, read as text ------------------------------------------------------------------------

def jobs(text) -> dict:
    """Each job's text, by its key."""
    body = text[text.index("\njobs:\n") + 1:]
    keys = [(m.start(), m.group(1)) for m in re.finditer(r"^  ([A-Za-z0-9_-]+):\s*$", body, re.M)]
    return {key: body[start:(keys[i + 1][0] if i + 1 < len(keys) else len(body))] for i, (start, key) in enumerate(keys)}


def indent(line) -> int:
    return len(line) - len(line.lstrip())


def block(lines, i) -> list:
    """The lines indented deeper than lines[i] that follow it (blank ones kept)."""
    own, out = indent(lines[i]), []
    for line in lines[i + 1:]:
        if line.strip() and indent(line) <= own:
            break
        out.append(line)
    return out


def scalar(lines, i) -> str:
    """The value of `key: value` at lines[i], a folded `>-` block joined with spaces."""
    value = lines[i].split(":", 1)[1].strip()
    if value in (">-", ">", "|", "|-"):
        return " ".join(line.strip() for line in block(lines, i) if line.strip())
    return value


def mapping(lines) -> dict:
    """The keys at the shallowest indent of these lines, each with its line index."""
    real = [line for line in lines if line.strip() and not line.strip().startswith("#")]
    if not real:
        return {}
    top = min(indent(line) for line in real)
    return {line.strip().split(":", 1)[0]: i for i, line in enumerate(lines)
            if line.strip() and indent(line) == top and not line.strip().startswith(("#", "-")) and ":" in line}


def steps(job) -> list:
    """The job's steps, each its lines from `- ` on."""
    lines = job.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "steps:")
    body, found = block(lines, start), []
    top = min((indent(line) for line in body if line.strip()), default=0)
    for line in body:
        if line.lstrip().startswith("- ") and indent(line) == top:
            found.append([line.replace("- ", "  ", 1)])
        elif found:
            found[-1].append(line)
    return found


def filters(text) -> dict:
    """A paths-filter `filters: |` block: each filter's patterns, `- *anchor` items resolved."""
    lines, anchors, out, current = text.splitlines(), {}, {}, None
    for line in lines:
        bare = re.sub(r"\s+#.*$", "", line).rstrip()
        if not bare.strip() or bare.strip().startswith("#"):
            continue
        head = re.fullmatch(r"\s*([\w-]+):(?:\s*&(\w+))?\s*", bare)
        if head:
            current = out.setdefault(head[1], [])
            if head[2]:
                anchors[head[2]] = current
            continue
        item = bare.strip()[2:].strip().strip("'\"")
        current.extend(anchors[item[1:]] if item.startswith("*") else [item])
    return out


def changes_job():
    """The "What changed" job: its outputs, and its path filter steps (id, if, quantifier, filters)."""
    job = jobs(WORKFLOW.read_text())["changes"]
    lines = job.splitlines()
    out_at = next(i for i, line in enumerate(lines) if line.strip() == "outputs:")
    out_lines = block(lines, out_at)
    outputs = {key: scalar(out_lines, i) for key, i in mapping(out_lines).items()}
    found = []
    for step in steps(job):
        keys = mapping(step)
        if "uses" not in keys or not scalar(step, keys["uses"]).startswith("dorny/paths-filter"):
            continue
        with_lines = block(step, keys["with"])
        with_keys = mapping(with_lines)
        found.append({
            "id": scalar(step, keys["id"]),
            "if": scalar(step, keys["if"]) if "if" in keys else "true",
            "every": "predicate-quantifier" in with_keys
                     and scalar(with_lines, with_keys["predicate-quantifier"]).strip("'\"") == "every",
            "filters": filters("\n".join(block(with_lines, with_keys["filters"]))),
        })
    assert found, "the changes job has no path filter step"
    return outputs, found


# --- picomatch, as far as the workflow's patterns go: {a,b}, **, *, ?, a leading ! -------------------------

def matcher(pattern):
    negate = pattern.startswith("!")
    pattern = pattern[1:] if negate else pattern
    alternatives = [pattern]
    while any("{" in a for a in alternatives):
        expanded = []
        for a in alternatives:
            m = re.search(r"\{([^{}]*)\}", a)
            expanded += [a[:m.start()] + part + a[m.end():] for part in m[1].split(",")] if m else [a]
        alternatives = expanded
    regexes = []
    for a in alternatives:
        rx, i = "", 0
        while i < len(a):
            if a.startswith("**/", i):
                rx, i = rx + "(?:.*/)?", i + 3
            elif a.startswith("/**", i) and i + 3 == len(a):
                rx, i = rx + "(?:/.*)?", i + 3
            elif a.startswith("**", i):
                rx, i = rx + ".*", i + 2
            elif a[i] == "*":
                rx, i = rx + "[^/]*", i + 1
            elif a[i] == "?":
                rx, i = rx + "[^/]", i + 1
            else:
                rx, i = rx + re.escape(a[i]), i + 1
        regexes.append(re.compile(rx))
    return lambda path: any(r.fullmatch(path) for r in regexes) != negate


# --- GitHub's expressions, as far as the workflow's go ---------------------------------------------------

TOKEN = re.compile(r"\s*(\|\||&&|==|!=|!|\(|\)|'(?:[^']|'')*'|\d+(?:\.\d+)?|,|[A-Za-z_][\w.*-]*)")
# The functions the workflows call: whether the run was cancelled is the context's `cancelled`.
FUNCTIONS = {"cancelled": lambda context: bool(context.get("cancelled")),
             "contains": lambda context, among, item: item in (among or ())}


def evaluate(expr, context):
    tokens, pos = [], 0
    expr = expr.strip()
    while pos < len(expr):
        m = TOKEN.match(expr, pos)
        assert m, f"cannot read the expression at: {expr[pos:]!r}"
        tokens.append(m[1])
        pos = m.end()
    tokens.append(None)
    at = [0]

    def peek():
        return tokens[at[0]]

    def take():
        at[0] += 1
        return tokens[at[0] - 1]

    def truthy(v):
        return v not in (None, False, "", 0)

    def equal(a, b):
        if isinstance(a, str) and isinstance(b, str):
            return a.lower() == b.lower()
        if type(a) is type(b):
            return a == b

        def num(v):
            if v is None:
                return 0
            if isinstance(v, bool):
                return int(v)
            try:
                return float(v or 0)
            except ValueError:
                return float("nan")
        return num(a) == num(b)

    def primary():
        t = take()
        if t == "(":
            v = alternative()
            assert take() == ")"
            return v
        if t == "!":
            return not truthy(primary())
        if t.startswith("'"):
            return t[1:-1].replace("''", "'")
        if t in ("true", "false"):
            return t == "true"
        if t == "null":
            return None
        if t[0].isdigit():
            return float(t)
        if peek() == "(":
            take()
            given = []
            while peek() != ")":
                given.append(alternative())
                assert peek() in (",", ")"), f"unread: {tokens[at[0]:]}"
                if peek() == ",":
                    take()
            take()
            return FUNCTIONS[t](context, *given)
        v = context
        for part in t.split("."):
            if part == "*":  # needs.*.result: what follows, of each
                v = list(v.values())
            elif isinstance(v, list):
                v = [one.get(part) for one in v]
            else:
                v = v.get(part) if isinstance(v, dict) else None
        return v

    def comparison():
        v = primary()
        while peek() in ("==", "!="):
            op, w = take(), primary()
            v = equal(v, w) if op == "==" else not equal(v, w)
        return v

    def conjunction():
        v = comparison()
        while peek() == "&&":
            take()
            w = comparison()
            v = w if truthy(v) else v
        return v

    def alternative():
        v = conjunction()
        while peek() == "||":
            take()
            w = conjunction()
            v = v if truthy(v) else w
        return v

    v = alternative()
    assert peek() is None, f"unread: {tokens[at[0]:]}"
    return v


def text_of(v) -> str:
    return "" if v is None else ("true" if v is True else "false" if v is False else str(v))


def interpolate(value, context) -> str:
    return re.sub(r"\$\{\{(.*?)\}\}", lambda m: text_of(evaluate(m[1], context)), value)


def condition(value, context) -> bool:
    m = re.fullmatch(r"\s*\$\{\{(.*)\}\}\s*", value)
    v = evaluate(m[1] if m else value, context)
    return v not in (None, False, "", 0)


# --- a pull request event ------------------------------------------------------------------------------

def pull_request(files, base, draft=False) -> dict:
    """Which jobs run (their `if:` true) on a pull request into `base` changing these files."""
    github = {"event_name": "pull_request", "base_ref": base, "head_ref": "feature", "ref_name": "1/merge",
              "event": {"repository": {"default_branch": DEFAULT}, "pull_request": {"draft": draft}, "before": None}}
    outputs, filter_steps = changes_job()
    context = {"github": github, "steps": {}, "matrix": {}, "env": {}, "needs": {}}
    for step in filter_steps:
        if not condition(step["if"], context):
            context["steps"][step["id"]] = {"outputs": {}}
            continue
        result = {}
        for name, patterns in step["filters"].items():
            ms = [matcher(p) for p in patterns]
            hit = [f for f in files if (all if step["every"] else any)(m(f) for m in ms)]
            result[name], result[f"{name}_count"] = ("true" if hit else "false"), str(len(hit))
        context["steps"][step["id"]] = {"outputs": result}
    got = {key: interpolate(value, context) for key, value in outputs.items()}
    context = {"github": github, "needs": {"changes": {"outputs": got}}, "matrix": {}, "env": {}, "steps": {}}
    runs = {}
    for key, job in jobs(WORKFLOW.read_text()).items():
        lines = job.splitlines()
        keys = mapping(lines[1:])
        runs[key] = condition(scalar(lines[1:], keys["if"]), context) if "if" in keys else True
    return runs


# --- CI-45: the tests of ci.py and host_image.py ------------------------------------------------------------

@pytest.mark.parametrize("base", [DEFAULT, INTEG], ids=["into the default branch", "into another branch"])
@pytest.mark.parametrize("path", [".github/ci.py", ".github/host_image.py"])
def test_ci_45_a_ready_pr_changing_ci_py_or_host_image_py_alone_runs_the_tests_across_components(path, base):
    """CI-45: into whichever branch, the integration and acceptance tests across components, which hold those of the two files; a draft runs none (CI-11)."""
    assert pull_request([path], base)["cross"], f"CI-45: a pull request into {base} changing {path} runs no tests across components"
    assert not pull_request([path], base, draft=True)["cross"], "CI-11"


# --- CI-20: into another branch than the default one, the image's and the cross tests' narrow dependencies -

@pytest.mark.parametrize("files", [
    ["plugins/github/tests/unit/test_c.py"],
    ["agents/claude/tests/acceptance/test_x.py"],
    ["plugins/github/tests/unit/test_c.py", "agents/claude/tests/unit/test_d.py"],
], ids=["a plugin's tests", "an agent's tests", "both"])
def test_ci_20_a_pr_into_an_integration_branch_changing_plugin_or_agent_tests_runs_no_image_or_cross_tests(files):
    """CI-20: neither the image's tests (.dockerignore keeps plugins/*/tests/, agents/*/tests/ out of the
    image) nor the tests across components depend on a plugin's or an agent's tests; the plugins' and
    agents' own job still runs them (CI-05)."""
    runs = pull_request(files, INTEG)
    assert not runs["image"], f"a pull request into {INTEG} changing {files} runs the image's tests"
    assert not runs["cross"], f"a pull request into {INTEG} changing {files} runs the tests across components"
    assert runs["plugins-agents"], f"a pull request into {INTEG} changing {files} runs no plugin's or agent's tests"


@pytest.mark.parametrize("path", [
    "src/services/credentials/host/store.py",
    "src/services/agent/host/x.py",
    "src/services/interface/wire.py",
    "src/services/agent/service.json",
])
def test_ci_20_a_pr_into_an_integration_branch_changing_services_outside_container_runs_no_image_tests(path):
    """CI-20: the image's tests depend on no file of src/services/ outside its container/ parts."""
    assert not pull_request([path], INTEG)["image"], f"a pull request into {INTEG} changing {path} runs the image's tests"


@pytest.mark.parametrize("path", ["plugins/github/.env.example", "agents/claude/.env", "src/services/agent/container/.env"])
def test_ci_20_a_pr_into_an_integration_branch_changing_files_kept_out_of_the_image_runs_no_image_tests(path):
    """CI-20: nor on any other file .dockerignore keeps out of the image (`**/.env*`)."""
    assert not pull_request([path], INTEG)["image"], f"a pull request into {INTEG} changing {path} runs the image's tests"


@pytest.mark.parametrize("path", [
    "plugins/github/plugin.py", "plugins/github/bin/gh-x", "agents/claude/agent.json",
    "src/services/agent/container/run.py", "src/services/credproxy/container/proxy.py",
    "src/orchestration/container/x.sh", "src/interfaces/plugin/container/y.py", "Dockerfile", ".dockerignore",
    "tests/e2e/test_boot.py",
])
def test_ci_20_a_pr_into_an_integration_branch_changing_what_the_image_is_built_from_runs_the_image_tests(path):
    """CI-20 with CI-05: what goes into the image, and the image's own tests, still run them."""
    assert pull_request([path], INTEG)["image"], f"a pull request into {INTEG} changing {path} runs no image tests"


@pytest.mark.parametrize("path", ["plugins/github/plugin.py", "agents/claude/agent.json", "src/services/agent/host/x.py"])
def test_ci_20_a_pr_into_an_integration_branch_changing_a_plugin_agent_or_service_runs_the_cross_tests(path):
    """CI-20 with CI-05: the tests across components still depend on the plugins', agents' and services'
    code; only a plugin's or an agent's tests are no longer theirs."""
    assert pull_request([path], INTEG)["cross"], f"a pull request into {INTEG} changing {path} runs no tests across components"


# --- CI-05: a layer every component's tests run on -----------------------------------------------------------

@pytest.mark.parametrize("base", [DEFAULT, INTEG], ids=["into the default branch", "into another branch"])
@pytest.mark.parametrize("path", ["src/broker/broker.py", "src/storage/files.py", "src/orchestration/host/storage.py"])
def test_ci_05_a_pr_changing_a_backend_or_a_port_runs_the_tests_of_everything_above_it(path, base):
    """CI-05: every service runs on layers 1 and 2 (ARCHITECTURE.md › Layers), and with them the drivers, the plugins
    and the agents: a backend's or a port's change runs the core's, the plugins' and agents', the web server's
    tests and those across components."""
    runs = pull_request([path], base)
    missing = [job for job in ("core", "plugins-agents", "cross", "web") if not runs[job]]
    assert not missing, f"a pull request into {base} changing {path} does not run {missing}"


# --- CI-21: into the default branch, a plugin's, agent's or service's change runs both ----------------------

@pytest.mark.parametrize("path", [
    "plugins/github/tests/unit/test_c.py", "agents/claude/tests/acceptance/test_x.py", "plugins/github/plugin.py",
    "agents/claude/agent.json", "src/services/credentials/host/store.py", "src/services/interface/wire.py",
    "src/services/agent/container/run.py", "plugins/github/.env.example",
])
def test_ci_21_a_pr_into_the_default_branch_changing_a_plugin_agent_or_service_runs_the_image_and_cross_tests(path):
    """CI-21: their tests included, the image's tests and the integration and acceptance tests across
    components (the image job, the Across job)."""
    runs = pull_request([path], DEFAULT)
    assert runs["image"], f"a pull request into {DEFAULT} changing {path} runs no image tests"
    assert runs["cross"], f"a pull request into {DEFAULT} changing {path} runs no tests across components"


def test_ci_21_a_draft_pr_into_the_default_branch_runs_neither():
    """CI-21 is a ready pull request's; a draft runs no integration stage (CI-11)."""
    runs = pull_request(["plugins/github/tests/unit/test_c.py", "src/services/agent/host/x.py"], DEFAULT, draft=True)
    assert not runs["image"] and not runs["cross"], runs


# --- CI-05: a pull request that is not a draft runs every unit test ------------------------------------------
# The "What changed" job's steps run as GitHub runs them (a `uses:` step's: the path filters' as above, any
# other's none), then the unit job's, in a small repository of components of each kind (CI-01) with unit
# tests pytest's and the page test runner's; `uv run pytest` and `npm test` note the folders they are given.

TREE = [
    "src/broker/x.py", "src/broker/tests/unit/test_a.py", "src/broker/tests/acceptance/test_acc.py",
    "src/common/y.py", "src/common/tests/unit/test_b.py",
    "plugins/github/plugin.py", "plugins/github/tests/unit/test_c.py", "plugins/github/tests/unit/w.test.tsx",
    "agents/claude/agent.py", "agents/claude/tests/unit/test_d.py",
    "drivers/web/server.py", "drivers/web/tests/unit/test_e.py",
    "web/src/App.tsx", "web/tests/unit/app.test.ts",
    "tests/unit/test_architecture.py", "tests/acceptance/test_t.py", "conftest.py",
    "spec/REQUIREMENTS.md", "pyproject.toml",
]
EVERY_PYTEST = {"src/broker/tests/unit", "src/common/tests/unit", "plugins/github/tests/unit",
                "agents/claude/tests/unit", "drivers/web/tests/unit", "tests/unit"}
EVERY_VITEST = {"plugins/github/tests/unit", "web/tests/unit"}


def run_script(step) -> str:
    """A step's `run:` script, dedented ("" where it has none)."""
    keys = mapping(step)
    if "run" not in keys:
        return ""
    value = step[keys["run"]].split(":", 1)[1].strip()
    if value not in ("|", "|-"):
        return value + "\n"
    lines = block(step, keys["run"])
    top = min(indent(line) for line in lines if line.strip())
    return "\n".join(line[top:] for line in lines) + "\n"


def env_of(lines, context) -> dict:
    """An `env:` mapping's values, interpolated; a flow mapping `{ A: "x" }` too."""
    keys = mapping(lines)
    if "env" not in keys:
        return {}
    value = lines[keys["env"]].split(":", 1)[1].strip()
    if value.startswith("{"):
        pairs = [p.split(":", 1) for p in value.strip("{} ").split(",") if ":" in p]
    else:
        pairs = [line.strip().split(":", 1) for line in block(lines, keys["env"])
                 if line.strip() and not line.strip().startswith("#")]
    return {k.strip(): interpolate(re.sub(r"\s+#.*$", "", v).strip().strip("'\""), context) for k, v in pairs}


def stand_ins(tmp_path, fail="") -> tuple[Path, Path]:
    """A bin directory whose uv and npm note each call's arguments in the log, one line a call, and fail
    (exit 1) where the call's arguments hold `fail`."""
    bin_, log = tmp_path / "bin", tmp_path / "calls.log"
    bin_.mkdir()
    log.write_text("")
    for tool in ("uv", "npm"):
        stop = f'case "$*" in *"{fail}"*) exit 1 ;; esac\n' if fail else ""
        (bin_ / tool).write_text(f'#!/bin/sh\necho "{tool} $*" >> \'{log}\'\n{stop}')
        (bin_ / tool).chmod(0o755)
    return bin_, log


def execute(step, context, root, bin_, tmp_path, check=True):
    """Run a step's script as GitHub does (bash -eo pipefail, its `${{ }}` interpolated, its env): its
    GITHUB_OUTPUT read back, or (check False) its exit status."""
    output = tmp_path / "github_output"
    output.write_text("")
    github = context["github"]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env.update(context["env"], **env_of(step, context), GITHUB_OUTPUT=str(output), GITHUB_REPOSITORY="o/r",
               GITHUB_EVENT_NAME=github["event_name"], GITHUB_BASE_REF=github.get("base_ref") or "",
               GITHUB_REF_NAME=github["ref_name"], GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               PATH=f"{bin_}:{os.environ.get('PATH', '/usr/bin:/bin')}")
    done = subprocess.run(["bash", "-eo", "pipefail", "-c", interpolate(run_script(step), context)], cwd=root,
                          capture_output=True, text=True, env=env)
    if not check:
        return done.returncode
    assert done.returncode == 0, done.stdout + done.stderr
    return dict(line.split("=", 1) for line in output.read_text().splitlines() if "=" in line)


def git(root, *args) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args],
                          cwd=root, check=True, capture_output=True, text=True,
                          env={**{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))},
                               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}).stdout.strip()


def touch(root, files):
    for f in files:
        (root / f).parent.mkdir(parents=True, exist_ok=True)
        with open(root / f, "a") as out:
            out.write("# changed\n")


class Event:
    """A push (to `feature`, cut from main: an earlier push changing `earlier`, then this one changing
    `files`) or a pull request (into `base`, changing `files`) in the small repository, as the workflow
    sees it: the "What changed" job's steps run, its outputs; then any job's `if:`, or its steps run."""

    def __init__(self, tmp_path, files, event="pull_request", base=DEFAULT, draft=False, earlier=(), fail=""):
        self.tmp_path, self.root = tmp_path, tmp_path / "repo"
        for f in TREE:
            (self.root / f).parent.mkdir(parents=True, exist_ok=True)
            (self.root / f).write_text("# x\n")
        (self.root / ".github/workflows").mkdir(parents=True)
        shutil.copy(REPO / ".github/ci.py", self.root / ".github/ci.py")
        shutil.copy(WORKFLOW, self.root / ".github/workflows/tests.yml")
        self.bin, self.log = stand_ins(tmp_path, fail)
        if event == "push":
            git(self.root, "init", "-q", "-b", "main")
            git(self.root, "add", "-A")
            git(self.root, "commit", "-q", "-m", "base")
            git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
            git(self.root, "checkout", "-q", "-b", "feature")
            if earlier:
                touch(self.root, earlier)
                git(self.root, "add", "-A")
                git(self.root, "commit", "-q", "-m", "earlier")
            before = git(self.root, "rev-parse", "HEAD")
            touch(self.root, files)
            git(self.root, "add", "-A")
            git(self.root, "commit", "-q", "-m", "the push")
            git(self.root, "update-ref", "refs/remotes/origin/feature", "HEAD")
            self.github = {"event_name": "push", "base_ref": "", "head_ref": "", "ref_name": "feature",
                           "event": {"repository": {"default_branch": DEFAULT}, "before": before}, "token": "t"}
        else:
            self.github = {"event_name": "pull_request", "base_ref": base, "head_ref": "feature", "ref_name": "1/merge",
                           "event": {"repository": {"default_branch": DEFAULT}, "pull_request": {"draft": draft},
                                     "before": None}, "token": "t"}
        self.jobs = jobs(WORKFLOW.read_text())
        _, filter_steps = changes_job()
        filtered = {f["id"]: f for f in filter_steps}
        context = {"github": self.github, "steps": {}, "matrix": {}, "env": {}, "needs": {}}
        changes = self.jobs["changes"]
        for step in steps(changes):
            keys = mapping(step)
            sid = scalar(step, keys["id"]) if "id" in keys else None
            if "if" in keys and not condition(scalar(step, keys["if"]), context):
                if sid:
                    context["steps"][sid] = {"outputs": {}}
                continue
            if sid in filtered:
                result = {}
                for name, patterns in filtered[sid]["filters"].items():
                    ms = [matcher(p) for p in patterns]
                    hit = [f for f in files if (all if filtered[sid]["every"] else any)(m(f) for m in ms)]
                    result[name] = "true" if hit else "false"
                context["steps"][sid] = {"outputs": result}
            elif "run" in keys:
                got = execute(step, context, self.root, self.bin, tmp_path)
                if sid:
                    context["steps"][sid] = {"outputs": got}
        lines = changes.splitlines()
        out_lines = block(lines, next(i for i, line in enumerate(lines) if line.strip() == "outputs:"))
        self.outputs = {key: interpolate(scalar(out_lines, i), context) for key, i in mapping(out_lines).items()}

    def context(self, matrix=None) -> dict:
        return {"github": self.github, "needs": {"changes": {"outputs": self.outputs}}, "matrix": matrix or {},
                "steps": {}, "env": {}}

    def runs(self, name, matrix=None) -> bool:
        """Whether the job's `if:` holds."""
        lines = self.jobs[name].splitlines()[1:]
        keys = mapping(lines)
        return condition(scalar(lines, keys["if"]), self.context(matrix)) if "if" in keys else True

    def run(self, name, matrix=None) -> bool | None:
        """Run the job's steps (a `uses:` step's: none), as GitHub does: None where its `if:` does not hold;
        else whether the job succeeded (each step's exit status, after a failure only `if: always()`-less
        steps skipped, a step's or the job's `continue-on-error: true` keeping it a success)."""
        if not self.runs(name, matrix):
            return None
        lines = self.jobs[name].splitlines()[1:]
        keys = mapping(lines)
        context = self.context(matrix)
        context["env"] = env_of(lines, context)
        job_tolerant = "continue-on-error" in keys and scalar(lines, keys["continue-on-error"]) == "true"
        failed = False
        for step in steps(self.jobs[name]):
            skeys = mapping(step)
            if failed or "run" not in skeys or ("if" in skeys and not condition(scalar(step, skeys["if"]), context)):
                continue
            code = execute(step, context, self.root, self.bin, self.tmp_path, check=False)
            tolerant = "continue-on-error" in skeys and scalar(step, skeys["continue-on-error"]) == "true"
            failed = code != 0 and not tolerant
        return job_tolerant or not failed


def ready_pull_request_units(tmp_path, files, base, draft=False) -> tuple[set, set]:
    """The folders the unit job's pytest and the page's test runner run on a pull request into `base`
    changing these files: (pytest's, vitest's), both empty where the unit job does not run."""
    event = Event(tmp_path, files, base=base, draft=draft)
    if not event.run("unit"):
        return set(), set()
    pytest, vitest = set(), set()
    for call in event.log.read_text().splitlines():
        words = call.split()
        if words[:3] == ["uv", "run", "pytest"]:
            pytest |= {w for w in words[3:] if not w.startswith("-") and (event.root / w).is_dir()}
        if words[:2] == ["npm", "test"] and "--" in words:
            vitest |= {w for w in words[words.index("--") + 1:] if not w.startswith("-") and (event.root / w).is_dir()}
    return pytest, vitest


@pytest.mark.parametrize("base", [DEFAULT, INTEG], ids=["into the default branch", "into another branch"])
@pytest.mark.parametrize("files", [
    ["src/broker/x.py"], ["plugins/github/tests/acceptance/test_p.py"], ["spec/REQUIREMENTS.md"],
    ["web/src/App.tsx", "agents/claude/agent.py"],
], ids=["one component", "an acceptance folder alone", "no component", "two components"])
def test_ci_05_a_ready_pr_runs_the_unit_tests_of_every_component_and_across_components(tmp_path, files, base):
    """CI-05: a pull request that is not a draft runs the unit tests of every component and tests/unit,
    pytest's and the page's test runner's, whatever it changes."""
    pytest_, vitest = ready_pull_request_units(tmp_path, files, base)
    assert pytest_ == EVERY_PYTEST, f"a ready pull request into {base} changing {files} runs the unit tests of {sorted(pytest_)}"
    assert vitest == EVERY_VITEST, f"a ready pull request into {base} changing {files} runs the page's unit tests of {sorted(vitest)}"


def test_ci_11_a_draft_pr_runs_no_unit_tests(tmp_path):
    """CI-11 (with CI-05): a draft pull request runs no unit tests of its own (its pushes' aside)."""
    pytest_, vitest = ready_pull_request_units(tmp_path, ["src/broker/x.py", "web/src/App.tsx"], DEFAULT, draft=True)
    assert not pytest_ and not vitest, f"a draft pull request runs the unit tests of {sorted(pytest_ | vitest)}"


# --- SPEC-10, SPEC-11: the model check, on a push and on a pull request that is not a draft ----------------

SPEC_FILES = ["spec/REQUIREMENTS.md", "spec/SECURITY.md", "spec/ARCHITECTURE.md", "spec/FORMAL_MODEL.md",
              "spec/models/ci/ci.smt2", "spec/check.py", "spec/tests/test_check.py",
              "spec/tests/acceptance/test_coverage.py", "pyproject.toml", "uv.lock", ".github/workflows/tests.yml"]
OTHER_FILES = [["src/broker/x.py"], ["plugins/github/tests/acceptance/test_p.py"], ["examples/roles/r.json"],
               ["web/src/App.tsx", "tests/unit/test_architecture.py"]]


@pytest.mark.parametrize("path", SPEC_FILES)
def test_spec_10_a_push_changing_the_model_checks_files_runs_the_model_check(tmp_path, path):
    """SPEC-10: a push (to a branch with no pull request) changing a file under spec/, a solver pin or the
    model check's workflow runs the model check's job."""
    assert Event(tmp_path, [path], "push").runs("spec"), f"a push changing {path} runs no model check"


@pytest.mark.parametrize("files", OTHER_FILES, ids=["a component", "an acceptance folder", "no component", "two"])
def test_spec_10_a_push_changing_none_of_them_runs_no_model_check(tmp_path, files):
    """SPEC-10: no other push."""
    assert not Event(tmp_path, files, "push").runs("spec"), f"a push changing {files} runs the model check"


def test_spec_10_a_later_push_not_changing_them_runs_no_model_check(tmp_path):
    """SPEC-10 with CI-06: the branch's earlier push changed spec/REQUIREMENTS.md; this one, against the
    branch's head before it, src/broker alone."""
    event = Event(tmp_path, ["src/broker/x.py"], "push", earlier=["spec/REQUIREMENTS.md"])
    assert not event.runs("spec"), "a later push leaving spec/ alone runs the model check again"


@pytest.mark.parametrize("base", [DEFAULT, INTEG], ids=["into the default branch", "into another branch"])
@pytest.mark.parametrize("path", SPEC_FILES)
def test_spec_10_a_ready_pr_changing_the_model_checks_files_runs_the_model_check(tmp_path, path, base):
    """SPEC-10: a pull request that is not a draft, changing one of them."""
    assert Event(tmp_path, [path], base=base).runs("spec"), f"a ready pull request into {base} changing {path} runs no model check"


@pytest.mark.parametrize("path", ["spec/REQUIREMENTS.md", "spec/check.py", "uv.lock", ".github/workflows/tests.yml"])
def test_spec_10_a_draft_pr_runs_no_model_check(tmp_path, path):
    """SPEC-10: no draft pull request, whatever it changes."""
    assert not Event(tmp_path, [path], draft=True).runs("spec"), f"a draft pull request changing {path} runs the model check"


@pytest.mark.parametrize("files", OTHER_FILES, ids=["a component", "an acceptance folder", "no component", "two"])
def test_spec_10_a_ready_pr_changing_none_of_them_runs_no_model_check(tmp_path, files):
    """SPEC-10: no other pull request."""
    assert not Event(tmp_path, files).runs("spec"), f"a ready pull request changing {files} runs the model check"


@pytest.mark.parametrize("fail", ["-rs spec", "spec/check.py"], ids=["its tests fail", "the model check fails"])
@pytest.mark.parametrize("event", ["push", "pull_request"], ids=["a push", "a ready pull request"])
def test_spec_11_a_failing_model_check_or_its_tests_fail_the_events_check(tmp_path, event, fail):
    """SPEC-11: on the push or the pull request event that ran them (changing spec/REQUIREMENTS.md), the
    model check's tests (pytest over spec/) or the model check (spec/check.py) failing fails its job (the
    shard that runs the check), and with it the event's check; nothing lets the failure through."""
    run = Event(tmp_path, ["spec/REQUIREMENTS.md"], event, fail=fail)
    got = run.run("spec", {"shard": 0})
    assert got is not None, f"a {event} changing spec/REQUIREMENTS.md runs no model check"
    assert got is False, f"on a {event}, the model check's job succeeds where `{fail}` fails"
