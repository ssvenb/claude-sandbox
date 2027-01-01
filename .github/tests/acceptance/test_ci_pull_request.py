"""Acceptance tests of what CI runs on a pull request (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-05, CI-07, CI-11, CI-12, CI-52 to CI-55, CI-60; CI-13 and CI-23: when the lint
and the trace check run, on a push too; SPEC-10, SPEC-11 for the model check), through .github/workflows/tests.yml as GitHub runs it: the "What changed" job's steps, run in a small
repository of stand-in components (ci_tree.py), checked out as actions/checkout has it: at the merge GitHub made of the pull request into
its base; the job's outputs from them; each job's `if:` over those outputs; and the jobs' steps, with stand-ins for uv and npm that
note what they run. The workflow is read as text: the standard library has no YAML parser."""
import json
import os
import re
import subprocess
from pathlib import Path

import pytest

import ci_tree as tree
from ci_tree import AGENT, BROKER, BUILT_ON, CI, CODE, EVERY, EXAMPLES, PAGES, PLUGIN, SERVICE, gh_of_runs, whose

REPO = Path(__file__).resolve().parents[3]
WORKFLOW = REPO / ".github/workflows/tests.yml"
DEFAULT = "main"
INTEG = "an-agent/20261218-integ"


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


# --- GitHub's expressions, as far as the workflow's go ---------------------------------------------------

TOKEN = re.compile(r"\s*(\|\||&&|==|!=|!|\(|\)|'(?:[^']|'')*'|\d+(?:\.\d+)?|,|[A-Za-z_][\w.*-]*)")
# The functions the workflows call: whether the run was cancelled is the context's `cancelled`.
FUNCTIONS = {"cancelled": lambda context: bool(context.get("cancelled")),
             "contains": lambda context, among, item: item in (among or ()),
             "join": lambda context, among, by: by.join(among),
             "fromJSON": lambda context, text: json.loads(text)}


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


# --- an event ---------------------------------------------------------------------------------------------------

