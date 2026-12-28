"""What the agents' chat bridges (agents/<name>/chat.mjs) do alike, each run for real, under `node`, against the stand-in for its SDK (tests/sdk beside its other tests)."""
import shutil

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def of(events, kind):
    return [e for e in events if e["type"] == kind]

PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="  # one pixel


def test_images_pasted_into_a_prompt_reach_each_agent_as_its_sdk_takes_them(tmp_path, bridge):
    picture = {"type": "image/png", "data": PNG}
    turn = [{"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0, "duration_ms": 1, "result": ""}]
    b = bridge("claude", tmp_path, turn)
    b.until(lambda e: e["type"] == "ready")
    b.say(type="prompt", text="what is this?", images=[picture])
    b.until(lambda e: e["type"] == "turn")
    b.say(type="prompt", text="", images=[picture])
    b.until(lambda e: e["type"] == "turn" and len(of(b.events, "turn")) == 2)
    image = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG}}
    assert [c["prompt"] for c in b.calls() if "prompt" in c] == [  # no empty text
        [image, {"type": "text", "text": "what is this?"}], [image]]
    b.close()

    (tmp_path / "c").mkdir()
    c = bridge("copilot", tmp_path / "c", [])
    c.until(lambda e: e["type"] == "ready")
    c.say(type="prompt", text="what is this?", images=[picture])
    c.until(lambda e: e["type"] == "status" and e["state"] == "idle" and any("send" in x for x in c.calls()))
    assert {"send": {"prompt": "what is this?", "attachments": [
        {"type": "blob", "data": PNG, "mimeType": "image/png", "displayName": "image 1"}]}} in c.calls()
    c.close()


@pytest.mark.parametrize("agent, cli, given", [("claude", "claude", "CLAUDE_BIN"), ("copilot", "copilot", "COPILOT_CLI_PATH"),
                                              ("deepseek", "dsh", "DSH_CLI_PATH")])
def test_a_bridge_without_its_cli_says_so_and_ends(tmp_path, bridge, agent, cli, given):
    """No CLI given and none on the PATH: the page is told why the agent did not start, and the
    bridge ends with a failure, not a stack trace."""
    path = tmp_path / "bin"
    path.mkdir()
    for tool in ("node", "sh"):
        (path / tool).symlink_to(shutil.which(tool))
    b = bridge(agent, tmp_path, [], PATH=str(path), **{given: ""})
    notice = b.until(lambda e: e["type"] == "notice")
    assert notice == {"type": "notice", "level": "error", "text": f"There is no {cli} on the PATH: the agent cannot start."}
    assert b.proc.wait(10) == 1
    assert b.proc.stderr.read() == ""
