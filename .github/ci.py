#!/usr/bin/env python3
"""What CI runs of the tests (REQUIREMENTS.md, "Tests in CI"): on a push, the unit tests of each
component it changes (CI-03) and the acceptance folders it changes (CI-04); on a pull request, the
integration and acceptance folders of the components a job covers (CI-05).

    git diff --name-only BASE HEAD | ci.py push      a GitHub output line per name: unit= (pytest's
                                                      folders), vitest= (the page's test runner's),
                                                      <job>_acceptance= for each job, space-separated
    ci.py folders KIND... -- ROOT...                  each ROOT/tests/KIND there is (ROOT . the
                                                      repository's tests/KIND), space-separated
    PULLS | ci.py base BRANCH DEFAULT BEFORE          the commit a push to BRANCH is compared with
                                                      (CI-06), PULLS the API's open pull requests
    ci.py matrix JOB [FOLDER...]                      the parts of JOB (core, plugins) with tests to
                                                      run, as a JSON matrix: of the push's acceptance
                                                      FOLDERs, else of the pull request's folders
    ci.py share JOB PART [FOLDER...]                  that part's share of them, space-separated
    ci.py take TAKE TAKEN FOLDER...                   the share of a part taking TAKE, of parts
                                                      taking TAKEN (the web job's pages parts)

A component (CI-01) is src/<layer>, plugins/<name>, agents/<name>, drivers/<name>, web, or tests (the
tests across components, which count every component's change as theirs). The standard library alone.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

# The job that runs an acceptance folder: the first prefix it starts with (tests.yml), else the tests
# across components.
JOBS = (
    ("web/tests/e2e/", "browser"),
    ("tests/e2e/", "image"),
    ("drivers/web/", "server"),
    ("drivers/orchestrator/", "core"),
    ("src/", "core"),
    ("plugins/", "plugins"),
    ("agents/", "plugins"),
)
# The jobs split into parts side by side (tests.yml), each part's tests none twice and none left out.
# core: a part's `components`, shell patterns. plugins: a part's `take`, folders or files, each run
# where the job's folders hold it; the part whose take is empty runs the rest, less what others take.
PARTS = {
    "core": [
        {"part": "the orchestrator driver", "components": "drivers/orchestrator"},
        {"part": "broker, orchestration, services, interfaces", "components": "src/*"},
    ],
    "plugins": [
        {"part": "token-auth's refresh", "take": "plugins/token-auth/tests/acceptance/test_refresh.py"},
        {"part": "upstream-proxy", "take": "plugins/upstream-proxy"},
        {"part": "gcp-vm's VM lifetime", "take": "plugins/gcp-vm/tests/acceptance/test_lifetime.py"},
        {"part": "the rest", "take": ""},
    ],
}
ROOTS = {"core": ("drivers/orchestrator", "src/*"), "plugins": ("plugins/*", "agents/*")}
NAMES = ("core", "plugins", "cross", "server", "browser", "image")
NESTED = ("src", "plugins", "agents", "drivers")


def harness(path: str) -> bool:
    """Whether a path is in the shared test harness (CI-17): conftest.py, tests/support/, tests/stubs/."""
    return path == "conftest.py" or path.startswith(("tests/support/", "tests/stubs/"))


def every_component(root: Path) -> list:
    """Every component there is (CI-01), the tests across components last."""
    found = [f"{top}/{d.name}" for top in NESTED if (root / top).is_dir()
             for d in sorted((root / top).iterdir()) if d.is_dir()]
    return found + [c for c in ("web", "tests") if (root / c).is_dir()]


def folder(path: str) -> str | None:
    """The `acceptance/` folder a path lies in (its first), or None."""
    parts = path.split("/")
    if "acceptance" not in parts[:-1]:
        return None
    return "/".join(parts[:parts.index("acceptance") + 1])


def job(folder_: str) -> str:
    return next((name for prefix, name in JOBS if folder_.startswith(prefix)), "cross")


def component(path: str) -> str | None:
    """The component a path belongs to (CI-01), or None (pyproject.toml, run.sh, spec/, …)."""
    parts = path.split("/")
    if parts[0] in NESTED and len(parts) > 2:
        return "/".join(parts[:2])
    if parts[0] in ("web", "tests") and len(parts) > 1:
        return parts[0]
    return None


def tests_of(c: str) -> str:
    """A component's tests folder: the tests across components are the repository's own tests/."""
    return "tests" if c == "tests" else f"{c}/tests"


def unit_folders(components, root: Path) -> tuple[list, list]:
    """The unit folders of these components that there are: pytest's (with .py tests) and the page's
    test runner's (with .test.ts/.test.tsx)."""
    pytest, vitest = [], []
    for c in components:
        unit = f"{tests_of(c)}/unit"
        if not (root / unit).is_dir():
            continue
        if any((root / unit).rglob("test_*.py")):
            pytest.append(unit)
        if any((root / unit).rglob("*.test.ts")) or any((root / unit).rglob("*.test.tsx")):
            vitest.append(unit)
    return pytest, vitest