def its_event(*, github, **_) -> dict:
    """GitHub's own context of a context: the event and what it is of."""
    return github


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
    github = its_event(**context)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "GITHUB_"))}
    env.update(context["env"], **env_of(step, context), GITHUB_OUTPUT=str(output), GITHUB_REPOSITORY="o/r", GITHUB_WORKFLOW_REF="o/r/.github/workflows/tests.yml@refs/heads/feature",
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
    `files`) or a pull request (into `base`, changing `files`, while the base has moved on by `meanwhile`) in the small repository, as the
    workflow sees it: the "What changed" job's steps run, its outputs; then any job's `if:`, or its steps run. `without`: files the
    repository does not have; `texts`: what others hold in it."""

    def __init__(self, tmp_path, files, event="pull_request", base=DEFAULT, draft=False, earlier=(), fail="", meanwhile=("README.md",), without=(), texts=None):
        self.tmp_path, self.root = tmp_path, tmp_path / "repo"
        tree.write(self.root)
        for f in without:
            (self.root / f).unlink()
        for f, text in (texts or {}).items():
            (self.root / f).write_text(text)
        self.bin, self.log = stand_ins(tmp_path, fail)
        git(self.root, "init", "-q", "-b", base if event != "push" else DEFAULT)
        self.commit("base")
        git(self.root, "checkout", "-q", "-b", "feature")
        if event == "push":
            git(self.root, "update-ref", "refs/remotes/origin/main", "HEAD")
            if earlier:
                touch(self.root, earlier)
                self.commit("earlier")
            before = git(self.root, "rev-parse", "HEAD")
            touch(self.root, files)
            self.commit("the push")
            git(self.root, "update-ref", "refs/remotes/origin/feature", "HEAD")
            self.github = {"event_name": "push", "base_ref": "", "head_ref": "", "ref_name": "feature",
                           "event": {"repository": {"default_branch": DEFAULT}}, "token": "t"}
            gh_of_runs(self.bin, [(before, "success")], "tests.yml", "feature")
        else:
            touch(self.root, files)
            self.commit("the change")
            git(self.root, "checkout", "-q", "--detach", base)
            touch(self.root, set(meanwhile) - set(files))
            self.commit("the base moves on")
            git(self.root, "merge", "-q", "--no-ff", "-m", "the merge", "feature")
            self.github = {"event_name": "pull_request", "base_ref": base, "head_ref": "feature", "ref_name": "1/merge",
                           "event": {"repository": {"default_branch": DEFAULT}, "pull_request": {"draft": draft},
                                     "before": None}, "token": "t"}
        self.jobs = jobs(WORKFLOW.read_text())
        context = {**dict(github=self.github), "steps": {}, "matrix": {}, "env": {}, "needs": {}}
        changes = self.jobs["changes"]
        for step in steps(changes):
            keys = mapping(step)
            sid = scalar(step, keys["id"]) if "id" in keys else None
            runs = "run" in keys and ("if" not in keys or condition(scalar(step, keys["if"]), context))
            got = execute(step, context, self.root, self.bin, tmp_path) if runs else {}
            if sid:
                context["steps"][sid] = {"outputs": got}
        lines = changes.splitlines()
        out_lines = block(lines, next(i for i, line in enumerate(lines) if line.strip() == "outputs:"))
        self.outputs = {key: interpolate(re.sub(r"\s+#.*$", "", scalar(out_lines, i)), context) for key, i in mapping(out_lines).items()}

    def commit(self, message):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "--allow-empty", "-m", message)

    def context(self, matrix=None) -> dict:
        return {**dict(github=self.github), "needs": {"changes": {"outputs": self.outputs, "result": "success"}}, "matrix": matrix or {},
                "steps": {}, "env": {}}

    def runs(self, name, matrix=None) -> bool:
        """Whether the job's `if:` holds."""
        lines = self.jobs[name].splitlines()[1:]
        keys = mapping(lines)
        return condition(scalar(lines, keys["if"]).strip('"'), self.context(matrix)) if "if" in keys else True

    def parts(self, name) -> list:
        """The job's matrix, each part a dict: those its `include:`, or its one key, lists; [{}] where it has none, [] where the job does not run."""
        if not self.runs(name):
            return []
        found = re.search(r"\n      matrix:\n        (\w+): (\$\{\{.*\}\}|\[.*\])", self.jobs[name])
        if not found:
            return [{}]
        listed = evaluate(found[2][3:-2], self.context()) if found[2].startswith("$") else [w.strip() for w in found[2].strip("[]").split(",")]
        return listed if found[1] == "include" else [{found[1]: one} for one in listed]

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

    def tested(self) -> dict:
        """What the jobs' pytest and the page's test runner are given: {component, or "the root": the kinds of its tests}, the
        image's tests the root's kind `image`."""
        given = []
        for name in "unit tests web image".split():
            for part in self.parts(name):
                self.log.write_text("")
                self.run_tests(name, part)
                given += [(call[:3], w) for call in self.log.read_text().splitlines() if call.startswith(("uv run pytest", "npm test"))
                          for w in call.split() if "=" not in w and "/" in w and (self.root / w).exists()]
        assert len(given) == len(set(given)), f"twice: {[g for g in set(given) if given.count(g) > 1]}"
        found = {}
        for _, path in given:
            c, kind = whose(path.removeprefix("./") + "/")
            found.setdefault(c, set()).add(kind)
        return found

    def run_tests(self, name, matrix) -> None:
        """The job's steps that hand tests to a test runner."""
        context = self.context(matrix)
        context["env"] = env_of(self.jobs[name].splitlines()[1:], context)
        for step in steps(self.jobs[name]):
            keys = mapping(step)
            if re.search(r"uv run pytest|npm test", run_script(step)) and ("if" not in keys or condition(scalar(step, keys["if"]), context)):
                execute(step, context, self.root, self.bin, self.tmp_path)


ALL = {"unit", "integration", "acceptance"}
ACROSS = {"the root": ALL | {"real", "image"}}


def of(*components) -> dict:
    return {c: ALL for c in components}


def ready(tmp_path, *files, **more) -> dict:
    return Event(tmp_path, files, **more).tested()


# --- CI-05, CI-53, CI-54: a pull request that is not a draft --------------------------------------------------------

