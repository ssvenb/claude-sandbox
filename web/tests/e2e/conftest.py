"""What every page test here shares (integration/ and acceptance/): the browser (`browser`), the dashboard
(`board`) and no page load waiting on Google's fonts.

web/index.html links a stylesheet from fonts.googleapis.com, and a page's load event waits for it; a
slow or failed request there would fail a test. Every browser context the tests open serves it from a
stand-in, an empty stylesheet: the pages fall back to their local fonts (#409)."""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

import pytest
from support.browser import DOCKER, RUN, tool
from acceptance.services import ADDRESSES, AGENT, CREDPROXY, DATA, POLL, SANDBOX, Daemon as ServiceDaemon, data_folder, service_daemon, until
from support.records import put_beside
from support.harness import REPO, host_environment, fake_engine
from support.poll import write_whole
from support.web import FAKE_DOCKER, STUB, signed_in, vscode_engine

FONTS = "https://fonts.googleapis.com/**"


OWN = f"claude-code/20261112-{RUN}"  # RUN's own branch (SET-78), the one it works on


def record(home, run_id, **kept):
    """A run's record on the machine of HOME `home`, as run.sh keeps one (SET-82, SET-83, SET-87): `kept` over a
    run of no role and no parent."""
    put_beside(home, run_id, {"agent": "claude", "profile": "", "created": "20261112", "role": "", "parent": "",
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


@pytest.fixture
def board(tmp_path, browser, ui_dist):
    """The dashboard, in a page of its own.

    The server runs from a copy of drivers/web with the built pages (web/dist, built first when
    it is missing or older than its sources: see tests/support/web.py's build_ui), next to a stand-in run.sh
    (tests/stubs/chat_run.py): a session is a sandbox that boots and then an agent behind a chat bridge,
    whose turn depends on what it is asked ("ask", "long", …). The project's view is the polling
    service's, which the server starts as it would, with a stand-in for the driver interface's jobs
    (tests/stubs/poll_job.py): its one source answers the JSON below (what the plugins would describe,
    tested on their own in plugins/github/tests/unit/test_github.py) every second, and an action is
    logged to `actions`.
    `docker` is support.browser's DOCKER. Skipped without Playwright (pip install playwright, then
    `python -m playwright install chromium`, or a chromium on the PATH)."""
    sandbox = tmp_path / "sandbox"
    (sandbox / "web").mkdir(parents=True)  # the server and the built pages: not the app's sources or node_modules
    shutil.copytree(REPO / "drivers/web", sandbox / "drivers/web", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copytree(ui_dist, sandbox / "web/dist")
    shutil.copytree(REPO / "plugins", sandbox / "plugins")
    shutil.copytree(REPO / "agents", sandbox / "agents")
    # All the server uses of the core is the driver interface, which brings the layers below it.
    shutil.copytree(REPO / "src", sandbox / "src", ignore=shutil.ignore_patterns("__pycache__", "tests"))
    shutil.copy(REPO / ".claude-sandbox.example.json", sandbox)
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
    project = tmp_path / "proj"
    project.mkdir()
    checkout = tmp_path / f".agent-workspaces/proj-20261112-{RUN}"
    checkout.mkdir(parents=True)
    (tmp_path / ".config/claude-sandbox/projects").mkdir(parents=True)  # the settings directory, HOME's default (SET-31)
    (tmp_path / ".config/claude-sandbox/projects/proj.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git", "plugins": {"git-workspace": {"enabled": True}}}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({
        "groups": ["work", "home"], "agents": {"claude": {"profiles": [{"name": "p"}]}}}))  # the profile the records of runs made elsewhere name
    # The runs' records, as run.sh keeps them (SET-82): RUN's, which works on its own branch OWN (its
    # pull requests #3 and #2 are on it: no plugin ties one to a run, PLG-67); #4's fix/by-hand, none's
    # (a pull request opened by hand: Continue on this branch, WEB-316).
    record(tmp_path, RUN, branch=OWN, project="proj", works_on=OWN)
    env = {"PATH": f"{tmp_path}/bin:/usr/bin:/bin", "HOME": str(tmp_path),
           "SHELL": "/bin/sh", "STUB_BOOT": "0.02", "STUB_OPENS_RUN": "1", "STUB_KEEPS_NO_RECORD": "1", "STUB_DIR": str(sandbox),
           "CLAUDE_SANDBOX_BROKER": "",  # the stand-in docker, never a host's broker
           ADDRESSES: os.environ[ADDRESSES],  # the environment file does not say it (INST-90)
           "DOCKER_HOST": vscode_engine(tmp_path / "bin/fake-docker")}
    host_environment(tmp_path, env)
    signed_in(tmp_path)
    # HOME's session daemon: the sandbox service's, of this checkout, as its unit has it answer (INST-142).
    daemon = service_daemon(tmp_path, SANDBOX, env, root=sandbox)
    # And the other services a run is opened on, as their units have them answer: deleting a run's last
    # session tells each that the run is gone (SVC-36), and one that does not answer is waited for 10 s
    # (SVC-08). Started side by side, waited for once the page is up (issue #510).
    services = [ServiceDaemon(tmp_path, env, name=name, root=sandbox, folder=folder).start(wait=False)
                for folder, name in (("credentials", "credentials"), (data_folder(sandbox), DATA), AGENT, CREDPROXY)]
    # HOME's polling service, as its unit has it answer (POLL-01), and beside it the user's job executor.
    polling = service_daemon(tmp_path, POLL, env, root=sandbox)
    proc = subprocess.Popen([sys.executable, sandbox / "drivers/web/main.py", "--port", "0", "--projects", tmp_path / ".config/claude-sandbox/projects"],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    # Items on another origin, as GitHub's are: localhost is the same server, another origin.
    elsewhere = base.replace("127.0.0.1", "localhost")
    (sandbox / "web.json").write_text(json.dumps({"notes": [], "agent": "claude", "checkout": f"{tmp_path}/.agent-workspaces/*-{{run_id}}",
        "plugins": ["vs-code", "github", "git-workspace", "token-auth"],
        "commands": {"git-workspace": {"changes": [str(sandbox / "plugins/git-workspace/host/changes.py")],
                                       "diff": [str(sandbox / "plugins/git-workspace/host/changes.py"), "--diff", "", "{arg}"]}},
        "servers": {"vs-code": [str(sandbox / "plugins/vs-code/host/vscode.py"), str(tmp_path / ".agent-workspaces")]},
        "live": [],
        "session_items": [{"run_id": RUN, "ref": "preview", "title": "The run's preview", "url": f"{elsewhere}/preview"}],
        "run_items": [
            {"ref": "#3", "title": "Agent's work", "url": f"{elsewhere}/pr/3", "branch": OWN, "section": "Pull requests",
             "status": "fail", "status_text": "CI: 1 of 2 checks failed",
             "on_delete": {"plugin": "github", "action": "close-pr", "arg": "3", "option": "Close session and PR"}},
            {"ref": "#2", "title": "Went in", "url": f"{elsewhere}/pr/2", "branch": OWN,
             "note": "Merged", "status": "done", "status_text": "Merged"},
            {"ref": "#4", "title": "By hand", "url": f"{elsewhere}/pr/4", "branch": "fix/by-hand", "section": "Pull requests", "status": "ok", "status_text": "CI: 2 checks passed",
             "on_delete": {"plugin": "github", "action": "close-pr", "arg": "4", "ask": "Close #4 too?"}}],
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
    picks = page.picks = []  # what to pick in the delete dialogs (WEB-294), in turn: Close Session if none left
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
    with page.expect_response("**/sign-in-status"):  # asked as it loads: before a test puts a `claude` there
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
        s = json.load(urllib.request.urlopen(req))
        page.wait_for_selector(".window")
        return s
    page.resume = resume
    # A run's record on the board's machine, made again as the fixture made it, or taken away.
    page.record = lambda run_id, **kept: record(tmp_path, run_id, **{"branch": OWN, "project": "proj", "works_on": OWN, **kept})
    page.unrecord = lambda run_id: put_beside(tmp_path, run_id, None)
    page.base, page.checkout = base, checkout

    def publish(items):
        """A plugin's source publishing `items` as `live` (dev-server's demo), written in one step."""
        said = json.loads(page.web_json.read_text())
        said["live"] = items
        write_whole(page.web_json, json.dumps(said))
    page.publish = publish
    page.project, page.hold, page.commands = project, sandbox / "hold", sandbox / "commands"
    yield page
    context.close()
    for s in json.load(urllib.request.urlopen(base + "/api/state"))["sessions"]:  # they would outlive the server
        urllib.request.urlopen(urllib.request.Request(f"{base}/api/sessions/{s['id']}", method="DELETE"))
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
