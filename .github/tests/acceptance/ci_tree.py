"""A small repository of stand-in components (CMP-01), one or two of each kind, on which the CI's acceptance tests have
.github/ci.py and the workflows work, and what CI-53 says is built on each of them. The rules in it are this
repository's own tests/unit/test_architecture.py; its plugins, agents and drivers say by their manifests what they are
built on: `builtOn` of a plugin.json, the path of a driver (`drivers/<name>`), and `pages: true` of a driver.json."""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
RULES = "tests/unit/test_architecture.py"
PAGES = Path("web/").name  # the pages' folder
CI, EXAMPLES = ".github", "examples"
PLUGIN, TOOLS, AGENT = "plugins/a-plugin", "plugins/tools", "agents/an-agent"
TOOLS_DRIVER, PAGES_DRIVER, LINE_DRIVER = "drivers/tools-driver", "drivers/pages-driver", "drivers/line-driver"
SERVICE, OTHER, BASE = "src/services/a_service", "src/services/other", "src/services/interface"
CLIENT, PLUGIN_API, AGENT_API, DRIVER_API = (f"src/interfaces/{name}" for name in ("service", "plugin", "agent", "driver"))
COMMON, BROKER, STORAGE, PORTS = "src/common", "src/broker", "src/storage", "src/orchestration"

ON_DRIVERS = {TOOLS, PAGES}
DRIVERS = {TOOLS_DRIVER, PAGES_DRIVER, LINE_DRIVER} | ON_DRIVERS
ON_CLIENT = {PLUGIN_API, AGENT_API, DRIVER_API, PLUGIN, AGENT} | DRIVERS
ON_BASE = {SERVICE, OTHER, CLIENT} | ON_CLIENT  # and on the ports: the services' base is no service, and uses nothing of a lower layer
# What is built on each component (CI-53) and tested with it: on every one CI's own and the examples are too, which no other's change has tested (CI-05); on a service, on its shared part (CI-55).
BUILT_ON = {
    COMMON: {BROKER, STORAGE, PORTS, BASE} | ON_BASE, BROKER: {PORTS} | ON_BASE, STORAGE: {PORTS} | ON_BASE, PORTS: ON_BASE, BASE: ON_BASE,
    SERVICE: {CLIENT} | ON_CLIENT, OTHER: {CLIENT} | ON_CLIENT, CLIENT: ON_CLIENT,
    PLUGIN_API: {DRIVER_API, PLUGIN} | DRIVERS, AGENT_API: {DRIVER_API, AGENT} | DRIVERS, DRIVER_API: DRIVERS,
    TOOLS_DRIVER: {TOOLS}, PAGES_DRIVER: {PAGES}, LINE_DRIVER: set(), PLUGIN: set(), TOOLS: set(), AGENT: set(), PAGES: set(), CI: set(), EXAMPLES: set(),
}
EVERY = set(BUILT_ON)

CODE = {c: f"{c}/x.py" for c in EVERY} | {SERVICE: f"{SERVICE}/host/contract.py", OTHER: f"{OTHER}/host/contract.py",
                                         BASE: f"{BASE}/wire.py", CLIENT: f"{CLIENT}/host/client.py", PAGES: f"{PAGES}/src/App.tsx", CI: ".github/ci.py", EXAMPLES: "examples/roles/r.json"}


