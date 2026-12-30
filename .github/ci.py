#!/usr/bin/env python3
"""What CI runs of the tests (spec/REQUIREMENTS.md beside this, "Tests in CI"): on a push to another branch than the default one, which
runs none (CI-57), the unit tests of each
component it changes (CI-03), and no integration or acceptance test (CI-10); on a pull request that is not
a draft, every test of the components it changes and of those built on them (CI-05, CI-53), but for CI's own and the examples', which
are built on every other and tested for their own changes alone, and the tests
across components where it changes the core or the root (CI-54).

    ci.py changed BRANCH CHOOSES    the files a push to BRANCH changes since its last commit whose run of this workflow
                                    finished (CI-06), one a line; GitHub is asked for that (gh, GH_TOKEN). CHOOSES: the name of the
                                    workflow's job or step that works out what is tested
    ci.py push                      of the changed files on stdin, what a push runs, a GitHub output line
                                    each: unit= (pytest's folders), vitest= (the page test runner's),
                                    spec=, spec_models= and spec_shards= (the model check: SPEC-10); empty of a push:
                                    tests= and pages= (the integration and acceptance tests, the second
                                    those that need the installed sandbox and its pages: each a JSON matrix
                                    of parts side by side), image= and agents= (the image's tests, the agents it is built
                                    for), installers= (the installers for real), commands= (the check of SVC-52: CI-60);
                                    lint= and trace= (whether the lint and the trace check run: CI-13, CI-23)
    ci.py pull                      the same of a pull request that is not a draft
    ci.py draft                     lint= and trace= alone, of a draft (CI-11)
    ci.py units                     unit= and vitest= of every component and across them (once a week: CI-47)

It knows no component by its name but the pages' folder, CI's own and the examples' (CI-58): which there are it reads from the tree (CMP-01), what
is built on what from the rules in tests/unit/test_architecture.py and the manifests (CI-53), and how a component's
tests are shared out from the `ci.json` in its `acceptance/` folder, where it has one:

    {"parts": [{"part": NAME, "take": [FILE...]}, ...],   parts of their own, FILE from the folder above on (acceptance/test_x.py);
                                                          one without `take`: all that no other takes. What no part takes runs with
                                                          the rest of the components beside it
     "needs": "pages",                                    they run where the sandbox is installed and its pages are built
     "apt": "PACKAGE...", "browsers": "NAME...",          what is installed for them: Debian's packages, Playwright's browsers
     "token": true}                                       they have GitHub's read-only token (the API's rate limit)

What of a component's acceptance tests has to have the image lies in `acceptance/image/`: the image's job runs it, with
the image's own tests; without an image, beside the others, it is skipped.

`needs`, `apt` and `browsers` may stand in a part too, for it alone, and `dist`: how pytest-xdist deals the part's tests out ("load": test
by test, where they share no state within a file; else file by file). The standard library alone."""
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = "."  # the root as a component: the tests across components are its
KINDS = ("plugins", "agents", "drivers")  # a component each directory in them (CMP-01)
GROUPS = ("src/services", "src/interfaces")  # and in these; every other directory of src/ is one itself
PAGES = Path("web/").name  # the pages' folder
CI, EXAMPLES = ".github", "examples"  # built on every other component (CMP-22), and tested for no change of one (CI-05)
TOPS = (PAGES, CI, EXAMPLES)  # the components that are a folder of the root's each
RULES = "tests/unit/test_architecture.py"
CONTRACT = "host/contract.py"  # a service's ops, with their arguments and limits (CI-55)
CHECK = ("spec/check.py", "spec/tests/", "pyproject.toml", "uv.lock")  # SPEC-10: the model check's own
EVERYTHING = ("pyproject.toml", "uv.lock")  # CI-12, with the harness
DOCUMENTS = ("REQUIREMENTS.md", "SECURITY.md")
TRACED = ("research/assumptions.md", ".github/trace.py")  # CI-23, with lab/ and the documents of each spec/


# --- the components ----------------------------------------------------------------------------------------

def harness(path: str) -> bool:
    """Whether a path is in the shared test harness (CI-17): conftest.py, tests/support/, tests/stubs/."""
    return path == "conftest.py" or path.startswith(("tests/support/", "tests/stubs/"))