@pytest.mark.parametrize("c", sorted(EVERY))
def test_ci_05_ci_53_ci_54_a_ready_pr_runs_the_tests_of_what_it_changes_and_of_what_is_built_on_it(tmp_path, c):
    """CI-05: a change of one component runs its unit, integration and acceptance tests, and those of each component built on it (CI-53: ci_tree.py's
    BUILT_ON is its list), and no other component's. CI-54: the tests across components, tests/real/ and the image's with them where the
    component is one of src/ that another is built on, and else none."""
    wanted = of(c, *BUILT_ON[c]) | (ACROSS if c.startswith("src/") and BUILT_ON[c] else {})
    assert ready(tmp_path, CODE[c]) == wanted, f"a ready pull request changing {CODE[c]}"


def test_ci_05_two_components_changed_run_both_and_none_twice(tmp_path):
    assert ready(tmp_path, CODE[AGENT], CODE[PLUGIN]) == of(AGENT, PLUGIN)


@pytest.mark.parametrize("path", [f"{PLUGIN}/tests/unit/test_unit.py", f"{PLUGIN}/tests/acceptance/test_acceptance.py", f"{PLUGIN}/README.md"])
def test_ci_05_a_component_s_tests_and_readme_are_files_of_it(tmp_path, path):
    """CI-05: every file outside its spec/ counts."""
    assert ready(tmp_path, path) == of(PLUGIN)


@pytest.mark.parametrize("path", [f"{PLUGIN}/spec/REQUIREMENTS.md", f"{PAGES}/spec/SECURITY.md", f"{BROKER}/spec/models/its/its.smt2"])
def test_ci_05_a_change_of_a_component_s_spec_alone_runs_none_of_its_tests(tmp_path, path):
    assert ready(tmp_path, path) == {}


def test_ci_07_what_the_base_has_got_meanwhile_is_no_change_of_the_pull_request(tmp_path):
    """CI-07: against its base branch as it is now, not as it was when the branch was cut."""
    assert ready(tmp_path, CODE[AGENT], meanwhile=[CODE[BROKER], "Dockerfile"]) == of(AGENT)


def test_ci_05_into_another_branch_than_the_default_the_same_runs(tmp_path):
    """CI-05: whatever the base (CI-20 and CI-21, which told them apart, are gone)."""
    assert ready(tmp_path, CODE[PLUGIN], base=INTEG) == of(PLUGIN)


def test_ci_05_the_job_hands_pytest_each_part_with_what_the_part_leaves_out(tmp_path):
    """CI-05, none left out and none twice where a component's ci.json shares its tests out: a part by itself, and the rest without it."""
    event = Event(tmp_path, [CODE[PLUGIN]], texts={f"{PLUGIN}/tests/acceptance/ci.json": json.dumps(
        {"apt": "a-package", "parts": [{"part": "slow", "take": ["acceptance/test_acceptance.py"], "dist": "load"}]})})
    given = {part["part"]: (part["tests"].split(), part["dist"], part["apt"]) for part in event.parts("tests")}
    assert given == {f"{PLUGIN}: slow": ([f"{PLUGIN}/tests/acceptance/test_acceptance.py"], "load", "a-package"),
                     "plugins: the rest": ([f"{PLUGIN}/tests/integration"], "loadfile", "a-package")}
    assert event.tested() == of(PLUGIN)


@pytest.mark.parametrize("path", ["conftest.py", "tests/support/harness.py", "tests/stubs/fake.py", "pyproject.toml", "uv.lock"])
def test_ci_12_a_ready_pr_changing_what_every_test_rests_on_runs_the_tests_of_every_component(tmp_path, path):
    """CI-12, and CI-54, since each is a file of no component."""
    assert ready(tmp_path, path) == of(*EVERY) | ACROSS


@pytest.mark.parametrize("path", ["install.sh", "Dockerfile", "tests/unit/test_links.py", "tests/real/acceptance/test_r.py"])
def test_ci_54_a_ready_pr_changing_a_file_of_the_root_s_runs_the_tests_across_components_alone(tmp_path, path):
    """CI-54, and CI-05: no component's."""
    assert ready(tmp_path, path) == ACROSS


# --- CI-05, CI-54, CI-60: a pull request of CI/CD's or of the examples' alone ------------------------------------------------