def files() -> dict:
    """{path: its text}: each component with a unit, an integration and an acceptance test, a spec/ and, but for CI's, a README.md of its own, and the root's."""
    made = {path: "# x\n" for path in CODE.values()}
    for c in EVERY:
        for kind in ("unit", "integration", "acceptance"):
            if c != PAGES:
                made[f"{c}/tests/{kind}/test_{kind}.py"] = "# x\n"
            elif kind != "unit":
                made[f"{c}/tests/e2e/{kind}/test_{kind}.py"] = "# x\n"
        made |= {f"{c}/spec/REQUIREMENTS.md": "# x\n", f"{c}/spec/SECURITY.md": "# x\n", f"{c}/spec/models/its/its.smt2": "; x\n"}
        if c != CI:
            made[f"{c}/README.md"] = "# x\n"
    made |= {f"{PAGES}/tests/unit/app.test.ts": "// x\n", f"{PLUGIN}/tests/unit/w.test.tsx": "// x\n", f"{PLUGIN}/tests/conftest.py": "# x\n"}
    made |= {f"{PLUGIN}/plugin.json": "{}", f"{TOOLS}/plugin.json": json.dumps({"builtOn": TOOLS_DRIVER}), f"{AGENT}/agent.json": "{}",
             f"{TOOLS_DRIVER}/driver.json": "{}", f"{LINE_DRIVER}/driver.json": "{}", f"{PAGES_DRIVER}/driver.json": json.dumps({"pages": True})}
    # The service client imports `client_uses` of one service, which imports `beneath`; `daemon` and `apart` are behind its shared part (CI-55).
    made[CODE[CLIENT]] = "from services.interface import wire\nfrom services.a_service.host.client_uses import NAMES\n"
    made |= {f"{SERVICE}/host/client_uses.py": "from services.a_service.host import beneath\n", f"{SERVICE}/host/beneath.py": "# x\n",
             f"{SERVICE}/host/daemon.py": "from services.a_service.host import apart, contract\n", f"{SERVICE}/host/apart.py": "# x\n"}
    made |= {path: "# x\n" for path in (
        "tests/acceptance/test_t.py", "tests/integration/test_i.py", "tests/real/acceptance/test_r.py", "tests/e2e/test_image.py", "tests/e2e/acceptance/test_e.py",
        "conftest.py", "tests/support/harness.py", "tests/stubs/fake.py", "spec/REQUIREMENTS.md", "spec/SECURITY.md", "spec/ARCHITECTURE.md", "spec/check.py",
        "spec/tests/test_check.py", "spec/tests/acceptance/test_coverage.py", "pyproject.toml", "uv.lock", "Dockerfile", "install.sh", "README.md",
        ".github/workflows/x.yml")}
    made |= {RULES: (REPO / RULES).read_text(), "tests/unit/test_mentions.py": "# x\n", "tests/unit/test_links.py": "# x\n",
             "spec/models/across/across.smt2": f'(sections\n  "{PLUGIN}/spec/SECURITY.md: Its keys")\n', "spec/models/root/root.smt2": '(sections\n  "SECURITY.md: Something")\n'}
    for name in ("ci.py", "auto_merge.py", "trace.py", "workflows/tests.yml"):
        made[f".github/{name}"] = (REPO / ".github" / name).read_text()
    return made


def write(root: Path) -> None:
    for path, text in files().items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)


def whose(folder: str) -> tuple[str, str]:
    """The component a folder or file of tests is of ("the root" for tests/), and its kind: unit, integration, acceptance, real or image."""
    c, _, below = folder.partition("/tests/") if not folder.startswith("tests/") else ("the root", "", folder.removeprefix("tests/"))
    first = below.split("/")[0]
    if first == "e2e":
        return (c, "image") if c == "the root" else (c, below.split("/")[1])
    return c, first


# --- GitHub's word on a workflow's runs (CI-06) -----------------------------------------------------------------------

RUNS_ASKED = "runs-asked"  # what `gh` was asked, a line each, beside it


def gh_of_runs(bin_: Path, runs, workflow: str, branch: str) -> dict:
    """A `gh` in the directory `bin_` that answers GitHub's API for the runs of `workflow` for pushes to `branch` with these, newest first: each the commit, its conclusion (None: it still runs) and, where given, False: it failed
    before it knew what to test; None for all: GitHub does not answer. Any other call fails. The environment that a step's script has for it: which repository, workflow and token it is."""
    bin_.mkdir(exist_ok=True)
    listed, said, calls = [], bin_ / "runs.json", []
    for n, (sha, ended, *chose) in enumerate(runs or (), 1):
        listed.append({"id": n, "head_sha": sha, "head_branch": branch, "event": "push", "status": "completed" if ended else "in_progress", "conclusion": ended})
        its = "failure" if chose == [False] else "success"
        (bin_ / f"jobs-{n}.json").write_text(json.dumps({"jobs": [{"name": "What changed", "conclusion": its, "steps": []}, {"name": "Tests (the rest)", "conclusion": ended, "steps": []}] if workflow == "tests.yml" else [
            {"name": "Mermaid diagrams render", "conclusion": ended, "steps": [{"name": "Set up job", "conclusion": "success"}, {"name": "Changed Markdown files with a mermaid block", "conclusion": its}]}]}))
        calls.append(f"  *repos/o/r/actions/runs/{n}/jobs*) cat '{bin_}/jobs-{n}.json' ;;\n")
    said.write_text(json.dumps({"workflow_runs": listed}))
    gh = bin_ / "gh"
    gh.write_text(f"""#!/bin/sh
echo "$*" >>'{bin_ / RUNS_ASKED}'
case "$*" in
  *repos/o/r/actions/workflows/{workflow}/runs*) {"echo 'gh: HTTP 503' >&2; exit 1" if runs is None else f"cat '{said}'"} ;;
{"".join(calls)}  *) echo "gh: unexpected call: $*" >&2; exit 1 ;;
esac
""")
    gh.chmod(0o755)
    return {"GITHUB_REPOSITORY": "o/r", "GITHUB_WORKFLOW_REF": f"o/r/.github/workflows/{workflow}@refs/heads/{branch}", "GH_TOKEN": "t"}
