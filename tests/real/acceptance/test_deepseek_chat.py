"""Acceptance tests: REQUIREMENTS.md › Web UI › Session chat and › Session lifecycle as the deepseek agent's
chat bridge meets them (WEB-80, WEB-103, WEB-105), through its wire (chat.mjs's events, what the page's
composer and chat draw: src/services/sandbox/container/chat-wire.mjs) with DeepSeek Harness's ACP agent
stood in for: the SDK's stand-in (agents/deepseek/tests/sdk, as it is) under a wrapper of this file's that has
it say what dsh's ACP agent says besides: its slash commands and skills (`available_commands_update`).
"""
import json
import shutil
import threading

import pytest
from support.harness import REPO

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
STUB = REPO / "agents/deepseek/tests/sdk/node_modules/@agentclientprotocol/sdk/index.mjs"
COMMANDS = [  # dsh's own slash commands and skills, as its ACP agent lists them
    {"name": "compact", "description": "Compact the conversation"},
    {"name": "review", "description": "Review the changes", "input": {"hint": "what to review"}},
    {"name": "release-notes", "description": "Skill: write the release notes"},
]
# The stand-in, and after a session is opened (new, resumed or loaded) the commands it offers, as
# ACP's agent sends them: a session update of its own.
WRAPPER = f"""
import * as base from '{STUB}';
export * from '{STUB}';
const COMMANDS = {json.dumps(COMMANDS)};
export class ClientSideConnection extends base.ClientSideConnection {{
  announce(sessionId) {{
    setTimeout(() => this.client.sessionUpdate({{ sessionId, update: {{
      sessionUpdate: 'available_commands_update', availableCommands: COMMANDS }} }}), 50);
  }}
  async newSession(p) {{ const r = await super.newSession(p); this.announce(r.sessionId); return r; }}
  async resumeSession(p) {{ const r = await super.resumeSession(p); this.announce(p.sessionId); return r; }}
}}
"""


@pytest.fixture
def sdk(tmp_path):
    """An AGENT_SDK_DIR whose ACP SDK is the stand-in that also lists dsh's commands."""
    pkg = tmp_path / "sdk/node_modules/@agentclientprotocol/sdk"
    pkg.mkdir(parents=True)
    (pkg / "package.json").write_text(json.dumps({"name": "@agentclientprotocol/sdk", "type": "module",
                                                  "exports": {".": "./index.mjs"}}))
    (pkg / "index.mjs").write_text(WRAPPER)
    return str(tmp_path / "sdk")


def started(bridge, tmp_path, name="bridge", within=15, **env):
    work = tmp_path / name
    work.mkdir(exist_ok=True)
    b = bridge("deepseek", work, [], **env)
    threading.Timer(within, lambda: b.proc.poll() is None and b.proc.kill()).start()  # no wait for ever
    return b


@needs_node
def test_WEB_80_the_composer_is_offered_dshs_own_slash_commands_and_skills(bridge, tmp_path, sdk):
    """WEB-80: DeepSeek Harness lists its slash commands and skills (ACP's available_commands_update):
    the chat bridge hands them to the composer (`ready`'s commands: name, description, hint), as the
    other agents' bridges do."""
    b = started(bridge, tmp_path, AGENT_SDK_DIR=sdk)
    try:
        offered = b.until(lambda e: e["type"] == "ready" and e.get("commands"))["commands"]
    except AssertionError:  # it was stopped after 15 s, the commands never handed over
        offered = [c for e in b.events if e["type"] == "ready" for c in e.get("commands", [])]
    finally:
        b.proc.kill()
    by_name = {c["name"]: c for c in offered}
    assert set(by_name) >= {"compact", "review", "release-notes"}, offered
    assert by_name["review"]["description"] == "Review the changes" and by_name["review"]["hint"] == "what to review"


@needs_node
def test_WEB_103_WEB_105_a_resumed_run_carries_on_its_own_conversation(bridge, tmp_path):
    """WEB-103, WEB-105 (with AGT-62's per-run ~/.dsh, the home kept on the host): the run's first
    start opens a conversation; resumed (RESUME=1, the same run's home), the bridge carries on that
    conversation, not a new one."""
    home = tmp_path / "dsh-home"
    first = started(bridge, tmp_path, "first", DSH_HOME=str(home))
    first.until(lambda e: e["type"] == "status" and e["state"] == "idle")
    first.close()
    opened = [c["newSession"] for c in first.calls() if "newSession" in c]
    assert len(opened) == 1
    again = started(bridge, tmp_path, "again", DSH_HOME=str(home), RESUME="1", FAKE_RESUMABLE="1")
    again.until(lambda e: e["type"] == "status" and e["state"] == "idle")
    again.close()
    calls = again.calls()
    assert [c["resumeSession"]["sessionId"] for c in calls if "resumeSession" in c] == ["session-1"], calls
    assert not [c for c in calls if "newSession" in c], "the resumed run started a new conversation"
