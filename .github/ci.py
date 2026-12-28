#!/usr/bin/env python3
"""What CI runs of the tests (REQUIREMENTS.md, "Tests in CI"): on a push, the unit tests of each
component it changes (CI-03) and the acceptance folders it changes (CI-04); on a pull request that is not
a draft, every unit test and the integration and acceptance folders of the components a job covers (CI-05).

    ci.py changed BRANCH BEFORE                       the files a push to BRANCH changes (CI-06), one a
                                                      line; BEFORE the branch's head before the push
    ci.py changed ... | ci.py push                    a GitHub output line per name: unit= (pytest's
                                                      folders), vitest= (the page's test runner's),
                                                      <job>_acceptance= for each job, space-separated,
                                                      spec=true where it runs the model check (SPEC-10)
    ci.py units                                       unit= and vitest= of every component (CI-05)
    ci.py folders KIND... -- ROOT...                  each ROOT/tests/KIND there is (ROOT . the
                                                      repository's tests/KIND), space-separated
    ci.py matrix JOB [FOLDER...]                      the parts of JOB (core, plugins, cross, pages) with tests
                                                      to run, as a JSON matrix: of the push's acceptance
                                                      FOLDERs, else of the pull request's folders
    ci.py share JOB PART [FOLDER...]                  that part's share of them, space-separated

A component (CI-01) is src/<layer>, plugins/<name>, agents/<name>, drivers/<name>, web, or tests (the
tests across components, which count every component's change as theirs). The standard library alone.
"""
import json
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
# core: a part's `components`, shell patterns, and, where its tests share no state within a file, `dist`: how pytest-xdist deals
# them out ("load": test by test, else file by file); of parts with the same components, each has a `take` too. plugins: a part's `take`, folders or files, each run
# where the job's folders hold it; the part whose take is empty runs the rest, less what others take. cross, the tests across components, and pages, the web job's
# pages in a browser: as plugins; a part with `dist` "load" has files whose every test brings a host or a server of its own, so that a file of many tests is not one worker's to run.
PARTS = {
    "core": [
        {"part": "the orchestrator driver", "components": "drivers/orchestrator"},
        # The services', which wait out limits of 10 and 30 s, in three parts of about the same length: the runs end to end and their containers
        # (a real Docker's among them), the holders and the user's executor's copies; the prompts on their way and what a run's code may ask, minutes in
        # each file, every test with services, ports and a stand-in docker of its own; and the rest.
        {"part": "services", "components": "src/services", "take": ""},
        {"part": "services' runs and jobs", "components": "src/services", "take": " ".join(f"src/services/tests/acceptance/test_{name}.py" for name in (
            "run_container", "run_networks", "run_jobs", "session_holders", "user_files_jobs"))},
        {"part": "services' prompts and a plugin's reach", "components": "src/services", "dist": "load", "take": " ".join(f"src/services/tests/acceptance/test_{name}.py" for name in (
            "prompts", "plugin_reach", "built_images", "tied_containers", "job_executor"))},
        # The runtime port's contract test and the broker's networks, on the runner's own Docker: containers waited for, minutes in
        # one file, each test with names and an address range of its own.
        {"part": "the ports and their backends", "components": "src/broker src/orchestration src/storage", "dist": "load"},
        {"part": "the other layers", "components": "src/common src/interfaces", "take": ""},
        # A run's plan: runs end to end, minutes in each file, every test with a HOME, services and a stand-in docker of its own.
        {"part": "a run's plan", "components": "src/common src/interfaces", "dist": "load", "take": " ".join(f"src/interfaces/tests/acceptance/test_{name}.py" for name in ("run_plan", "run_plan_job"))},
    ],
    "plugins": [
        {"part": "token-auth's refresh", "take": "plugins/token-auth/tests/acceptance/test_refresh.py"},
        {"part": "upstream-proxy", "take": "plugins/upstream-proxy"},
        {"part": "gcp-vm's VM lifetime", "take": "plugins/gcp-vm/tests/acceptance/test_lifetime.py"},
        # A run's stage and its broker, a process of its own, for each test, which shares nothing with another's.
        {"part": "gcp-vm's broker", "dist": "load", "take": " ".join(f"plugins/gcp-vm/tests/acceptance/test_{name}.py" for name in ("broker", "run", "ssh", "tools", "zones"))},
        {"part": "the agents", "take": "agents"},
        {"part": "github and dev-server", "take": "plugins/github plugins/dev-server"},
        {"part": "the rest", "take": ""},
    ],
    "cross": [
        # The services' stack on a host of the test's own (tests/acceptance/stack_host.py: systemd, a Docker Engine, the services' stack). Each test leaves it as it found it, and together they
        # take a quarter of an hour: each worker brings a host, and takes the next test.
        {"part": "the services' stack on a host of its own", "dist": "load", "take": "tests/acceptance/test_stack.py"},
        # Each file with such a host, which its tests share: one file, one worker.
        {"part": "the stack's host: whose a container is, and the broker", "take": " ".join(f"tests/acceptance/test_{name}.py" for name in ("stack_whose", "stack_broker"))},
        # A run's VS Code; and a run with every kind of container there is, VS Code's among them, for what none of them may have of the host.
        {"part": "the stack's host: VS Code", "take": "tests/acceptance/test_stack_vscode.py tests/acceptance/test_stack_vscode_real.py tests/acceptance/test_stack_boundaries.py"},
        # The same, but tests of half a minute and more, any of which may run on any host: each worker brings one, and takes the next test.
        {"part": "the stack's host: Docker's restart and Sysbox", "dist": "load", "take": "tests/acceptance/test_stack_docker_restart.py"},
        {"part": "the stack's host: runs in containers", "dist": "load", "take": "tests/acceptance/test_stack_runs.py tests/acceptance/test_stack_runs_end.py"},
        {"part": "the stack's host: the plugins' processes", "take": "tests/acceptance/test_stack_plugin_processes.py tests/acceptance/test_stack_gcp_vm.py"},
        # The containers of the stack that are no service's, on a host of theirs; an agent's sign-in, which builds images of its own, on another.
        {"part": "the stack's host: the user's executor and the sweep", "take": "tests/acceptance/test_stack_beside.py"},
        {"part": "the stack's host: an agent's sign-in", "take": "tests/acceptance/test_stack_sign_in.py"},
        # The sweep of kept runs: runs end to end, each test with a HOME, services and a stand-in docker of its own, and one that waits for two of the sweep's hours, a minute each (libfaketime: tests.yml).
        {"part": "the sweep of kept runs", "dist": "load", "take": "drivers/cli/tests/acceptance/test_sweep_runs.py"},
        # A host each, side by side: the runs' agents on theirs; and an agent's image built there, with the vpn and the virtualization plugin's programs, two VPNs' servers and Sysbox's package.
        {"part": "the stack's host: the agents' networks, beside a VPN and Sysbox", "take": "tests/acceptance/test_stack_agents.py tests/acceptance/test_stack_two_networks.py"},
        # Tunnels, and the containers beside the agents', and the one whole run of the migration script; and 20 runs at once on a runner of their own, on which a time is taken (NET-06).
        {"part": "the stack's host: tunnels to the credential proxy, and a migration", "take": "tests/acceptance/test_stack_tunnels.py tests/acceptance/test_migration.py"},
        {"part": "the stack's host: the networks of 20 runs", "take": "tests/acceptance/test_stack_many_networks.py"},
        # What the stack's volume outlives, and runs that write in it; and what the migration script copies into it: a host each.
        {"part": "the stack's host: the stack's volume, and what a migration copies into it", "take": "tests/acceptance/test_stack_volume.py tests/acceptance/test_migration_copy.py"},
        # The migration script (REQUIREMENTS.md, The migration script), until it goes (MIG-16): each update and each case on a host of its own; its one whole run beside the tunnels.
        {"part": "the stack's host: the migration from the version before", "dist": "load", "take": "tests/acceptance/test_stack_update.py tests/acceptance/test_migration_cases.py"},
        {"part": "the stack's host: a migration's copy that does not go through at once", "dist": "load", "take": "tests/acceptance/test_migration_copy_cases.py"},
        {"part": "the installers", "dist": "load", "take": " ".join(["tests/integration/test_install.py", *(f"tests/acceptance/test_{name}.py" for name in (
            "build_cache", "host_prerequisites", "install_host", "install_sh", "logging_installers", "migration_install", "migration_install_host", "services_install", "stack_install", "stack_options", "units"))])},
        # The host image for the container registry (host_image.py): one test builds it on the runner's own Docker, for minutes.
        {"part": "the host image for the registry", "dist": "load", "take": "tests/acceptance/test_ci_host_image.py"},
        # The stack's keys, and run.sh as its thin client: a host each, side by side.
        {"part": "the stack's host: the keys, and run.sh", "take": "tests/acceptance/test_stack_secrets.py tests/acceptance/test_stack_run_sh.py"},
        # What the compose file's template may not open: the architecture check over a copy of the repository for each case, 20 s each; a worker has a copy of its own.
        {"part": "the compose file's template", "dist": "load", "take": "tests/acceptance/test_stack_file.py"},
        # What the code and the workflows are to keep to: each check over a copy of the repository, some tens of seconds a file.
        {"part": "the repository's own checks", "take": " ".join(f"tests/acceptance/test_{name}.py" for name in (
            "ci_auto_merge", "ci_lab", "ci_mermaid", "ci_parts", "ci_pull_request", "ci_push", "ci_trace", "code_owners", "core_names_no_plugin", "layers", "logging_code", "logging_container_code", "migration_code",
            "documented", "plugin_web_dependencies", "service_contracts", "service_files", "storage_layers", "unit_commands", "user_files_code"))},
        # The web server's image for it, by the same program.
        {"part": "the web server's image for the registry", "dist": "load", "take": "tests/acceptance/test_ci_web_image.py"},
        # The web UI's containers, whose web server's image is built on the test's host, and the orchestrator driver's: a host for each file, two side by side.
        {"part": "the stack's host: the web UI", "take": "tests/acceptance/test_stack_web.py tests/acceptance/test_stack_orchestrator.py"},
        {"part": "the stack's host: the web UI off loopback and behind the sign-in", "take": "tests/acceptance/test_stack_web_bind.py tests/acceptance/test_stack_web_sign_in.py"},
        # 20 runs with a demo and VS Code each, on a runner of their own: a time is taken (NET-06).
        {"part": "the stack's host: the web UI on the networks of 20 runs", "take": "tests/acceptance/test_stack_web_networks.py"},
        {"part": "the stack's host: the web UI where a name server answers every name", "take": "tests/acceptance/test_stack_web_names.py"},
        # What install.sh hands over of the web UI, over stand-ins, and the compose file as Docker reads it.
        {"part": "the web UI's options", "dist": "load", "take": "tests/acceptance/test_web_options.py tests/acceptance/test_web_options_sign_in.py tests/acceptance/test_stack_file_web.py"},
        {"part": "run.sh, the launch, the chat bridges and the rest", "take": ""},
    ],
    "pages": [
        {"part": "the pages' integration tests", "take": "web/tests/e2e/integration"},
        # test_demo_links.py runs in Firefox and WebKit too, which tests.yml installs where it is among a part's.
        {"part": "the pages' session windows and demos", "take": "web/tests/e2e/acceptance/test_session_windows.py web/tests/e2e/acceptance/test_demo_links.py", "dist": "load"},
        {"part": "the pages' sessions and settings", "dist": "load", "take": " ".join(f"web/tests/e2e/acceptance/test_{name}.py" for name in (
            "web_sessions", "web_settings", "delete_dialog", "delete_prompt", "pr_resume"))},
        {"part": "the pages' other tests", "take": ""},
    ],
}
PAGES = ("web/tests/e2e",)  # integration/ and acceptance/ in it
ROOTS = {"core": ("drivers/orchestrator", "src/*"), "plugins": ("plugins/*", "agents/*"), "cross": ("tests", "drivers/cli")}
NAMES = ("core", "plugins", "cross", "server", "browser", "image")
NESTED = ("src", "plugins", "agents", "drivers")


