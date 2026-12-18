"""Acceptance tests of what CI runs on a pull request into the default branch and into another branch
(REQUIREMENTS.md, "Tests in CI": CI-20, CI-21), through .github/workflows/tests.yml as GitHub runs it:
the "What changed" job's path filter steps (dorny/paths-filter: each filter's patterns matched with
picomatch, `dot` on, a file matching a filter where it matches some of its patterns, or every one of them
under `predicate-quantifier: every`), the job's outputs from them, and each job's `if:` over those outputs,
for a pull request event that changes these files. The workflow is read as text: the standard library
has no YAML parser."""
import re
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

TOKEN = re.compile(r"\s*(\|\||&&|==|!=|!|\(|\)|'(?:[^']|'')*'|[A-Za-z_][\w.-]*)")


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
        v = context
        for part in t.split("."):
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
