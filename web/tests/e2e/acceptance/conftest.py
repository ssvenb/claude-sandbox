"""Fixtures of the pages' acceptance tests in a real browser: the dashboard (`board`) and, for the settings form, the web UI server (its
built pages) with a project group "work" of two projects and a role "coder" (`settings`), of checkouts with the stand-in plugins and agents of tests/stubs/.
What the pages show of a real plugin or agent: tests/real/acceptance/browser/. Skipped without Playwright, as web/tests/e2e is."""
import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from support.harness import load
from support.standins import AGENTS, A_PLUGIN, PLUGINS

from acceptance.checkout import TOK, handed_little, stood_in
from acceptance.entered import Kept, keep_login, served
from acceptance.services import commit, needs_services, own_block  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")
settings_page = load("web/tests/e2e/acceptance/settings_page.py")


@pytest.fixture(autouse=True)
def standins(monkeypatch):
    """The component whose tests these are: they find the stand-in plugins and agents of tests/stubs/, as its unit tests do (the root's conftest.py), and so does the dashboard (support.board)."""
    from interfaces.agent.host import agents
    from interfaces.plugin.host import plugins
    monkeypatch.setattr(plugins, "ROOT", PLUGINS)
    monkeypatch.setattr(agents, "ROOT", AGENTS)
    return settings_page.PAGES


@pytest.fixture(autouse=True)
def _ports_of_its_own(own_block):  # noqa: F811  the fixture, by name
    """Each test's machine has a block of ports of its own, before any other fixture starts a service: on one the
    tests share, a run's executor that outlives its test would come to the next test's services (JOB-05). What a
    test leaves running with its block ends with it."""


@pytest.fixture(autouse=True)
def _a_login_of_the_agents(tmp_path):
    """The agent service keeps a login of the stand-in agent's, as one does of a user who signed in: without one the dashboard, which finds the agent signed out (AGS-17), asks on every page whether to sign in; with it and no
    image on that machine, the check cannot tell whether it is good, and the dashboard asks nothing (SBX-59, WEB-250)."""
    login = tmp_path / ".an-agent/login.json"
    login.parent.mkdir(mode=0o700, exist_ok=True)
    login.write_text("{}")
    login.chmod(0o600)
    keep_login(tmp_path, "an-agent", "{}")


@pytest.fixture
def board(board):
    """web/tests/e2e/conftest.py's, what it wrote entered (acceptance/entered.py). The page asks for /api/state every 3 s to its end: an answer a test's route is still making up as
    the browser goes would be an error of the test's teardown."""
    root = board.web_json.parent  # the server's checkout
    handed_little(root)
    served(board.project.parent, {}, root)
    yield board
    board.unroute_all(behavior="ignoreErrors")


@pytest.fixture
def answering():
    """answer_in_page, for the tests: `answering(page, answers)` returns the questions asked."""
    return settings_page.answer_in_page


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except sync_api.Error:
            exe = shutil.which("chromium") or shutil.which("chromium-browser")
            if not exe:
                pytest.skip("no browser: run `python -m playwright install chromium`")
            b = p.chromium.launch(executable_path=exe)
        yield b
        b.close()


# Plugins of the tests' own, beside the stand-ins: `workbench` has a setting of each kind with a default, `leads` is a role's, with a list of roles, and a role of this machine's.
WORKBENCH = {"name": "workbench", "title": "Workbench", "description": "Has a setting of each kind.", "scope": "project", "priority": 50, "settings": [
    {"key": "size", "type": "string", "label": "Size", "default": "std-4"}, {"key": "disk", "type": "integer", "label": "Disk", "default": 50},
    {"key": "run", "type": "boolean", "label": "Run", "default": True}, {"key": "kind", "type": "enum", "label": "Kind", "choices": ["generic", "slack"], "default": "generic"},
    {"key": "command", "type": "string", "label": "Command"}]}
LEADS = {"name": "leads", "title": "Leads", "description": "Has settings of roles.", "scope": "role", "priority": 51, "settings": [
    {"key": "roles", "type": "list", "items": {"type": "role"}, "default": "all", "label": "Roles it may start"}, {"key": "runsAs", "scope": "system", "type": "role", "label": "Runs as"}]}
DRAWS = {"name": "draws", "title": "Draws", "description": "A role's, with no setting.", "scope": "role", "priority": 52, "settings": []}


