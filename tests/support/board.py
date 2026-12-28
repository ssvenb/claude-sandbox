"""The pages in a real browser: the browser (`browser`), the dashboard (`board`) and no page load waiting on Google's fonts. For the pages' own tests, which have the
stand-in plugins and agents, and for those of the real ones' pages (tests/real/pages), which have the checkout's: each has a conftest.py that takes these fixtures.
The steps the tests take on it are support/browser.py's.

The pages' index.html links a stylesheet from fonts.googleapis.com, and a page's load event waits for it; a
slow or failed request there would fail a test. Every browser context the tests open serves it from a
stand-in, an empty stylesheet: the pages fall back to their local fonts (#409)."""
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest
from interfaces.plugin.host import api, plugins
from interfaces.service.host.sandbox import Client
from support.browser import DOCKER, RUN, tool
from acceptance.services import ADDRESSES, AGENT, CREDPROXY, DATA, POLL, SANDBOX, Daemon as ServiceDaemon, data_folder, service_daemon, until
from support.records import put_beside
from support.harness import REPO, host_environment, fake_engine
from support.poll import write_whole
from support.standins import A_PLUGIN, AN_AGENT, beside, default_agent, pages_driver
from acceptance.entered import lay
from support.web import FAKE_DOCKER, STUB, UI, signed_in, switched_on, vscode_engine
from support.web_fixtures import PORT

FONTS = "https://fonts.googleapis.com/**"


def record(home, run_id, agent, **kept):
    """A run's record on the machine of HOME `home`, as run.sh keeps one (SET-82, SET-83, SET-87): `kept` over a
    run of no role and no parent."""
    put_beside(home, run_id, {"agent": agent, "profile": "", "created": "20261112", "role": "", "parent": "",
                              "started": "2026-12-01T00:00:00+00:00", **kept})


def stand_in(route):
    route.fulfill(content_type="text/css", body="")