def component(path: str) -> str | None:
    """The component a path belongs to (CMP-01), or None: it is the root's (tests/, run.sh, spec/, …)."""
    parts = path.split("/")
    if parts[0] in KINDS and len(parts) > 2:
        return "/".join(parts[:2])
    if parts[0] == "src" and len(parts) > 2:
        own = "/".join(parts[:2])
        if own not in GROUPS:
            return own
        return "/".join(parts[:3]) if len(parts) > 3 else None
    return parts[0] if parts[0] in TOPS and len(parts) > 1 else None


def every_component(root: Path) -> list:
    """Every component there is, in order."""
    found = [d for top in (*KINDS, *GROUPS, "src") if (root / top).is_dir() for d in sorted((root / top).iterdir())]
    found = [d.relative_to(root).as_posix() for d in found if d.is_dir() and d.name != "tests" and not d.name.startswith(("_", "."))]
    return [c for c in found if c not in GROUPS] + [c for c in TOPS if (root / c).is_dir()]


def rules(root: Path):
    """tests/unit/test_architecture.py's `allowed(user, used)`, with what of that file it uses: read, not
    imported, since the file needs the tests' environment."""
    named = {}
    for node in ast.parse((root / RULES).read_text()).body:
        for name in [node.name] if isinstance(node, ast.FunctionDef) else \
                [t.id for t in node.targets if isinstance(t, ast.Name)] if isinstance(node, ast.Assign) else []:
            named[name] = node
    if "allowed" not in named:
        sys.exit(f"{RULES} has no function allowed(user, used), from which CI reads what is built on what (CI-53)")
    wanted, used = ["allowed"], []
    while wanted:
        node = named.get(wanted.pop())
        if node and node not in used:
            used.append(node)
            wanted += [n.id for n in ast.walk(node) if isinstance(n, ast.Name)]
    scope = {}
    exec(compile(ast.Module(sorted(used, key=lambda n: n.lineno), []), RULES, "exec"), scope)
    return scope["allowed"]


def manifests(root: Path, kind: str) -> dict:
    """{component: its manifest} of the plugins, the agents or the drivers."""
    return {f"{kind}/{f.parent.name}": json.loads(f.read_text()) for f in sorted((root / kind).glob(f"*/{kind[:-1]}.json"))}


def built_on(root: Path) -> dict:
    """{component: those built on it, directly or through others} (CI-53)."""
    every, allowed = every_component(root), rules(root)
    direct = {c: {u for u in every if u != c and allowed(u.removeprefix("src/"), c.removeprefix("src/"))} for c in every}
    for plugin, its in manifests(root, "plugins").items():
        if its.get("builtOn"):
            direct.setdefault(its["builtOn"], set()).add(plugin)
    for driver, its in manifests(root, "drivers").items():
        if its.get("pages") and PAGES in every:
            direct[driver].add(PAGES)
    found = {}
    for c in direct:
        reached, wanted = set(), [c]
        while wanted:
            new = direct.get(wanted.pop(), set()) - reached
            reached |= new
            wanted += new
        found[c] = reached - {c}
    return found


def imported(file: Path) -> set:
    """The names of the modules a Python file imports, each `from a import b` as a.b too."""
    found = set()
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found |= {node.module, *(f"{node.module}.{a.name}" for a in node.names)}
    return found


def shared(path: str, service: str, root: Path) -> bool:
    """Whether a file of a service is of its shared part (CI-55), for which what is built on it is tested: its
    contract, the modules of it that the service client imports, directly or through one another, and its
    container side, which is the client's there. Of a service without a contract every file is, but its tests."""
    if path.startswith(f"{service}/tests/"):
        return False
    if not (root / service / CONTRACT).is_file() or path == f"{service}/{CONTRACT}" or path.startswith(f"{service}/container/"):
        return True
    wanted, found = [f for f in (root / "src/interfaces/service").rglob("*.py") if "tests" not in f.parts], set()
    while wanted:
        for name in imported(wanted.pop()):
            module = root / "src" / name.replace(".", "/")
            for file in (module.with_suffix(".py"), module / "__init__.py"):
                if file.is_file() and file.is_relative_to(root / service) and file not in found:
                    found.add(file)
                    wanted.append(file)
    return root / path in found


