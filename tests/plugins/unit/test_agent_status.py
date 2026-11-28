"""plugins/agent-status: its web stage, the hook that writes the agent's state to its terminal,
and notify.py, which posts it to a webhook."""
import base64
import json
import os
import re
import subprocess
import threading

import pytest
from support.harness import REPO


def test_agent_status_hands_its_webhook_to_the_web_server(sb, described):
    notify = str(REPO / "plugins/agent-status/host/notify.py")
    assert described("agent-status").get("on_status") is None  # none configured: the dot alone
    sb.config({"plugins": {"agent-status": {"webhook": "https://chat.example/hook?key=k"}}})
    assert described("agent-status")["on_status"] == {"agent-status": [notify, "https://chat.example/hook?key=k", "generic"]}
    sb.config({"plugins": {"agent-status": {"webhook": "https://chat.example/h", "webhookType": "google-chat"}}})
    assert described("agent-status")["on_status"] == {"agent-status": [notify, "https://chat.example/h", "google-chat"]}
    assert "AGENT_STATUS" not in str(sb.plugin("agent-status").ok().env)  # the sandbox is told nothing of it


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
    pid, fd = pty.fork()
    if pid == 0:  # a shell on the pty, running the hook with pipes for stdio, as Claude Code does
        os.execv("/bin/sh", ["sh", "-c", f"echo '{json.dumps(event)}' | {hook} >/dev/null 2>&1 </dev/stdin;"
                                         " echo rc=$?"])
    got = b""
    while True:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        got += chunk
    os.waitpid(pid, 0)
    found = re.findall(rb"\x1b\]1337;SetUserVar=agent_status=([A-Za-z0-9+/=]*)(?:\x07|\x1b\\)", got)
    assert [base64.b64decode(f) for f in found] == ([said] if said else [])
    assert got.endswith(b"rc=0\r\n")


@pytest.mark.parametrize("kind", ["generic", "google-chat"])
def test_agent_status_posts_idle_and_question_to_its_webhook_but_not_the_boot(tmp_path, kind):
    """plugins/agent-status/host/notify.py, the web_on_status command: idle and question are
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
