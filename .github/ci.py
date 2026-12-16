#!/usr/bin/env python3
"""What CI runs of the tests (REQUIREMENTS.md, "Tests in CI"): on a push, the unit tests of each
component it changes (CI-03) and the acceptance folders it changes (CI-04); on a pull request, the
integration and acceptance folders of the components a job covers (CI-05).

    git diff --name-only BASE HEAD | ci.py push      a GitHub output line per name: unit= (pytest's
                                                      folders), vitest= (the page's test runner's),
                                                      <job>_acceptance= for each job, space-separated
    ci.py folders KIND... -- ROOT...                  each ROOT/tests/KIND there is (ROOT . the
                                                      repository's tests/KIND), space-separated

A component (CI-01) is src/<layer>, plugins/<name>, agents/<name>, drivers/<name>, web, or tests (the
tests across components, which count every component's change as theirs). The standard library alone.
"""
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


def main(argv) -> int:
    if argv[:1] == ["push"]:
        for name, found in push(sys.stdin).items():
            print(f"{name}={' '.join(found)}")
        return 0
    if argv[:1] == ["folders"] and "--" in argv:
        split = argv.index("--")
        print(" ".join(folders(argv[1:split], argv[split + 1:])))
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
