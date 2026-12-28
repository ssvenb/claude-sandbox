"""Acceptance tests of what a session has of its agent after a resume and after a new sign-in (web/spec/REQUIREMENTS.md: WEB-103, WEB-105 to WEB-107, WEB-132), with the real claude agent: what every agent's own tests show of one part
each (AGT-84, AGT-96, AGT-13), seen here from one session to the next."""
import json
import time
from pathlib import Path

from support.harness import load

from acceptance import sign_ins

of_claude = load("agents/claude/tests/acceptance/test_claude.py")
proxy = load("agents/claude/tests/acceptance/conftest.py").proxy
RUN, COPY = "0a1b2c", "/home/node/.claude"
API = ("anthropic", "POST", "/v1/messages")


def test_WEB_106_WEB_105_WEB_103_a_conversation_outlives_its_container_and_a_resume_carries_it_on(machine, sb):
    """WEB-106, AGS-06: what the agent wrote of its conversation in the run's home copy is there once the container is gone and as the run is resumed; WEB-105, WEB-103: resumed, the run has its branch, the same copy, and the agent is
    started on that very conversation."""
    first = machine.run("--run-id", RUN).ok()
    copy = first.bind_of(COPY)
    assert copy, f"AGT-96, WEB-106: no home copy of the run's is mounted at {COPY}: {first.binds}"
    transcript = Path(copy) / "projects/-workspace" / f"{of_claude.SESSION}.jsonl"
    transcript.parent.mkdir(parents=True, exist_ok=True)
    transcript.write_text('{"said": "before"}\n')
    again = machine.run("--resume", RUN).ok()
    assert again.bind_of(COPY) == copy and transcript.read_text() == '{"said": "before"}\n', "WEB-106: the resumed run has not the conversation of before"
    assert again.env["RUN_BRANCH"] == first.env["RUN_BRANCH"], "WEB-105: another branch"
    own = sb.home / ".claude/projects/-workspace"  # where the agent's container has the copy
    own.mkdir(parents=True, exist_ok=True)
    (own / transcript.name).write_text(transcript.read_text())
    assert of_claude.launched(sb, again.env)[1:3] == ["--resume", of_claude.SESSION], "WEB-105: the conversation is not carried on"


def test_WEB_107_a_resumed_run_without_its_conversation_starts_a_new_one_on_the_old_branch(machine, sb):
    """WEB-107: the agent never came to write its conversation: the resumed run starts a new one, on the branch of before."""
    first = machine.run("--run-id", RUN).ok()
    again = machine.run("--resume", RUN).ok()
    assert again.env["RUN_BRANCH"] == first.env["RUN_BRANCH"], "WEB-107: another branch"
    assert of_claude.launched(sb, again.env)[1:3] == ["--session-id", of_claude.SESSION], "WEB-107: no new conversation"


def test_WEB_132_every_session_on_an_agents_login_goes_on_with_the_new_one_after_a_sign_in(machine, proxy):  # noqa: F811  the fixture, by name
    """WEB-132: two sessions run on Claude's login; the user signs in again: each request of either that comes 2 s or more after goes with the new login, and neither was started again."""
    done = of_claude.login_run(machine, of_claude.login(token="first-login"))
    running = [proxy([json.loads(json.dumps(done.routes["anthropic"]))], of_claude.proxy_env(machine)) for _ in range(2)]
    for one in running:
        assert one.request(*API)[0] == 200 and of_claude.bearer(proxy) == "first-login"
    signed = sign_ins.signs_in(machine.sb.home, "claude", json.dumps(of_claude.login(token="second-login")))
    time.sleep(max(0.0, signed + 2 - time.monotonic()))
    for one in running:
        assert one.request(*API)[0] == 200 and of_claude.bearer(proxy) == "second-login", f"WEB-132: a session goes on with {of_claude.bearer(proxy)}"