@pytest.fixture
def settings(tmp_path, browser, ui_dist):
    """The page (settings_page.py), its checkout with the stand-ins and the plugins above; A_PLUGIN is on for project proj."""
    copy = stood_in(tmp_path / "checkout").with_the_pages_driver()
    Path(f"{copy.root}.commit").write_text(commit() + "\n")  # beside the code, as the image has it (STK-05)
    (copy.root / settings_page.PAGES).mkdir()
    (copy.root / settings_page.PAGES / "dist").symlink_to(ui_dist)
    for manifest in (WORKBENCH, LEADS, DRAWS):
        copy.plugin(manifest["name"], manifest)
    projects = {"proj": {"repo": "https://localhost/acme/widgets.git", "plugins": {A_PLUGIN: {"enabled": True}}}, "other": {"repo": "https://localhost/other/thing.git"}}
    with settings_page.opened(tmp_path, browser, copy.root, projects) as page:
        yield page


# --- runs' records (SET-82, SET-83, SET-87), as run.sh keeps them -----------------------------------

ROLES = {"coder": {"label": "Coder"}, "reviewer": {"label": "Reviewer"},
         "lead": {"label": "Lead", "groupSettings": {"work": {"orchestrates": True}}}}


@pytest.fixture
def recorded(tmp_path, short_tmp):
    """`recorded(run_id, *args, keep=True)`: run.sh's run (the driver interface's, not the
    board's stand-in) with `args` and `--run-id run_id` (or, with `"--resume"` among `args`, that run
    resumed), on a machine of its own whose settings are the board's (project group work of projects
    proj and other, the roles of ROLES, lead orchestrating work), against the stand-in docker; then the
    record it keeps of the run (~/.local/state/claude-sandbox/runs/<RUN_ID>.json, whatever its author
    keeps in it) put on the board's machine (its HOME, tmp_path), as a run started there would have
    left it, unless `keep` is false (a run whose record this machine does not keep). The board's
    settings get the same roles, and project other once a run of it is recorded. `recorded.drop(run_id)` takes a record off the board's
    machine."""
    needs_services()
    from acceptance.services import ADDRESSES, Block, Pending, end_strays
    from support.harness import Sandbox

    # The board's: roles.json is entered with the board where it is made after this, and here where it is there already.
    board_settings = Kept(tmp_path)
    (board_settings / "roles.json").write_text(json.dumps(ROLES))
    machine = Sandbox(short_tmp)
    for name in ("RUN_ID", "RUN_DATE", "RESUME"):
        machine.env.pop(name, None)
    machine.env["TMPDIR"] = str(short_tmp)
    block = Block()  # its services' ports: the board's answer at the test's own, on a key of their own (SVC-71, SEC-97)
    machine.env[ADDRESSES] = block.value
    own = machine.home / ".config/claude-sandbox"
    (own / "groups").mkdir(parents=True)
    (own / "projects").mkdir()
    (own / "settings.json").write_text(json.dumps({"groups": ["work"], "agents": {"an-agent": {
        "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}))
    (own / "roles.json").write_text(json.dumps(ROLES))
    (own / "auth.json").write_text(json.dumps(TOK))
    (own / "auth.json").chmod(0o600)
    (own / "groups/work.json").write_text(json.dumps({"agentProfile": "p"}))
    for name in ("proj", "other"):
        (own / f"projects/{name}.json").write_text(json.dumps({"group": "work", "repo": f"https://github.com/o/{name}.git"}))
    copy = stood_in(machine.tmp / "checkout")
    services = Pending(machine)
    services.root = copy.root
    kept_here = machine.home / ".local/state/claude-sandbox/runs"
    kept_there = tmp_path / ".local/state/claude-sandbox/runs"

    started = []

    def record(run_id, *args, keep=True):
        # Project other on the board only for a test with a run of it: a second project gives the start
        # box a Project pick, whose first project (alphabetically) is then other, not proj.
        if "other" in args and not (board_settings / "projects/other.json").exists():
            (board_settings / "projects/other.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/other.git"}))
        if not started:
            services.start(wait=True)
            services.enter()
            started.append(True)
        machine.docker()
        argv = [*args] if "--resume" in args else [*args, "--run-id", run_id]
        done = subprocess.run([*copy.command, *argv], cwd=machine.cwd, env=machine._env({}), capture_output=True,
                              text=True, timeout=120, check=False)
        assert done.returncode == 0, f"run.sh {' '.join(argv)}: exit {done.returncode}\n{done.stdout}\n{done.stderr}"
        made = kept_here / f"{run_id}.json"
        assert made.is_file(), f"SET-82: run.sh {' '.join(argv)} kept no record of run {run_id} at {made}"
        if keep:
            kept_there.mkdir(parents=True, exist_ok=True)
            shutil.copy(made, kept_there / made.name)
        time.sleep(1.1)  # the next run starts a second later (SET-87: which was started last)
        return json.loads(made.read_text())

    def drop(run_id):
        (kept_there / f"{run_id}.json").unlink(missing_ok=True)

    record.drop = drop
    yield record
    services.stop()
    machine.close()
    end_strays(block.value)  # its runs' executors, say
    block.release()