# What the model check depends on (SPEC-10): spec/, the solver's pins, the model check's workflow; the
# pull request's path filter `spec` in tests.yml names the same.
SPEC = ("spec/", "pyproject.toml", "uv.lock", ".github/workflows/tests.yml")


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
    acceptance, changed, spec = {name: [] for name in NAMES}, [], []
    for path in filter(None, (p.strip() for p in paths)):
        if path.startswith(SPEC) and not spec:
            spec.append("true")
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
    return {"unit": pytest, "vitest": vitest, **{f"{name}_acceptance": acceptance[name] for name in NAMES},
            "spec": spec}


def folders(kinds, roots, root: Path = Path(".")) -> list:
    """Each `<root>/tests/<kind>` that is there, roots in order, kinds in order within each."""
    found = []
    for r in roots:
        for kind in kinds:
            f = f"{tests_of('tests' if r in ('.', '') else r.rstrip('/'))}/{kind}"
            if (root / f).is_dir():
                found.append(f)
    return found


def git(*args) -> str:
    return subprocess.run(["git", "-c", "core.quotePath=false", *args], check=True, capture_output=True, text=True).stdout.strip()


def has_commit(sha: str) -> bool:
    return subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], capture_output=True).returncode == 0


def changed(branch: str, before: str) -> list:
    """The files a push to `branch` changes (CI-06): against `before`, the branch's head before the push,
    where it is an ancestor of HEAD; else (a new branch, a force-push) every file one of the push's
    commits changes against its first parent (a root commit: all its files), the push's commits being
    those HEAD reaches and no branch head before the push does: the other branches' (origin/*) and
    `before`, fetched by its sha where the checkout lacks it (a force-push's old head)."""
    old = before.strip("0") and before
    if old and has_commit(old) and subprocess.run(["git", "merge-base", "--is-ancestor", old, "HEAD"]).returncode == 0:
        return git("diff", "--name-only", "--no-renames", old, "HEAD").splitlines()
    if old and not has_commit(old):
        fetched = subprocess.run(["git", "fetch", "-q", "--no-tags", "origin", old], capture_output=True, text=True)
        if fetched.returncode != 0 or not has_commit(old):  # more tests, never fewer
            print(f"::warning::the branch's head before the push ({old}) is out of reach: {fetched.stderr.strip()}",
                  file=sys.stderr)
    heads = [r for r in git("for-each-ref", "--format=%(refname)", "refs/remotes/origin").split()
             if r not in (f"refs/remotes/origin/{branch}", "refs/remotes/origin/HEAD")]
    if old and has_commit(old):
        heads.append(old)
    found = git("log", "--format=", "--name-only", "--no-renames", "--diff-merges=first-parent", "HEAD",
                "--not", *heads, "--").splitlines() if heads else \
        git("log", "--format=", "--name-only", "--no-renames", "--diff-merges=first-parent", "HEAD").splitlines()
    return list(dict.fromkeys(f for f in found if f.strip()))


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
        found = [f for f in acceptance if any(within(f, c) for c in comps)] if acceptance else folders(["integration", "acceptance"], comps, root)
        if "take" not in part:
            return found
        return take_share(part["take"], " ".join(p["take"] for p in PARTS["core"] if p["components"] == part["components"]), found, root)
    found = list(acceptance) or (list(PAGES) if job_ == "pages" else folders(["integration", "acceptance"], expand(ROOTS[job_], root), root))
    return take_share(part["take"], " ".join(p["take"] for p in PARTS[job_]), found, root)


def main(argv) -> int:
    if argv[:1] == ["matrix"] and len(argv) > 1 and argv[1] in PARTS:
        print(json.dumps([p for p in PARTS[argv[1]] if share(argv[1], p, argv[2:])]))
        return 0
    if argv[:1] == ["share"] and len(argv) > 2 and argv[1] in PARTS:
        part = next(p for p in PARTS[argv[1]] if p["part"] == argv[2])
        print(" ".join(share(argv[1], part, argv[3:])))
        return 0
    if argv[:1] == ["push"]:
        for name, found in push(sys.stdin).items():
            print(f"{name}={' '.join(found)}")
        return 0
    if argv[:1] == ["folders"] and "--" in argv:
        split = argv.index("--")
        print(" ".join(folders(argv[1:split], argv[split + 1:])))
        return 0
    if argv[:1] == ["changed"] and len(argv) == 3:
        print("\n".join(changed(*argv[1:])))
        return 0
    if argv[:1] == ["units"]:
        pytest, vitest = unit_folders(every_component(Path(".")), Path("."))
        print(f"unit={' '.join(pytest)}\nvitest={' '.join(vitest)}")
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
