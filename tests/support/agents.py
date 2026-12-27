"""What the agents' tests share: a chat bridge run under `node` against the SDKs' stand-ins, and a models API that redirects."""
import contextlib
import http.server
import json
import os
import subprocess
import threading

import pytest
from support.harness import REPO

RS = "\x1e"


class Bridge:
    """One run of a bridge: `say` sends it a command, `until` reads its events up to one."""

    def __init__(self, agent, tmp, script, **env):
        self.log = tmp / "log"
        self.log.write_text("")
        (tmp / "script").write_text(json.dumps(script))
        (tmp / "work").mkdir(exist_ok=True)
        self.proc = subprocess.Popen(
            ["node", REPO / f"agents/{agent}/chat.mjs"], cwd=tmp / "work", text=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={"PATH": os.environ["PATH"], "HOME": str(tmp), "RUN_ID": "0a1b2c",
                 "SANDBOX_LIB": str(REPO / "src"), "AGENT_SDK_DIR": str(REPO / "tests/stubs/sdk"),
                 "CLAUDE_BIN": "/opt/claude", "COPILOT_CLI_PATH": "/opt/copilot",
                 "DSH_CLI_PATH": str(REPO / "tests/stubs/sdk/bin/dsh"),
                 "FAKE_LOG": str(self.log), "FAKE_SCRIPT": str(tmp / "script"), **env})
        self.events = []

    def say(self, **command):
        self.proc.stdin.write(json.dumps(command) + "\n")
        self.proc.stdin.flush()

    def until(self, test):
        for line in self.proc.stdout:
            assert line.startswith(RS), f"not an event: {line!r}"  # stdout is the wire, and nothing else
            self.events.append(json.loads(line[1:]))
            if test(self.events[-1]):
                return self.events[-1]
        raise AssertionError(f"it ended first:\n{self.events}\n{self.proc.stderr.read()}")

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def close(self):
        self.proc.stdin.close()
        assert self.proc.wait(10) == 0, self.proc.stderr.read()


@pytest.fixture
def bridge():
    """Bridge(agent, tmp, script, **env): agents/<agent>/chat.mjs started in tmp/work, its SDK
    (tests/stubs/sdk) answering each prompt with the messages in script."""
    return Bridge


STUB = REPO / "tests/stubs/sdk/node_modules"
WRAPPERS = {
    # canUseTool asked about ExitPlanMode for a script entry {"plan": text}, as the stand-in does for {"ask": …}
    "@anthropic-ai/claude-agent-sdk": f"""
import {{ query as base }} from '{STUB}/@anthropic-ai/claude-agent-sdk/sdk.mjs';
export {{ getSessionMessages, deleteSession }} from '{STUB}/@anthropic-ai/claude-agent-sdk/sdk.mjs';
export function query(args) {{
  const q = base(args);
  async function* run() {{
    for await (const m of q) {{
      if (m.plan === undefined) {{ yield m; continue; }}
      const decided = await args.options.canUseTool('ExitPlanMode', {{ plan: m.plan }}, {{ signal: new AbortController().signal }});
      yield {{ type: 'user', parent_tool_use_id: null,
               message: {{ content: [{{ type: 'tool_result', tool_use_id: 'plan', content: JSON.stringify(decided) }}] }} }};
    }}
  }}
  return Object.assign(run(), q);
}}
""",
    # onExitPlanModeRequest asked for a script entry {"ask": {"plan": request}}, its answer reported as an ask's;
    # a slash command answers what $FAKE_COMMANDS says for its name
    "@github/copilot-sdk": f"""
import {{ CopilotClient as Base }} from '{STUB}/@github/copilot-sdk/index.mjs';
export {{ approveAll, RuntimeConnection }} from '{STUB}/@github/copilot-sdk/index.mjs';
export class CopilotClient extends Base {{
  async createSession(config) {{
    const onUserInputRequest = r => r.plan ? config.onExitPlanModeRequest(r.plan) : config.onUserInputRequest(r);
    const session = await super.createSession({{ ...config, onUserInputRequest }});
    const invoke = session.rpc.commands.invoke;
    session.rpc.commands.invoke = async r => JSON.parse(process.env.FAKE_COMMANDS || '{{}}')[r.name] ?? invoke(r);
    return session;
  }}
}}
""",
}


@pytest.fixture
def wrapped_sdk(tmp_path):
    """An AGENT_SDK_DIR whose SDKs are the stand-ins with a little more they can be made to say."""
    root = tmp_path / "sdk"
    for name, code in WRAPPERS.items():
        pkg = root / "node_modules" / name
        pkg.mkdir(parents=True)
        (pkg / "package.json").write_text(json.dumps({"name": name, "type": "module", "exports": {".": "./index.mjs"}}))
        (pkg / "index.mjs").write_text(code)
    return str(root)


@contextlib.contextmanager
def redirecting():
    """A server that answers 302 to a second one, and what each was asked: (first's URL, asked)."""
    asked = {"first": [], "second": []}

    def handler(name, answer):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                asked[name].append((self.path, {k.lower(): v for k, v in self.headers.items()}))
                answer(self)

            def log_message(self, *args):
                pass
        return H

    def ok(h):
        h.send_response(200)
        h.send_header("Content-Type", "application/json")
        h.end_headers()
        h.wfile.write(b'{"data": [{"id": "elsewhere"}]}')

    second = http.server.HTTPServer(("127.0.0.1", 0), handler("second", ok))

    def moved(h):
        h.send_response(302)
        h.send_header("Location", f"http://127.0.0.1:{second.server_port}/models")
        h.end_headers()

    first = http.server.HTTPServer(("127.0.0.1", 0), handler("first", moved))
    for server in (first, second):
        threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{first.server_port}", asked
    finally:
        for server in (first, second):
            server.shutdown()
            server.server_close()


def auth_file(sb, entries):
    """In a settings directory of its own, beside HOME: nothing in it is read for an agent (USR-04)."""
    path = sb.tmp / "settings/auth.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(entries))
    path.chmod(0o600)
    return path