ON_EVERY_EVENT = {"architecture"}  # CI-52
OF_THEIR_OWN = {"lint", "trace"}  # they run by what they read, whatever tests run (CI-13, CI-23: below)
OF_ITSELF = [(CI, ".github/workflows/tests.yml"), (CI, ".github/workflows/new.yml"), (CI, ".github/ci.py"), (CI, ".github/CODEOWNERS"), (CI, ".github/tests/acceptance/test_acceptance.py"), (CI, ".github/tests/unit/test_unit.py"),
             (EXAMPLES, "examples/roles/r.json"), (EXAMPLES, "examples/README.md"), (EXAMPLES, "examples/tests/acceptance/test_acceptance.py")]


@pytest.mark.parametrize("c, path", OF_ITSELF)
def test_ci_05_ci_54_ci_60_a_ready_pr_of_ci_s_files_or_of_the_examples_alone_runs_the_tests_of_that_one_and_no_others(tmp_path, c, path):
    """CI-05, CI-54, CI-60: its unit, integration and acceptance tests, beside them the checks that every event runs, and no other job that tests something: no test across components, no image's, no installer, no check of
    SVC-52, no model check; also where the workflow that runs the tests is what changes."""
    event = Event(tmp_path, [path])
    assert event.tested() == of(c)
    assert {j for j in event.jobs if event.runs(j)} - OF_THEIR_OWN == {"changes", "ready", "unit", "tests"} | ON_EVERY_EVENT


@pytest.mark.parametrize("c", [CI, EXAMPLES])
@pytest.mark.parametrize("file", ["spec/REQUIREMENTS.md", "spec/models/its/its.smt2"])
def test_ci_05_spec_10_a_change_of_their_spec_alone_runs_the_model_check_for_it_and_no_test(tmp_path, c, file):
    event = Event(tmp_path, [f"{c}/{file}"])
    assert event.tested() == {} and checks(event) == ([asked(c)], False)
    assert {j for j in event.jobs if event.runs(j)} - OF_THEIR_OWN == {"changes", "ready", "spec"} | ON_EVERY_EVENT


def test_ci_05_spec_10_a_change_of_ci_and_of_its_spec_runs_both(tmp_path):
    event = Event(tmp_path, [".github/workflows/tests.yml", ".github/spec/REQUIREMENTS.md"])
    assert event.tested() == of(CI) and checks(event) == ([asked(CI)], False)


def test_ci_05_a_change_of_both_runs_both_and_with_another_component_s_that_one_too(tmp_path):
    assert ready(tmp_path, CODE[CI], CODE[EXAMPLES], CODE[PLUGIN]) == of(CI, EXAMPLES, PLUGIN)


@pytest.mark.parametrize("c", [PLUGIN, BROKER, EXAMPLES])
def test_ci_05_no_other_s_change_runs_their_tests_though_they_are_built_on_it(tmp_path, c):
    """CI-05: also where the rules of the architecture's check say what CMP-22 has of the two: `.github` is built on every other component, `examples` on every one but `.github`, and what is under src/ with nothing else on it has none of the tests across components (CI-54)."""
    text = (REPO / tree.RULES).read_text()
    assert text.count("\ndef allowed(") == 1 and text.count("\ndef services_side") == 1
    rules = text.replace("\ndef allowed(", "\ndef _allowed(").replace("\ndef services_side", """
def allowed(user, used):
    return user != used and used != ".github" and (user == ".github" or user == "examples" or used != "examples" and _allowed(user, used))


def services_side""")
    assert ready(tmp_path, CODE[c], texts={tree.RULES: rules}) == of(c, *BUILT_ON[c]) | (ACROSS if BUILT_ON[c] else {})


@pytest.mark.parametrize("path", ["README.md", "spec/REQUIREMENTS.md", "spec/check.py", "spec/models/root/root.smt2",
                                  "research/page.md", "research/measured.py", "lab/001-x/run.sh"])
def test_ci_54_a_document_of_the_root_s_runs_no_tests(tmp_path, path):
    """CI-54: a Markdown file of no component, and what lies in the root's spec/, in lab/ or in research/."""
    assert ready(tmp_path, path, meanwhile=()) == {}


def test_ci_53_the_rules_are_read_where_the_architecture_s_check_has_them(tmp_path):
    """CI-53: another rule in tests/unit/test_architecture.py is another in CI, with no second list: once an agent may use a
    plugin, a plugin's change runs the agent's tests."""
    more = "\n\n_allowed = allowed\n\n\ndef allowed(user, used):\n    return _allowed(user, used) or user.startswith('agents/') and used.startswith('plugins/')\n"
    text = (REPO / tree.RULES).read_text()
    at = text.index("def services_side")
    assert ready(tmp_path, CODE[PLUGIN], texts={tree.RULES: text[:at].rstrip().replace("def allowed(", "def _allowed(") + more.replace("_allowed = allowed\n\n\n", "") + "\n\n" + text[at:]}) == of(PLUGIN, AGENT)