# --- their tests --------------------------------------------------------------------------------------------

def tests_of(c: str, root: Path) -> list:
    """The folder that holds a component's tests, where it has any."""
    return [t for t in ["tests" if c == ROOT else f"{c}/tests"] if (root / t).is_dir()]


def units(components, root: Path) -> dict:
    """The unit folders of these components that there are: pytest's (`unit`, with .py tests) and the page
    test runner's (`vitest`, with .test.ts or .test.tsx)."""
    found = {"unit": [], "vitest": []}
    for folder_ in dict.fromkeys(f"{t}/unit" for c in components for t in tests_of(c, root)):
        there = root / folder_
        if any(there.rglob("test_*.py")):
            found["unit"].append(folder_)
        if any(there.rglob("*.test.ts")) or any(there.rglob("*.test.tsx")):
            found["vitest"].append(folder_)
    return found


def folder(path: str) -> str | None:
    """The `acceptance/` folder a path lies in (its first), or None."""
    parts = path.split("/")
    return "/".join(parts[:parts.index("acceptance") + 1]) if "acceptance" in parts[:-1] else None


def stage(components, root: Path) -> list:
    """These components' integration and acceptance folders (CI-05), the pages' in a browser among them (CMP-21); of the root's also the
    tests of the real plugins, agents and drivers together and the image's (CI-54)."""
    return [f"{t}/{kind}" for t in dict.fromkeys(t for c in components for t in tests_of(c, root))
            for kind in ("integration", "acceptance", *(("real", "e2e") if t == "tests" else ("e2e/integration", "e2e/acceptance"))) if (root / t / kind).is_dir()]


def base_of(folder_: str) -> str:
    """The folder that a folder of tests is shared out from, whose acceptance/ has the ci.json: a component's tests/, or its tests/e2e/."""
    return folder_[:re.match(r"(.*?/)?tests(/e2e)?(?=/|$)", folder_).end()]


def within(a: str, b: str) -> bool:
    """Whether path a is b, or lies in it."""
    return a == b or a.startswith(b.rstrip("/") + "/")


def share(take, taken, found, root: Path) -> list:
    """What a part's `take` holds of these folders; of a part without one (None), each folder with tests that no `taken`
    has, less (--ignore=) those within it."""
    if take is not None:
        return list(dict.fromkeys([t for f in found for t in take if within(t, f) and (root / t).exists()] + [f for f in found for t in take if within(f, t)]))
    out = []
    for f in found:
        inside = [t for t in taken if within(t, f)]
        if any(not any(within(p.relative_to(root).as_posix(), t) for t in taken) for p in (root / f).rglob("test_*.py")):
            out += [f, *("--ignore=" + t for t in inside)]
    return out


def parts(found, root: Path) -> dict:
    """These folders' tests as parts to run side by side, none twice and none left out: {"tests": [...], "pages": [...]},
    each part with its name, pytest's arguments and what is installed for it."""
    made, rest = {"tests": [], "pages": []}, {}

    def entry(name, args, *settings):
        def every(key):
            return " ".join(dict.fromkeys(word for s in settings for word in s.get(key, "").split()))
        return {"part": name, "tests": " ".join(args), "dist": every("dist") or "loadfile", "apt": every("apt"), "browsers": every("browsers"),
                "token": any(s.get("token") for s in settings)}
    for base in dict.fromkeys(map(base_of, found)):
        own = [f for f in found if base_of(f) == base]
        file = root / base / "acceptance/ci.json"
        its = json.loads(file.read_text()) if file.is_file() else {}
        whose = "across components" if base == "tests" else base.partition("/tests")[0]
        takes = {p["part"]: [f"{base}/{t}" for t in p["take"]] if "take" in p else None for p in its.get("parts", [])}
        taken = [t for take in takes.values() for t in take or ()]
        for p in its.get("parts", []):
            if args := share(takes[p["part"]], taken, own, root):
                made[p.get("needs") or its.get("needs", "tests")].append(entry(f"{whose}: {p['part']}", args, p, its))
        if None not in takes.values() and (args := share(None, taken, own, root)):
            if its.get("needs"):
                made[its["needs"]].append(entry(whose, args, its))
            else:
                rest.setdefault(base.split("/")[0], []).append((args, its))
    made["tests"] += [entry(f"{top}: the rest", [a for args, _ in those for a in args], *(its for _, its in those)) for top, those in rest.items()]
    return made


