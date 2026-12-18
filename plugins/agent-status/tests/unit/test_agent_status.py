"""plugins/agent-status: its web stage, the hook that writes the agent's state to its terminal,
and notify.py, which posts it to a webhook."""
import base64
import io
import json
import os
import re
import subprocess
import sys
import threading

import pytest
from support.harness import REPO, load


def test_agent_status_hands_its_webhook_to_the_web_server(sb, viewed, hosted):
    """Its status command where the project's configuration without a role names a webhook (a
    source's part: register(api) sees no configuration); none without one."""
    notify = str(REPO / "plugins/agent-status/host/notify.py")
    sb.config({"plugins": {"agent-status": {"enabled": True}}})
    assert viewed()["on_status"] == {}  # none configured: the dot alone
    sb.config({"plugins": {"agent-status": {"enabled": True, "webhook": "https://chat.example/hook?key=k"}}})
    assert viewed()["on_status"] == {"agent-status": [notify, "https://chat.example/hook?key=k", "generic"]}
    sb.config({"plugins": {"agent-status": {"enabled": True, "webhook": "https://chat.example/h", "webhookType": "google-chat"}}})
    assert viewed()["on_status"] == {"agent-status": [notify, "https://chat.example/h", "google-chat"]}
    assert "chat.example" not in str(hosted("agent-status").spec.entries)  # the sandbox is told nothing of it


def test_agent_status_declares_its_status_command_only_with_a_webhook():
    """The source alone: its part names notify.py, the webhook and its type, or nothing."""
    plugin = load("plugins/agent-status/plugin.py")
    view = lambda **config: type("View", (), {"config": lambda self, f, d=None: config.get(f[1:], d)})()  # noqa: E731
    assert plugin.webhook(view()) == {}
    assert plugin.webhook(view(webhook="https://h")) == {"on_status": ["host/notify.py", "https://h", "generic"]}
    assert plugin.webhook(view(webhook="https://h", webhookType="google-chat"))["on_status"][2] == "google-chat"


@pytest.mark.parametrize("event, said", [
    ({"hook_event_name": "UserPromptSubmit"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "Bash"}, b"working"),
    ({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion"}, b"question"),
    ({"hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion"}, b"working"),
    ({"hook_event_name": "Notification", "notification_type": "permission_prompt"}, b"question"),
    ({"hook_event_name": "Notification", "notification_type": "idle_prompt"}, b"idle"),
    ({"hook_event_name": "Stop"}, b"idle"),
    ({"hook_event_name": "SessionStart"}, b""),
])
def test_the_agent_status_hook_writes_its_state_to_the_agents_terminal(event, said):
    """The hook finds the terminal through its parent (here, the shell holding the pty) and writes
    its marker (an iTerm2-style user var, for the terminal run.sh runs in); it never prints anything
    or fails the agent's tool call."""
    import pty
    hook = REPO / "plugins/agent-status/bin/agent-status.py"
    fd, tty = pty.openpty()
    # A shell on the pty, running the hook with pipes for stdio, as Claude Code does; started by
    # subprocess (its fork and exec in C), not pty.fork(): this process may have threads by now.
    shell = subprocess.Popen(["/bin/sh", "-c", f"echo '{json.dumps(event)}' | {hook} >/dev/null 2>&1 </dev/stdin;"
                                               " echo rc=$?"], stdin=tty, stdout=tty, stderr=tty, start_new_session=True)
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
    found = re.findall(rb"\x1b\]1337;SetUserVar=agent_status=([A-Za-z0-9+/=]*)(?:\x07|\x1b\\)", got)
    assert [base64.b64decode(f) for f in found] == ([said] if said else [])
    assert got.endswith(b"rc=0\r\n")


@pytest.mark.parametrize("kind", ["generic", "google-chat"])
def test_agent_status_posts_idle_and_question_to_its_webhook_but_not_the_boot(tmp_path, kind):
    """plugins/agent-status/host/notify.py, its status command (api.on_status): idle and question are
    posted with a link to the session's page, the boot that ends in idle and working are not;
    to Google Chat as its text alone."""
    import http.server
    got = []

    class Hook(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(204)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    hook = [str(REPO / "plugins/agent-status/host/notify.py"), f"http://127.0.0.1:{server.server_port}/", kind]
    page = "http://box:8787/chat#ab12cd34"
    try:
        for before, status in [("starting", "idle"), ("idle", "working"), ("working", "idle"), ("idle", "question")]:
            event = {"project": "/home/me/projects/demo", "run_id": "0a1b2c", "session": "ab12cd34", "url": page,
                     "status": status, "before": before}
            done = subprocess.run(hook, input=json.dumps(event), text=True, capture_output=True)
            assert (done.returncode, done.stderr) == (0, "")
    finally:
        server.shutdown()
    texts = [f"demo (0a1b2c): idle, waiting for its next task\n{page}", f"demo (0a1b2c): needs you\n{page}"]
    if kind == "google-chat":
        assert got == [{"text": t} for t in texts]
    else:
        assert got == [{"text": t, "content": t, "project": "demo", "run_id": "0a1b2c", "status": s, "url": page}
                       for t, s in zip(texts, ["idle", "question"])]


notify = load("plugins/agent-status/host/notify.py")


@pytest.mark.parametrize("event, text", [
    ({"status": "working", "before": "idle"}, None),
    ({"status": "starting"}, None),
    ({"status": "idle", "before": "starting"}, None),  # the boot
    ({"status": "idle", "before": "working", "project": "/p/demo"}, "demo: idle, waiting for its next task"),
    ({"status": "question", "run_id": "0a1b2c"}, "sandbox (0a1b2c): needs you"),  # no project: the sandbox
    ({"status": "question", "project": "/p/demo", "url": "http://box/chat"}, "demo: needs you\nhttp://box/chat"),
])
def test_notify_says_what_a_change_of_status_asks_of_you(event, text):
    body = notify.message(event, "google-chat")
    assert (body and body["text"]) == text


def test_notify_posts_nothing_for_a_change_it_does_not_tell(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["notify.py", "http://hook.invalid/"])
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"status": "working"}'))
    monkeypatch.setattr(notify.urllib.request, "urlopen", lambda *a, **k: pytest.fail("posted"))
    notify.main()


hook = load("plugins/agent-status/bin/agent-status.py")


@pytest.mark.parametrize("event, state", [
    ({"hook_event_name": "Notification", "notification_type": "elicitation_dialog"}, "question"),
    ({"hook_event_name": "Notification", "message": "Claude needs your permission to use Bash"}, "question"),
    ({"hook_event_name": "Notification", "notification_type": "auth_success", "message": "signed in"}, None),
    ({"hook_event_name": "PreToolUse", "tool_name": "ExitPlanMode"}, "question"),
    ({"hook_event_name": "SubagentStop"}, None),
])
def test_the_agent_status_hook_reads_each_event_as_a_state(event, state):
    assert hook.status(event) == state


@pytest.mark.parametrize("stdin", ['{"hook_event_name": "Stop"}', "not json"])
def test_the_agent_status_hook_without_a_terminal_or_with_a_bad_event_says_nothing(stdin):
    """No ancestor on a pty (run from a pipeline here) or an event it cannot read: never in the way."""
    done = subprocess.run([REPO / "plugins/agent-status/bin/agent-status.py"], input=stdin, text=True,
                          capture_output=True, start_new_session=True)
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")