# --- CI-55: what of a service counts for those built on it ------------------------------------------------------------

@pytest.mark.parametrize("file", ["host/daemon.py", "host/apart.py", "tests/unit/test_unit.py"])
def test_ci_55_a_change_behind_a_service_s_shared_part_runs_that_service_s_tests_alone(tmp_path, file):
    assert ready(tmp_path, f"{SERVICE}/{file}") == of(SERVICE)


@pytest.mark.parametrize("file", ["host/contract.py", "host/client_uses.py", "host/beneath.py"])
def test_ci_55_a_change_of_a_service_s_shared_part_runs_the_tests_of_what_is_built_on_it(tmp_path, file):
    """CI-55: its contract (host/contract.py: its ops' names, arguments and limits), and the modules of it that the service client imports,
    also through one another."""
    assert ready(tmp_path, f"{SERVICE}/{file}") == of(SERVICE, *BUILT_ON[SERVICE]) | ACROSS


def test_ci_55_of_a_service_that_says_nowhere_what_its_ops_are_every_change_counts(tmp_path):
    """CI-55: where there is no contract, nobody can say that a change left the ops as they were."""
    assert ready(tmp_path, f"{SERVICE}/host/daemon.py", without=[f"{SERVICE}/host/contract.py"]) == of(SERVICE, *BUILT_ON[SERVICE]) | ACROSS


# --- CI-11: a draft -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path", [CODE[BROKER], CODE[PLUGIN], "pyproject.toml", "install.sh"])
def test_ci_11_a_draft_pr_runs_no_tests(tmp_path, path):
    """CI-11: no unit, integration or acceptance tests, and none of the image's or of the installers'."""
    event = Event(tmp_path, [path], draft=True)
    assert event.tested() == {}
    assert {j for j in event.jobs if event.runs(j)} - OF_THEIR_OWN == {"changes"} | ON_EVERY_EVENT, "beside the tests, these alone run"


# --- CI-10, CI-60: which jobs a push starts, and a ready pull request --------------------------------------------------------

@pytest.mark.parametrize("path", [CODE[BROKER], "tests/acceptance/test_t.py", "tests/e2e/acceptance/test_e.py", "pyproject.toml"])
def test_ci_10_a_push_starts_no_job_that_runs_an_acceptance_test(tmp_path, path):
    """CI-10: of the workflow's jobs the checks that every event has, the unit tests and the model check, where it changes something of theirs, and no other."""
    event = Event(tmp_path, [path], "push")
    started = [j for j in event.jobs if event.runs(j)]
    assert ON_EVERY_EVENT <= set(started) <= {"changes", "unit", "spec"} | ON_EVERY_EVENT | OF_THEIR_OWN, started
    assert not [j for j in started if re.search(r"tests/\S*acceptance", re.sub(r"(?m)#.*$|--ignore=\S+", "", event.jobs[j]))], "CI-10: a job that every push starts names an acceptance test"
    assert not {"integration", "acceptance", "real", "image"} & {kind for kinds in event.tested().values() for kind in kinds}


def commands(event) -> list | None:
    """What the job of SVC-52's check has pytest run; None where the job does not run."""
    event.log.write_text("")
    return event.run("unit-commands") and [w for c in event.log.read_text().splitlines() if c.startswith("uv run pytest") for w in c.split() if "/" in w]


CHECK_OF_SVC_52 = ["tests/acceptance/test_unit_commands.py"]


@pytest.mark.parametrize("paths", [[f"{PLUGIN}/spec/models/its/its.smt2"], ["install.sh"], [CODE[BROKER]], ["lab/001-x/run.sh"], [CODE[CI], CODE[EXAMPLES], "README.md", "install.sh"]], ids=["a spec's model", "a file of the root's", "a component", "an experiment", "CI, an example, a document and another"])
def test_ci_60_a_ready_pr_that_changes_a_file_of_another_s_runs_the_check_of_the_commands(tmp_path, paths):
    """CI-60: whatever else it changes."""
    assert commands(Event(tmp_path, paths, meanwhile=())) == CHECK_OF_SVC_52