def push(paths, root: Path = Path(".")) -> dict:
    """What a push that changes `paths` runs: each name's folders, in the order first named."""
    acceptance, changed = {name: [] for name in NAMES}, []
    for path in filter(None, (p.strip() for p in paths)):
        if harness(path):
            changed.extend(c for c in every_component(root) if c not in changed)
            continue
        f = folder(path)
        if f:  # one of no component (spec/) is the model check's job's, no push's (CI-01, CI-04)
            if component(f) and (root / f).is_dir() and f not in acceptance[job(f)]:
                acceptance[job(f)].append(f)
            continue
        c = component(path) or "tests"  # a file of no component runs the tests across components (CI-18)
        if c not in changed:
            changed.append(c)
    if changed and "tests" not in changed:
        changed.append("tests")  # the tests across components: every component's are theirs
    pytest, vitest = unit_folders(changed, root)
    return {"unit": pytest, "vitest": vitest, **{f"{name}_acceptance": acceptance[name] for name in NAMES}}


def folders(kinds, roots, root: Path = Path(".")) -> list:
    """Each `<root>/tests/<kind>` that is there, roots in order, kinds in order within each."""
    found = []
    for r in roots:
        for kind in kinds:
            f = f"{tests_of('tests' if r in ('.', '') else r.rstrip('/'))}/{kind}"
            if (root / f).is_dir():
                found.append(f)
    return found


def pulls(text: str) -> list:
    """The pull requests in the API's answer: one JSON array, or one per page (`gh api --paginate`)."""
    found, decoder, at = [], json.JSONDecoder(), 0
    while True:
        while at < len(text) and text[at].isspace():
            at += 1
        if at == len(text):
            return found
        page, at = decoder.raw_decode(text, at)
        found.extend(page if isinstance(page, list) else [page])


def git(*args) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def base(branch: str, default: str, before: str, open_pulls: list, repo: str = "") -> str:
    """The commit a push to `branch` is compared with (CI-06): on the default branch and on an open pull
    request's base, its head before the push; else the merge base with its open pull request's base (the
    nearest of several), else with the nearest open pull request's base other than itself, else with the
    default branch. Nearest: fewest commits from the merge base to HEAD; of two as near, the default
    branch, else the first by name. A base not fetched (no origin/<name>) is passed over."""
    bases = {(p.get("base") or {}).get("ref") for p in open_pulls} - {None}
    if branch == default or branch in bases:
        return before

    def ours(p):  # its pull request: from this repository's branch (a fork's of the same name is not)
        head = p.get("head") or {}
        return head.get("ref") == branch and (not repo or ((head.get("repo") or {}).get("full_name") in (None, repo)))
    own = {p["base"]["ref"] for p in open_pulls if ours(p) and (p.get("base") or {}).get("ref")}
    candidates = sorted(own or (bases - {branch}) or {default})
    nearest = None
    for name in candidates:
        try:
            merge_base = git("merge-base", f"origin/{name}", "HEAD")
        except subprocess.CalledProcessError:
            continue
        key = (int(git("rev-list", "--count", f"{merge_base}..HEAD")), name != default, name)
        if nearest is None or key < nearest[0]:
            nearest = (key, merge_base)
    return nearest[1] if nearest else git("merge-base", f"origin/{default}", "HEAD")


def within(a: str, b: str) -> bool:
    """Whether path a is b, or lies in it."""
    return a == b or a.startswith(b.rstrip("/") + "/")


def take_share(take: str, taken: str, found, root: Path = Path(".")) -> list:
    """A part's share of the folders: what its `take` holds of them; an empty take, each folder no
    take of `taken` covers, less (--ignore=) the takes within it."""
    take, taken, out = take.split(), taken.split(), []
    if take:
        out = [t for f in found for t in take if within(t, f) and (root / t).exists()]
        out += [f for f in found for t in take if within(f, t)]
    else:
        for f in found:
            if not any(within(f, t) for t in taken):
                out += [f] + ["--ignore=" + t for t in taken if within(t, f) and t != f]
    return list(dict.fromkeys(out))


def expand(patterns, root: Path) -> list:
    return [str(p.relative_to(root)) for pat in patterns for p in sorted(root.glob(pat)) if p.is_dir()]


def share(job_: str, part: dict, acceptance, root: Path = Path(".")) -> list:
    """A part's share of its job's tests: of the push's acceptance folders, else (none given) of the
    integration and acceptance folders of the job's components."""
    if job_ == "core":
        comps = expand(part["components"].split(), root)
        if acceptance:
            return [f for f in acceptance if any(within(f, c) for c in comps)]
        return folders(["integration", "acceptance"], comps, root)
    found = list(acceptance) or folders(["integration", "acceptance"], expand(ROOTS[job_], root), root)
    return take_share(part["take"], " ".join(p["take"] for p in PARTS[job_]), found, root)


def main(argv) -> int:
    if argv[:1] == ["matrix"] and len(argv) > 1 and argv[1] in PARTS:
        print(json.dumps([p for p in PARTS[argv[1]] if share(argv[1], p, argv[2:])]))
        return 0
    if argv[:1] == ["share"] and len(argv) > 2 and argv[1] in PARTS:
        part = next(p for p in PARTS[argv[1]] if p["part"] == argv[2])
        print(" ".join(share(argv[1], part, argv[3:])))
        return 0
    if argv[:1] == ["take"] and len(argv) > 2:
        print(" ".join(take_share(argv[1], argv[2], argv[3:])))
        return 0
    if argv[:1] == ["push"]:
        for name, found in push(sys.stdin).items():
            print(f"{name}={' '.join(found)}")
        return 0
    if argv[:1] == ["folders"] and "--" in argv:
        split = argv.index("--")
        print(" ".join(folders(argv[1:split], argv[split + 1:])))
        return 0
    if argv[:1] == ["base"] and len(argv) == 4:
        print(base(*argv[1:], pulls(sys.stdin.read()), os.environ.get("GITHUB_REPOSITORY", "")))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