# --- the model check (SPEC-10) --------------------------------------------------------------------------------

def model_check(paths, root: Path) -> dict:
    """What the model check is given: `all`, or the components whose spec/ changed with the root's models that name a changed
    document of theirs; and the shards of its own tests, where they run, else its check alone."""
    own = [p for p in paths if p.startswith("spec/") or p in EVERYTHING]
    theirs = {c: [p for p in paths if p.startswith(f"{c}/spec/")] for c in dict.fromkeys(filter(None, map(component, paths)))}
    theirs = {c: files for c, files in theirs.items() if files}
    if own or any(not (root / c / "spec").is_dir() for c in theirs):
        return {"spec": ["all"], "spec_models": [], "spec_shards": "[0, 1, 2, 3]" if any(p.startswith(CHECK) for p in own) else "[0]"}
    named = [f'"{p}: ' for files in theirs.values() for p in files if p.endswith(DOCUMENTS)]
    models = [m.relative_to(root).as_posix() for m in sorted((root / "spec/models").glob("*/*.smt2")) if any(n in m.read_text() for n in named)] if named else []
    return {"spec": list(theirs), "spec_models": models, "spec_shards": "[0]"}


# --- what an event runs -----------------------------------------------------------------------------------------

def push(paths, root: Path = Path(".")) -> dict:
    """What a push that changes `paths` runs: the unit tests of the components it changes (CI-03), those across
    components for a file of no component's (CI-18), all of them for the harness (CI-17); nothing for an acceptance folder (CI-09, CI-10)
    or a Markdown file of no component's (CI-09)."""
    paths, changed = [p.strip() for p in paths if p.strip()], []
    for path in paths:
        c = component(path)
        if harness(path):
            changed += [*every_component(root), ROOT]
        elif not (folder(path) or (path.startswith(f"{c}/spec/") if c else path.endswith(".md"))):
            changed.append(c or ROOT)
    return outputs(changed, [], paths, root)


def pull(paths, root: Path = Path(".")) -> dict:
    """What a pull request that changes `paths` and is no draft runs: every test of the components it changes and of those built
    on them (CI-05, CI-55), but for CI's own and the examples', of all where it changes what they all share (CI-12), and those across components
    for the core and the root (CI-54); and the check of SVC-52 for any file but CI's own, the examples' and Markdown files (CI-60)."""
    paths = [p.strip() for p in paths if p.strip()]
    chosen, across = [], any(harness(p) or p in EVERYTHING for p in paths)
    if across:
        chosen = every_component(root)
    else:
        on = built_on(root) if any(map(component, paths)) else {}
        for path in paths:
            c = component(path)
            if c is None:  # lab/ and research/ are read by the trace check alone (CI-22, CI-54)
                across = across or not path.endswith(".md") and not path.startswith(("spec/", "lab/", "research/"))
            elif not path.startswith(f"{c}/spec/"):
                apart = c.startswith("src/services/") and c != "src/services/interface" and not shared(path, c, root)
                higher = [] if apart else sorted(on.get(c, set()) - {CI, EXAMPLES})
                chosen += [c, *higher]
                across = across or c.startswith("src/") and bool(higher)
    chosen += [ROOT] * across
    return {**outputs(chosen, stage(chosen, root), paths, root), "installers": ["true"] * across, "commands": ["true"] * any(component(p) not in (CI, EXAMPLES) and not p.endswith(".md") for p in paths)}


def draft(paths, root: Path = Path(".")) -> dict:
    """What every event that changes `paths` runs, a draft's too: the lint (CI-13) and the trace check (CI-23), each where what it reads has changed."""
    paths = [p.strip() for p in paths]
    return {"lint": ["true"] * any(p in EVERYTHING or p.endswith(".py") and not p.startswith("lab/") for p in paths),
            "trace": ["true"] * any(p in TRACED or p.startswith("lab/") or p.split("/")[-2:-1] == ["spec"] and p.split("/")[-1] in DOCUMENTS for p in paths)}


