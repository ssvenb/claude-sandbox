"""Acceptance tests of REQUIREMENTS.md's Plugins › agent-status (AST-02, AST-03, AST-04, AST-06): its
hook (bin/agent-status.py, which settings.json gives Claude Code for its events) run as Claude Code
runs it, with pipes for stdio under a shell that holds a terminal (a pty of the test's), and what it
writes to that terminal; its status command, as the project's view (the polling service's jobs)
declares it and the web server runs it on each change of a session's status, posting to a webhook
of the test's own."""
import base64
import http.server
import json
import os
import pty
import re
import subprocess
import threading

import pytest
from support.harness import REPO

HOOK = REPO / "plugins/agent-status/bin/agent-status.py"
MARK = re.compile(rb"\x1b\]1337;SetUserVar=agent_status=([A-Za-z0-9+/=]*)\x07")


def on_terminal(event) -> tuple[list[bytes], bytes]:
    """The hook run with `event` by a shell on a terminal (the pty), its stdio pipes as Claude Code
    has them: the statuses the terminal got, and all it got."""
    fd, tty = pty.openpty()
    # Started by subprocess (its fork and exec in C), not pty.fork(): this process may have threads
    # by now (the webhook's server), where a fork in Python warns of deadlocks.
    shell = subprocess.Popen(["/bin/sh", "-c", f"printf '%s' '{json.dumps(event)}' | {HOOK} 2>&1 | cat >/dev/null; echo rc=$?"],
                             stdin=tty, stdout=tty, stderr=tty, start_new_session=True)
    os.close(tty)
    got = b""
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        got += chunk
    os.close(fd)
    shell.wait()
    return [base64.b64decode(m) for m in MARK.findall(got)], got


def test_AST_02_the_hook_is_claude_codes_for_each_event_it_tells():
    """AST-02: Claude Code runs the hook on a prompt, before and after each tool, on a notification
    and when the agent stops (the plugin's settings.json)."""
    hooks = json.loads((REPO / "plugins/agent-status/settings.json").read_text())["hooks"]
    for event in ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop"):
        commands = [h["command"] for entry in hooks[event] for h in entry["hooks"]]
        assert "/opt/plugins/agent-status/bin/agent-status.py" in commands, event


@pytest.mark.parametrize("event, status", [
    ({"hook_event_name": "UserPromptSubmit", "prompt": "go"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"}, b"question"),
    ({"hook_event_name": "PreToolUse", "tool_name": "ExitPlanMode"}, b"question"),
    ({"hook_event_name": "Notification", "notification_type": "permission_prompt",
      "message": "Claude needs your permission to use Bash"}, b"question"),
    ({"hook_event_name": "Stop"}, b"idle"),
])
def test_AST_02_the_terminal_gets_the_agents_status_as_its_user_variable(event, status):
    """AST-02: working once a prompt or a tool call other than a question starts; question while a
    question or a permission prompt waits; idle once the agent stops: as the iTerm2/WezTerm user
    variable agent_status, on the terminal the agent runs in."""
    statuses, _ = on_terminal(event)
    assert statuses == [status]


def test_AST_06_with_no_terminal_it_prints_nothing_and_disturbs_nothing():
    """AST-06: no terminal anywhere above the hook: it prints nothing and exits 0."""
    done = subprocess.run([HOOK], input='{"hook_event_name": "Stop"}', text=True, capture_output=True,
                          start_new_session=True)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def test_AST_06_a_failed_write_prints_nothing_and_disturbs_nothing(tmp_path):
    """AST-06: the terminal it finds can no longer be written (its pty gone): nothing printed, exit 0."""
    master, slave = pty.openpty()
    go = tmp_path / "go"
    os.mkfifo(go)
    # A shell on the pty, which waits until the pty is gone, then runs the hook with pipes.
    shell = subprocess.Popen(["sh", "-c", f"read x <{go}; printf '%s' '{{\"hook_event_name\": \"Stop\"}}' | {HOOK} 2>{tmp_path}/err >{tmp_path}/out; echo $? >{tmp_path}/rc"],
                             stdin=subprocess.DEVNULL, stdout=slave, stderr=subprocess.DEVNULL, start_new_session=True)
    os.close(slave)
    os.close(master)  # the terminal goes away
    with open(go, "w") as f:
        f.write("\n")
    shell.wait(10)
    assert (tmp_path / "rc").read_text().strip() == "0"
    assert (tmp_path / "out").read_text() == "" and (tmp_path / "err").read_text() == ""


# --- AST-03, AST-04 --------------------------------------------------------------------------------

@pytest.fixture
def webhook():
    """A webhook of the test's: its URL, and the bodies POSTed to it."""
    got = []

    class Hook(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.headers.get("Content-Type"), json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/hook", got
    server.shutdown()


PAGE = "http://box:8787/chat#ab12cd34"


@pytest.fixture
def statuses(sb, viewed, webhook):
    """`statuses(*changes, **settings)`: the status command the project's view declares (with
    agent-status's `settings`, its webhook the test's) run for each (before, status) change of a
    session's, as the web server runs it: what the webhook got."""
    url, got = webhook

    def run(*changes, **settings):
        sb.config({"plugins": {"agent-status": {"enabled": True, "webhook": url, **settings}}})
        argv = viewed()["on_status"]["agent-status"]
        for before, status in changes:
            event = {"project": "/home/me/projects/demo", "run_id": "0a1b2c", "session": "ab12cd34",
                     "url": PAGE, "status": status, "before": before}
            done = subprocess.run(argv, input=json.dumps(event), text=True, capture_output=True,
                                  cwd=REPO / "plugins/agent-status")
            assert done.returncode == 0, done.stderr
        return got
    return run


def test_AST_03_idle_and_a_question_are_posted_but_not_the_start_ups_idle(statuses):
    """AST-03: a session turning idle or waiting on the user's answer: a JSON POST with a link to the
    session; the idle its start-up ends in, and working, none."""
    got = statuses(("starting", "idle"), ("idle", "working"), ("working", "idle"), ("idle", "question"))
    assert [b["status"] for _, b in got] == ["idle", "question"]
    assert all(t == "application/json" for t, _ in got)
    assert all(PAGE in b["text"] for _, b in got)


def test_AST_03_no_webhook_no_status_command(sb, viewed):
    """AST-03: no webhook set: nothing to post with."""
    sb.config({"plugins": {"agent-status": {"enabled": True}}})
    assert viewed()["on_status"] == {}


def test_AST_04_the_generic_body(statuses):
    """AST-04: webhookType generic (the default): {text, content, project, run_id, status, url}, its
    status idle or question, its text and content naming the project, the RUN_ID and the status,
    with the link."""
    got = statuses(("working", "idle"), ("idle", "question"))
    assert [sorted(b) for _, b in got] == [sorted(["text", "content", "project", "run_id", "status", "url"])] * 2
    for (_, b), status in zip(got, ["idle", "question"]):
        assert (b["project"], b["run_id"], b["status"], b["url"]) == ("demo", "0a1b2c", status, PAGE)
        assert b["text"] == b["content"]
        assert "demo" in b["text"] and "0a1b2c" in b["text"] and PAGE in b["text"]
    assert "idle" in got[0][1]["text"]
    assert "needs you" in got[1][1]["text"]  # the question, as the plugin words it