@pytest.fixture(autouse=True)
def _no_google_fonts(monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    opened = sync_api.Browser.new_context

    def new_context(self, *args, **kwargs):
        context = opened(self, *args, **kwargs)
        context.route(FONTS, stand_in)
        return context

    monkeypatch.setattr(sync_api.Browser, "new_context", new_context)


@pytest.fixture(scope="module")
def browser():
    sync_api = pytest.importorskip("playwright.sync_api")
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


# Answers each in-page question (lib/notices) as it appears, by what __answerQuestion says of its text.
_ANSWER = """() => {
  if (window.__answering) return;
  window.__answering = true;
  const done = new WeakSet();
  const look = () => document.querySelectorAll('[role=alertdialog]').forEach(async q => {
    if (done.has(q)) return;
    done.add(q);
    const yes = await window.__answerQuestion((q.querySelector('p') || q).textContent);
    const button = typeof yes === 'string' ? [...q.querySelectorAll('button')].find(b => b.textContent === yes)
      : q.querySelector(yes ? 'button.yes' : 'button.no');
    button?.click();
  });
  new MutationObserver(look).observe(document, {childList: true, subtree: true});
  look();
}"""


class Handed:
    """A run as a plugin's host stage has it, which notes what the plugin hands a container of its own (`sibling_pass`) and takes everything else."""

    def __init__(self):
        self.files = {}

    def sibling_pass(self, helper, folder, files):
        self.files[folder] = {name: base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode() for name, data in files.items()}

    def __getattr__(self, name):
        return lambda *args, **more: None


def as_declared(root) -> dict:
    """What the plugins under `root` that a project has declare to the pages, as the polling service would say it: `plugins`, `commands`, `servers`; `lister`, the one that closes a pull
    request, else the first of the stand-ins; and besides `handed`, what their host stages hand containers of their own."""
    said = {"plugins": [], "commands": {}, "servers": {}, "lister": A_PLUGIN, "handed": {}}
    for plugin in plugins.discover(root):
        if json.loads((root / plugin.name / "plugin.json").read_text()).get("scope") == "role":
            continue
        said["plugins"].append(plugin.name)
        its = api.load(plugin, root)
        for key in ("commands", "servers"):
            said[key] |= its.declarations()[key]
        if "close-pr" in its.actions:
            said["lister"] = plugin.name
        run = Handed()
        for start in its.starts if its.server_argv else ():
            start(run)
        if run.files:
            said["handed"][plugin.name] = run.files
    return said


@pytest.fixture
def board(tmp_path, browser, ui_dist, standins):
    """The dashboard, in a page of its own.

    The server runs from a copy of its driver with the built pages (built first when
    they are missing or older than their sources: see support/web.py's build_ui), next to a stand-in run.sh
    (tests/stubs/chat_run.py): a session is a sandbox that boots and then an agent behind a chat bridge,
    whose turn depends on what it is asked ("ask", "long", …). The project's view is the polling
    service's, which the server starts as it would, with a stand-in for the driver interface's jobs
    (tests/stubs/poll_job.py): its one source answers the JSON below (what the plugins would describe,
    tested with each plugin) every second, and an action is
    logged to `actions`.
    `docker` is support.browser's DOCKER. Skipped without Playwright (pip install playwright, then
    `python -m playwright install chromium`, or a chromium on the PATH)."""
    sandbox = tmp_path / "sandbox"
    pages = sandbox / UI.name
    pages.mkdir(parents=True)  # the server and the built pages: not the app's sources or node_modules
    driver = sandbox / pages_driver().relative_to(REPO)
    shutil.copytree(pages_driver(), driver, ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(ui_dist, pages / "dist")
    for name, its in zip(("plugins", "agents"), beside(standins) if standins else (REPO / "plugins", REPO / "agents")):
        shutil.copytree(its, sandbox / name, ignore=shutil.ignore_patterns("node_modules", "tests"))
    # All the server uses of the core is the driver interface, which brings the layers below it.
    shutil.copytree(REPO / "src", sandbox / "src", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    # A run as a process of its own (runs.command()) is the stand-in, which keeps its files in the checkout.
    tool(sandbox / "src/interfaces/driver/host/__main__.py", STUB.read_text())
    # The polling service's jobs are the stand-in's, which answers from web.json beside it: the job executors' command.
    tool(sandbox / "poll_job.py", (REPO / "tests/stubs/poll_job.py").read_text())
    executor = sandbox / "src/interfaces/driver/host/executor.py"
    job = 'str(HERE / "views.py"), "job"]'
    assert job in executor.read_text()
    executor.write_text(executor.read_text().replace(job, f'{str(sandbox / "poll_job.py")!r}]'))
    tool(tmp_path / "bin/docker", DOCKER)
    tool(tmp_path / "bin/fake-docker", FAKE_DOCKER)
    agent = AN_AGENT if standins else default_agent()
    own = f"{json.loads((sandbox / 'agents' / agent / 'agent.json').read_text())['git']['branchPrefix']}/20261112-{RUN}"  # RUN's own branch (SET-78), the one it works on
    said = as_declared(sandbox / "plugins")
    handed = said.pop("handed")
    project = tmp_path / "proj"
    project.mkdir()
    checkout = tmp_path / f".agent-workspaces/proj-20261112-{RUN}"
    checkout.mkdir(parents=True)
    (tmp_path / ".config/claude-sandbox/projects").mkdir(parents=True)  # what is laid with the services that keep it (acceptance/entered.py)
    (tmp_path / ".config/claude-sandbox/projects/proj.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git", "plugins": switched_on(sandbox / "plugins")}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({
        "groups": ["work", "home"], "agents": {agent: {"profiles": [{"name": "p"}]}}}))  # the profile the records of runs made elsewhere name
    if standins:
        (tmp_path / ".config/claude-sandbox/groups").mkdir()
        (tmp_path / ".config/claude-sandbox/groups/work.json").write_text(json.dumps({"agent": agent}))
    # The runs' records, as run.sh keeps them (SET-82): RUN's, which works on its own branch (its
    # pull requests #3 and #2 are on it: no plugin ties one to a run, PLG-67); #4's fix/by-hand, none's
    # (a pull request opened by hand: Continue on this branch).
    record(tmp_path, RUN, agent, branch=own, project="proj", works_on=own)
    env = {"PATH": f"{tmp_path}/bin:{os.path.dirname(sys.executable)}:/usr/bin:/bin", "HOME": str(tmp_path),
           "SHELL": "/bin/sh", "STUB_BOOT": "0.02", "STUB_OPENS_RUN": "1", "STUB_KEEPS_NO_RECORD": "1", "STUB_DIR": str(sandbox),
           "STUB_AGENT": agent, "STUB_PLUGINS": " ".join(switched_on(sandbox / "plugins")), "STUB_HANDS": json.dumps(handed),  # what its run is
           "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker
           ADDRESSES: os.environ[ADDRESSES],  # the environment file does not say it (INST-90)
           "DOCKER_HOST": vscode_engine(tmp_path / "bin/fake-docker")}
    host_environment(tmp_path, env)
    signed_in(tmp_path)
    lay(tmp_path, tmp_path / ".config/claude-sandbox")
    # HOME's session daemon: the sandbox service's, of this checkout, as its unit has it answer (INST-142).
    daemon = service_daemon(tmp_path, SANDBOX, env, root=sandbox)
    # And the other services a run is opened on, as their units have them answer: deleting a run's last
    # session tells each that the run is gone (SVC-36), and one that does not answer is waited for 10 s
    # (SVC-08). Started side by side, waited for once the page is up (issue #510).
    services = [ServiceDaemon(tmp_path, env, name=name, root=sandbox, folder=folder).start(wait=False)
                for folder, name in (("credentials", "credentials"), (data_folder(sandbox), DATA), AGENT, CREDPROXY)]
    # HOME's polling service, as its unit has it answer (POLL-01), and beside it the stack's executor.
    polling = service_daemon(tmp_path, POLL, env, root=sandbox)
    proc = subprocess.Popen([sys.executable, driver / "main.py", PORT, "0"],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    # Items on another origin, as GitHub's are: localhost is the same server, another origin.
    elsewhere = base.replace("127.0.0.1", "localhost")
    (sandbox / "web.json").write_text(json.dumps({"notes": [], "agent": agent, **said,
        "live": [],
        "session_items": [{"run_id": RUN, "ref": "preview", "title": "The run's preview", "url": f"{elsewhere}/preview"}],
        "run_items": [
            {"ref": "#3", "title": "Agent's work", "url": f"{elsewhere}/pr/3", "branch": own, "section": "Pull requests",
             "status": "fail", "status_text": "CI: 1 of 2 checks failed",
             "on_delete": {"plugin": said["lister"], "action": "close-pr", "arg": "3", "option": "Close session and PR"}},
            {"ref": "#2", "title": "Went in", "url": f"{elsewhere}/pr/2", "branch": own,
             "note": "Merged", "status": "done", "status_text": "Merged"},
            {"ref": "#4", "title": "By hand", "url": f"{elsewhere}/pr/4", "branch": "fix/by-hand", "section": "Pull requests", "status": "ok", "status_text": "CI: 2 checks passed",
             "on_delete": {"plugin": said["lister"], "action": "close-pr", "arg": "4", "ask": "Close #4 too?"}}],
        "lists": [
        {"title": "Issues", "items": [{"ref": "#7", "title": "A bug", "url": f"{elsewhere}/issues/7",
                                       "start": {"label": "Resolve", "task": "Fix issue #7 now"}}]}]}))

    context = browser.new_context()
    page = context.new_page()
    page.asking = set()  # its requests to the server's API that are not answered yet
    page.on("request", lambda r: page.asking.add(r) if "/api/" in r.url else None)
    for over in ("requestfinished", "requestfailed"):
        page.on(over, lambda r: page.asking.discard(r))
    answers = page.answers = []  # what to say to the "Close #5 too?" questions, in turn: yes if none left
    picks = page.picks = []  # what to pick in the delete dialogs , in turn: Close Session if none left
    asked = page.asked = []

    def answer(text):
        if text.startswith("Close "):
            asked.append(text)
            return not answers or answers.pop(0)
        if text == "Delete this session?":
            return picks.pop(0) if picks else "Close Session"
        return True  # the "Stop …?" questions
    # The web UI asks in the page, not in confirm(): each question a [role=alertdialog] card, answered
    # with its .yes or .no. On this page alone: the tabs it opens answer for themselves.
    page.expose_function("__answerQuestion", answer)
    page.add_init_script(f"({_ANSWER})()")
    # Asked as it loads: before a test puts the agent's program there. The pages have the sign-ins of the checkout's own agents alone, so whether a stand-in is signed in they do not ask.
    with page.expect_response("**/sign-ins" if standins else "**/sign-in-status"):
        page.goto(base)
    page.wait_for_selector("a .num")
    for service in services:
        assert until(service.answers, 20, 0.2), f"the {service.name} service did not answer:\n{service.said()}"
    page.evaluate("document.fonts.ready")  # the web fonts are in: nothing changes its width under a test that measures
    page.actions = sandbox / "actions"
    page.web_json = sandbox / "web.json"

    def resume():
        """A session of RUN, the way the PR's Resume button starts one."""
        req = urllib.request.Request(base + "/api/sessions", json.dumps(
            {"project": "proj", "kind": "resume", "run_id": RUN}).encode(), {"Content-Type": "application/json"})
        try:
            s = json.load(urllib.request.urlopen(req))
        except urllib.error.HTTPError as e:
            raise AssertionError(f"the session did not start: {e.code} {e.read().decode()}\n{daemon.said()[-1500:] if hasattr(daemon, 'said') else ''}") from None
        page.wait_for_selector(".window")
        return s
    page.resume = resume
    # A run's record on the board's machine, made again as the fixture made it, or taken away.
    page.record = lambda run_id, **kept: record(tmp_path, run_id, agent, **{"branch": own, "project": "proj", "works_on": own, **kept})
    page.unrecord = lambda run_id: put_beside(tmp_path, run_id, None)
    page.base, page.checkout = base, checkout

    def publish(items):
        """A plugin's source publishing `items` as `live` (a demo), written in one step."""
        said = json.loads(page.web_json.read_text())
        said["live"] = items
        write_whole(page.web_json, json.dumps(said))
    page.publish = publish
    page.agent, page.own, page.lister = agent, own, said["lister"]
    page.project, page.hold, page.commands = project, sandbox / "hold", sandbox / "commands"
    yield page
    context.close()
    held = Client(env)  # not the server's list, which needs the settings, and so the stack's executor, which a test may have stopped (sign_ins.signing)
    for s in held.list():  # they would outlive the server
        held.remove(s["id"])
    for _ in range(100):  # each one's folder goes once it has ended
        if not any(tmp_path.glob(".local/state/claude-sandbox/sessions/*/meta.json")):
            break
        time.sleep(0.05)
    proc.terminate()
    proc.wait(10)
    # The session daemon outlives the server, as it should: this test's goes with the test.
    if daemon is not None:
        daemon.stop()
    polling.stop()  # and the polling service
    for service in services:  # and the other services
        service.stop()
    proc.stdout.close()
    fake_engine.stop(env["DOCKER_HOST"])