@pytest.mark.parametrize("paths", [[CODE[CI]], [".github/spec/REQUIREMENTS.md"], [CODE[EXAMPLES]], [CODE[EXAMPLES], ".github/workflows/tests.yml"], ["CLAUDE.md"], [f"{PLUGIN}/spec/REQUIREMENTS.md", f"{BROKER}/README.md"], [CODE[CI], CODE[EXAMPLES], "README.md"]],
                         ids=["CI", "CI's spec", "an example", "both", "a document of the root's", "documents of components", "both and a document"])
def test_ci_60_no_ready_pr_of_ci_s_the_examples_and_markdown_files_alone_runs_it(tmp_path, paths):
    assert commands(Event(tmp_path, paths)) is None


@pytest.mark.parametrize("event, draft", [("push", False), ("pull_request", True)], ids=["a push", "a draft"])
def test_ci_60_no_push_and_no_draft_runs_it(tmp_path, event, draft):
    assert commands(Event(tmp_path, [CODE[BROKER], "install.sh"], event, draft=draft)) is None


# --- CI-52: the checks of the architecture --------------------------------------------------------------------------------

CHECKS = ["tests/unit/test_architecture.py", "tests/unit/test_mentions.py", "tests/unit/test_links.py"]
EVENTS = [("push", False), ("pull_request", False), ("pull_request", True)]


@pytest.mark.parametrize("event, draft", EVENTS, ids=["a push", "a ready pull request", "a draft"])
@pytest.mark.parametrize("path", [CODE[PLUGIN], f"{PAGES}/spec/REQUIREMENTS.md", "README.md"])
def test_ci_52_every_event_runs_the_checks_of_the_architecture_whatever_it_changes(tmp_path, path, event, draft):
    run = Event(tmp_path, [path], event, draft=draft)
    assert run.run("architecture") is True
    [call] = [c.split() for c in run.log.read_text().splitlines() if c.startswith("uv run pytest")]
    assert [w for w in call if w.startswith("tests/")] == sorted(CHECKS)


@pytest.mark.parametrize("event, draft", EVENTS, ids=["a push", "a ready pull request", "a draft"])
def test_ci_52_a_check_that_finds_something_or_is_not_there_fails_the_event_s_check(tmp_path, event, draft):
    assert Event(tmp_path, [CODE[PLUGIN]], event, draft=draft, fail="test_mentions.py").run("architecture") is False
    other = tmp_path / "other"
    other.mkdir()
    assert Event(other, [CODE[PLUGIN]], event, draft=draft, without=["tests/unit/test_links.py"]).run("architecture") is False


# --- CI-13, CI-23: the lint and the trace check, where what they read has changed ---------------------------------------------

EACH_EVENT = pytest.mark.parametrize("event, draft", EVENTS, ids=["a push", "a ready pull request", "a draft"])


@EACH_EVENT
@pytest.mark.parametrize("path, runs", [
    *((path, True) for path in (CODE[BROKER], f"{PLUGIN}/tests/acceptance/test_acceptance.py", "tests/unit/test_links.py", CODE[CI], "src/lab/x.py", "pyproject.toml", "uv.lock")),
    *((path, False) for path in ("CLAUDE.md", "install.sh", CODE[PAGES], CODE[EXAMPLES], ".github/workflows/tests.yml", "spec/REQUIREMENTS.md", "lab/001-x/x.py", "lab/001-x/pyproject.toml"))])
def test_ci_13_the_lint_runs_where_python_code_outside_lab_or_its_pins_change_and_else_not(tmp_path, path, runs, event, draft):
    assert Event(tmp_path, [path, "README.md"], event, draft=draft).runs("lint") is runs


@EACH_EVENT
@pytest.mark.parametrize("path, runs", [
    *((path, True) for path in ("lab/001-x/README.md", "lab/001-x/run.sh", "research/assumptions.md", "spec/REQUIREMENTS.md", "spec/SECURITY.md", f"{PLUGIN}/spec/REQUIREMENTS.md",
                                f"{SERVICE}/spec/SECURITY.md", ".github/spec/REQUIREMENTS.md", ".github/trace.py")),
    *((path, False) for path in ("CLAUDE.md", CODE[BROKER], "research/page.md", "spec/ARCHITECTURE.md", "spec/models/root/root.smt2", f"{PLUGIN}/REQUIREMENTS.md", "src/lab/x.py", ".github/workflows/tests.yml"))])