def outputs(unit_of, found, paths, root: Path) -> dict:
    """Each output's name and value: a list (written space-separated) or a JSON text."""
    image = [f for f in found if within(f, "tests/e2e")]
    if "tests/e2e" in image:  # with it what a component has to show in the image
        image += [d.relative_to(root).as_posix() for d in sorted(root.glob("*/*/tests/acceptance/image"))]
    made = parts([f for f in found if f not in image], root)
    return {**units(unit_of, root), **{name: json.dumps(its) for name, its in made.items()}, "image": image,
            "agents": json.dumps([m.partition("/")[2] for m in manifests(root, "agents")]) if image else "[]", "installers": [], "commands": [], **model_check(paths, root), **draft(paths)}


def git(*args) -> str:
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], check=True, capture_output=True, text=True).stdout.strip()


def has_commit(sha: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True).returncode == 0


def github(path: str, **asked) -> dict:
    """GitHub's answer to a GET of this repository's API; where there is none, the run fails: nobody would test what it leaves out."""
    done = subprocess.run(["gh", "api", "--method", "GET", f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}", *(w for k, v in asked.items() for w in ("-f", f"{k}={v}"))], capture_output=True, text=True)
    if done.returncode != 0:
        sys.exit(f"::error::GitHub does not say which runs finished (CI-06): {done.stderr.strip()}")
    return json.loads(done.stdout)


def last_finished(branch: str, chooses: str) -> str | None:
    """The last commit of `branch` for whose push this workflow ran to its end, passed or failed: not one that a newer push cancelled (CI-19),
    that still runs, or that failed before it knew what to test, which its job or step `chooses` works out."""
    workflow = os.environ["GITHUB_WORKFLOW_REF"].partition("@")[0].rsplit("/", 1)[-1]

    def chose(run) -> bool:
        jobs = github(f"actions/runs/{run['id']}/jobs", per_page=100)["jobs"]
        return any(one["name"] == chooses and one["conclusion"] == "success" for job in jobs for one in (job, *job.get("steps", ())))
    return next((run["head_sha"] for run in github(f"actions/workflows/{workflow}/runs", branch=branch, event="push", per_page=100)["workflow_runs"]
                 if run["status"] == "completed" and (run["conclusion"] == "success" or run["conclusion"] == "failure" and chose(run))), None)


def changed(branch: str, chooses: str) -> list:
    """The files a push to `branch` changes (CI-06): against last_finished() where that is an ancestor of HEAD;
    else (a new branch, a force-push) every file one of the push's
    commits changes against its first parent (a root commit: all its files), the push's commits being
    those that HEAD reaches and neither another branch's head (origin/*) nor that commit
    does, which is fetched by its sha where the checkout lacks it (a force-push's old head)."""
    last = last_finished(branch, chooses)
    if last and not has_commit(last):
        fetched = subprocess.run(["git", "fetch", "-q", "--no-tags", "origin", last], capture_output=True, text=True)
        if not has_commit(last):  # more tests, never fewer
            print(f"::warning::the branch's last commit whose run finished ({last}) is out of reach: {fetched.stderr.strip()}", file=sys.stderr)
            last = None
    if last and subprocess.run(["git", "merge-base", "--is-ancestor", last, "HEAD"]).returncode == 0:
        return git("diff", "--name-only", "--no-renames", last, "HEAD").splitlines()
    heads = [r for r in git("for-each-ref", "--format=%(refname)", "refs/remotes/origin").split()
             if r not in (f"refs/remotes/origin/{branch}", "refs/remotes/origin/HEAD")] + [last] * bool(last)
    found = git("log", "--format=", "--name-only", "--no-renames", "--diff-merges=first-parent", "HEAD",
                *(["--not", *heads] if heads else []), "--").splitlines()
    return list(dict.fromkeys(f for f in found if f.strip()))


def main(argv) -> int:
    root = Path(".")
    if argv in (["push"], ["pull"], ["draft"]):
        found = {"push": push, "pull": pull, "draft": draft}[argv[0]](sys.stdin, root)
    elif argv == ["units"]:
        found = units([*every_component(root), ROOT], root)
    elif argv[:1] == ["changed"] and len(argv) == 3:
        print("\n".join(changed(*argv[1:])))
        return 0
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for name, value in found.items():
        print(f"{name}={value if isinstance(value, str) else ' '.join(value)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