def test_ci_23_the_trace_check_runs_where_what_it_reads_or_its_program_changes_and_else_not(tmp_path, path, runs, event, draft):
    assert Event(tmp_path, [path, "README.md"], event, draft=draft).runs("trace") is runs


@pytest.mark.parametrize("job, path", [("lint", CODE[BROKER]), ("trace", "spec/REQUIREMENTS.md")])
def test_ci_13_ci_23_ci_06_a_later_push_that_leaves_what_a_check_reads_alone_does_not_run_it(tmp_path, job, path):
    assert not Event(tmp_path, ["install.sh"], "push", earlier=[path]).runs(job)


@EACH_EVENT
def test_ci_09_ci_13_ci_18_ci_23_ci_60_a_change_of_claude_md_alone_runs_the_architecture_s_checks_alone(tmp_path, event, draft):
    its = Event(tmp_path, ["CLAUDE.md"], event, draft=draft)
    assert {j for j in its.jobs if its.runs(j)} == {"changes"} | ON_EVERY_EVENT | ({"ready"} if (event, draft) == ("pull_request", False) else set())


# --- CI-26: what the auto-merge takes for "every test has run" --------------------------------------------------------------

def test_ci_26_a_ready_pr_has_a_job_that_says_every_test_has_run_whatever_it_changes(tmp_path):
    """CI-26: a job that a draft's run skips, and that ends in failure where one of the others did not succeed; also where the pull request
    changes a plugin's spec/ alone, which leaves each job of the tests nothing to do."""
    event = Event(tmp_path, [f"{PLUGIN}/spec/REQUIREMENTS.md"])
    needs = re.findall(r"[\w-]+", scalar(*needs_line(event.jobs["ready"])))
    assert set(needs) == set(event.jobs) - {"ready", "images", "release"}, "a job it does not wait for"
    for job, one, wanted in ((job, *how) for job in ("tests", "lint", "trace") for how in (("skipped", True), ("success", True), ("failure", False))):
        context = event.context()
        context["needs"] |= {n: {"result": "success", "outputs": {}} for n in needs} | {job: {"result": one, "outputs": {}}}
        assert condition(scalar(*if_line(event.jobs["ready"])).strip('"'), context)
        [step] = [s for s in steps(event.jobs["ready"]) if run_script(s)]
        assert (execute(step, context, event.root, event.bin, tmp_path, check=False) == 0) is wanted, f"{job}: {one}"


def needs_line(job):
    lines = job.splitlines()[1:]
    return lines, mapping(lines)["needs"]


def if_line(job):
    lines = job.splitlines()[1:]
    return lines, mapping(lines)["if"]


# --- SPEC-10, SPEC-11: the model check, on a push and on a pull request that is not a draft ----------------

WHOLE = [["run", "--frozen", "--only-group", "spec", "python", "-I", "spec/check.py"]]  # the root's and every component's (SPEC-50)
ITSELF = ["spec/check.py", "spec/tests/test_check.py", "spec/tests/acceptance/test_coverage.py", "pyproject.toml", "uv.lock"]
OTHER_FILES = [[CODE[BROKER]], [f"{PLUGIN}/tests/acceptance/test_acceptance.py"], ["install.sh"], [CODE[PAGES], "tests/unit/test_links.py"], [".github/workflows/tests.yml"], [CODE[EXAMPLES]]]


def checks(event) -> tuple[list, bool]:
    """What the model check's job asks of spec/check.py, each call its arguments, and whether it runs the check's own tests."""
    event.log.write_text("")
    for part in event.parts("spec"):
        event.run("spec", part)
    calls = [c.split()[1:] for c in event.log.read_text().splitlines() if c.startswith("uv run")]
    return [c for c in calls if "spec/check.py" in c], any("pytest" in c for c in calls)


def asked(*args) -> list:
    return WHOLE[0] + list(args)


@pytest.mark.parametrize("event", ["push", "pull_request"], ids=["a push", "a ready pull request"])
@pytest.mark.parametrize("path, wanted", [
    (f"{AGENT}/spec/REQUIREMENTS.md", [asked(AGENT)]),
    (f"{AGENT}/spec/models/its/its.smt2", [asked(AGENT)]),
    (f"{PLUGIN}/spec/SECURITY.md", [asked(PLUGIN), asked("spec/models/across/across.smt2")]),
    (f"{PLUGIN}/spec/REQUIREMENTS.md", [asked(PLUGIN)]),
    (f"{SERVICE}/spec/REQUIREMENTS.md", [asked(SERVICE)]),
    (".github/spec/SECURITY.md", [asked(CI)]), ("examples/spec/models/its/its.smt2", [asked(EXAMPLES)]),
    ("spec/REQUIREMENTS.md", WHOLE), ("spec/models/root/root.smt2", WHOLE), ("spec/ARCHITECTURE.md", WHOLE),
])
def test_spec_10_a_change_of_a_spec_folder_runs_the_model_check_for_it(tmp_path, path, wanted, event):
    """SPEC-10: of a component's, the check of that component, with each model of the root's that names a section of the changed file; of the
    root's, that of every `spec/` folder. Not the check's own tests."""
    assert checks(Event(tmp_path, [path], event)) == (wanted, False)


@pytest.mark.parametrize("event", ["push", "pull_request"], ids=["a push", "a ready pull request"])
@pytest.mark.parametrize("path", ITSELF)
def test_spec_10_a_change_of_the_model_check_itself_runs_its_tests_and_every_check(tmp_path, path, event):
    """SPEC-10: its code or tests, or a solver pin. CI-10: on a push without those of its acceptance/ folder, neither run nor collected."""
    its = Event(tmp_path, [path], event)
    assert checks(its) == (WHOLE, True)
    calls = [c.split() for c in its.log.read_text().splitlines() if "pytest" in c]
    assert calls and {"--ignore=spec/tests/acceptance" in c for c in calls} == {event == "push"}, calls


@pytest.mark.parametrize("event", ["push", "pull_request"], ids=["a push", "a ready pull request"])
@pytest.mark.parametrize("files", OTHER_FILES, ids=["a component", "an acceptance folder", "no component", "two", "the workflow that runs it", "an example"])
def test_spec_10_no_other_push_or_ready_pr_runs_the_model_check(tmp_path, files, event):
    assert not Event(tmp_path, files, event).runs("spec"), f"changing {files} runs the model check"


def test_spec_10_a_later_push_not_changing_them_runs_no_model_check(tmp_path):
    """SPEC-10 with CI-06: the branch's earlier push changed spec/REQUIREMENTS.md; this one, against the
    branch's head before it, a component's code alone."""
    event = Event(tmp_path, [CODE[BROKER]], "push", earlier=["spec/REQUIREMENTS.md"])
    assert not event.runs("spec"), "a later push leaving spec/ alone runs the model check again"


@pytest.mark.parametrize("path", ["spec/REQUIREMENTS.md", f"{PLUGIN}/spec/REQUIREMENTS.md", "spec/check.py", ".github/spec/REQUIREMENTS.md"])
def test_spec_10_a_draft_pr_runs_no_model_check(tmp_path, path):
    """SPEC-10: no draft pull request, whatever it changes."""
    assert not Event(tmp_path, [path], draft=True).runs("spec"), f"a draft pull request changing {path} runs the model check"


@pytest.mark.parametrize("path, fail", [("spec/check.py", "-rs spec"), ("spec/check.py", "spec/check.py"), (f"{PLUGIN}/spec/REQUIREMENTS.md", f"check.py {PLUGIN}")],
                         ids=["its tests fail", "the model check fails", "a component's fails"])
@pytest.mark.parametrize("event", ["push", "pull_request"], ids=["a push", "a ready pull request"])
def test_spec_11_a_failing_model_check_or_its_tests_fail_the_events_check(tmp_path, event, path, fail):
    """SPEC-11: on the push or the pull request event that ran them, the model check's tests (pytest over spec/) or the model check
    (spec/check.py) failing fails its job (the shard that runs the check), and with it the event's check; nothing lets the failure through."""
    got = Event(tmp_path, [path], event, fail=fail).run("spec", {"shard": 0})
    assert got is not None, f"a {event} changing {path} runs no model check"
    assert got is False, f"on a {event}, the model check's job succeeds where `{fail}` fails"
