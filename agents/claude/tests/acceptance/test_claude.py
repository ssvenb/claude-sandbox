"""Acceptance tests: REQUIREMENTS.md › Agents › claude (AGT-06, AGT-09..AGT-16, AGT-18, AGT-19, AGT-21, AGT-22, AGT-25, AGT-31, AGT-32,
AGT-84..AGT-86, AGT-90, AGT-91, AGT-94, AGT-96), and › Services › The agent service as the login of the dashboard's sign-in is refreshed and
kept (AGS-08, AGS-09, AGS-13), through the sandbox's run (the run process every driver starts), the container's stages as the boot runs them
(agent-init.sh, launch.sh), the chat bridge (chat.mjs) and the credential proxy's daemon serving the routes the run
declared (conftest.py: `proxy`).

The login is the one that the agent service keeps (machine.login(): laid there as a sign-in left it); a sign-in while a run goes on is the
dashboard's, its container played (acceptance/sign_ins.py). Anthropic's API and claude.ai's OAuth endpoint are HTTPS hosts
of the test's, behind an HTTPS proxy of its own (conftest.py: `https`).
"""
import json
import shutil
import threading
import time
from pathlib import Path

import pytest

from acceptance import entered, sign_ins
from acceptance.machine import auth_of, container_stage, provider_plugin
from acceptance.services import AGENT, ask, open_run, settings_of

SESSION = "5a4db0c0-0000-4000-8000-0000000a1b2c"  # what the run 0a1b2c's conversation is called
COPY = ".local/state/claude-sandbox/agent/homes/claude/0a1b2c"  # the run's home copy (AGS-02)
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def ms(seconds_from_now: float) -> int:
    return int((time.time() + seconds_from_now) * 1000)


def login(expires_in=3600, token="login-secret", refresh="r", **more) -> dict:
    """A login file as Claude Code's sign-in leaves one, whose access token lapses in `expires_in` seconds."""
    return {"claudeAiOauth": {"accessToken": token, "refreshToken": refresh, "expiresAt": ms(expires_in), "scopes": ["user:inference", "user:profile"], "subscriptionType": "max"}, **more}


def kept(machine) -> dict:
    """The login that the agent service keeps (AGS-08)."""
    found = entered.login_of(machine.sb.home, "claude")
    assert found is not None, "AGS-08: the agent service keeps no login of claude any more"
    return json.loads(found)


def on_the_login(machine) -> None:
    """The runs' profile names no `auth`: they are on the login, where there is one."""
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})


def mcp(machine, **setting):
    """The run's role's mcp setting for the group (AGT-17: of scope role)."""
    machine.roles = {"dev": {"groupSettings": {"work": {"agents": {"claude": {"mcp": setting}}}}}}


def proxy_env(machine, https=None) -> dict:
    """The environment a run's credential proxy has on this machine."""
    sb = machine.sb
    env = {"HOME": str(sb.home), "SANDBOX_SETTINGS_DIR": str(settings_of(sb)), "TMPDIR": sb.env["TMPDIR"]}
    return {**env, **(https.env if https else {})}


def launched(sb, env: dict, **more) -> list:
    """Claude Code's argv as the container's launch stage starts it in a terminal."""
    out = sb.tmp / "argv"
    out.unlink(missing_ok=True)
    sb.stub("fake-agent", f'printf "%s\\0" "$@" >"{out}"\n')
    container_stage(sb, {**env, "AGENT_LAUNCH_CMD": "fake-agent", **more}, "agent_run_stage launch").ok()
    return out.read_text().split("\0")[:-1]


def run_config(sb, env: dict, **more) -> dict:
    """The run's ~/.claude.json once the container's agent stage and its launch stage ran."""
    container_stage(sb, {**env, "AGENT_LAUNCH_CMD": "true", **more}, "agent_run_stage agent-init\nagent_run_stage launch").ok()
    return json.loads((sb.home / ".claude.json").read_text())


# --- AGT-06: which credential Claude Code runs with ----------------------------------------------

def bearer(proxy) -> str:
    """The credential that the last request reached Anthropic with."""
    return proxy.upstream.seen[-1]["headers"]["authorization"].removeprefix("Bearer ")


def test_agt06_with_no_auth_the_login_wins_over_a_plugins_credentials(machine):
    """AGT-06, SET-43: the profile sets no auth, the agent service keeps a login, and a plugin supplies the
    credentials too: Claude Code runs on the login (the second that applies), not the plugin's."""
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    on_the_login(machine)
    machine.login("claude")
    done = machine.run().ok()
    assert "credential" not in auth_of(done, "anthropic"), f"AGT-06: {auth_of(done, 'anthropic')}"
    assert done.env["CLAUDE_CODE_OAUTH_TOKEN"] == "proxied-on-the-host"


def test_agt06_set03_a_token_of_the_profile_wins_over_the_login(machine, proxy):
    """AGT-06, AGT-11, SET-03: the profile names a claude-token and there is a login too: the route adds the token."""
    machine.login("claude")
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200 and bearer(proxy) == "claude-secret-one"


def test_set04_sec09_a_login_in_the_users_home_is_none_of_the_sandboxs(machine, sb):
    """SET-04, USR-01: nobody has signed in on the dashboard; the user's own Claude Code has a login in ~/.claude: the run is refused, saying to sign in on the dashboard or to pick a claude-token."""
    (sb.home / ".claude").mkdir()
    (sb.home / ".claude/.credentials.json").write_text(json.dumps(login(token="of-the-home")))
    on_the_login(machine)
    done = machine.run().refused("claude-token", "dashboard")
    assert "sign in to claude" in done.refusal.lower(), done.out


# --- AGT-09, AGT-84: the launch in a terminal, and the run's conversation --------------------------

@pytest.mark.parametrize("briefing, task", [("Be careful.", "Fix the bug"), ("Be careful.", ""), ("", "Fix the bug"), ("", "")])
def test_agt09_claude_code_is_launched_as_the_requirement_spells_it(machine, sb, briefing, task):
    """AGT-09: in a terminal, `claude --dangerously-skip-permissions --session-id <session> --effort
    <effort> --model <model> [--append-system-prompt <briefing>] [<task>]`, the briefing and the task
    each only where there is one; the role's effort and model, else medium and claude-opus-5-5."""
    done = machine.run("--run-id", "0a1b2c", *(["--task", task] if task else [])).ok()
    argv = launched(sb, done.env, AGENT_PROMPT=briefing)
    assert argv == ["--dangerously-skip-permissions", "--session-id", SESSION, "--effort", "medium", "--model", "claude-opus-5-5",
                    *(["--append-system-prompt", briefing] if briefing else []), *([task] if task else [])], argv


def test_agt09_the_roles_effort_and_model_are_launched(machine, sb):
    """AGT-09 (SET-59, SET-60, SET-77): the role's effort and model for the group, as written, are what
    Claude Code starts with."""
    machine.roles = {"dev": {"groupSettings": {"work": {"model": "claude-sonnet-5-5", "effort": "high"}}}}
    done = machine.run("--run-id", "0a1b2c").ok()
    argv = launched(sb, done.env)
    assert argv[3:7] == ["--effort", "high", "--model", "claude-sonnet-5-5"]


def test_agt84_the_session_id_is_derived_from_the_run_id_alone(machine, sb):
    """AGT-84: two runs get two ids; the same RUN_ID the same id, whatever else differs (the task,
    the model)."""
    ids = []
    for run_id, task in (("0a1b2c", "one"), ("0a1b2c", "two"), ("ffffff", "one")):
        done = machine.run("--run-id", run_id, "--task", task).ok()
        argv = launched(sb, done.env)
        ids.append(argv[argv.index("--session-id") + 1])
    assert ids[0] == ids[1] != ids[2]


def test_agt84_a_resumed_run_with_its_transcript_carries_on_its_conversation_in_a_terminal(machine, sb):
    """AGT-84: resumed, its home copy holding the conversation's transcript: Claude Code is
    launched with --resume and the run's session id."""
    machine.run("--run-id", "0a1b2c").ok()
    done = machine.run("--resume", "0a1b2c").ok()
    transcripts = sb.home / ".claude/projects/-workspace"
    transcripts.mkdir(parents=True, exist_ok=True)
    (transcripts / f"{SESSION}.jsonl").write_text("{}\n")
    argv = launched(sb, done.env)
    assert argv[1:3] == ["--resume", SESSION], argv


def test_agt84_a_resumed_run_without_its_transcript_starts_a_new_conversation_under_the_same_id(machine, sb):
    """AGT-84: resumed, but no transcript of it: a new conversation, under the same id."""
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c").ok()
    argv = launched(sb, done.env)
    assert argv[1:3] == ["--session-id", SESSION], argv


@needs_node
@pytest.mark.parametrize("kept", [True, False])
def test_agt84_a_chat_takes_the_same_id_and_carries_on_or_starts_anew(machine, sb, bridge, tmp_path, kept):
    """AGT-84, in a chat (--chat): the same session id as the terminal's for the run; resumed with its
    transcript it carries the conversation on, without one it starts a new one under that id."""
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c", "--chat").ok()
    assert launched(sb, done.env, AGENT_UI="")[2] == SESSION  # the terminal's, for the same run
    work = tmp_path / "bridge"
    work.mkdir()
    if kept:
        transcripts = work / ".claude/projects" / str(work / "work").replace("/", "-").replace("_", "-").replace(".", "-")
        transcripts.mkdir(parents=True)
        (transcripts / f"{SESSION}.jsonl").write_text("{}\n")
    b = bridge("claude", work, [], RESUME="1")
    try:
        b.until(lambda e: e["type"] == "ready")
        options = next(c["options"] for c in b.calls() if "options" in c)
    finally:
        b.proc.kill()
    if kept:
        assert options.get("resume") == SESSION and "sessionId" not in options, options
    else:
        assert options.get("sessionId") == SESSION and not options.get("resume"), options


# --- AGT-10, AGT-11, AGT-14, AGT-15: the anthropic route -------------------------------------------

@pytest.mark.parametrize("credential", ["token", "login"])
def test_agt10_agt14_the_anthropic_route_allows_the_api_alone_and_the_container_gets_the_placeholder(machine, credential):
    """AGT-10, AGT-14: on a claude-token or the login, an `anthropic` route to Anthropic's API allowing
    only /v1/messages and /v1/models, with GET and POST; the container gets ANTHROPIC_BASE_URL and the
    placeholder token."""
    if credential == "login":
        on_the_login(machine)
        machine.login("claude")
    done = machine.run().ok()
    route = done.routes["anthropic"]
    assert route["upstream"] == "https://api.anthropic.com"
    assert sorted(route["allowPaths"]) == ["/v1/messages", "/v1/models"]
    assert sorted(route["allowMethods"]) == ["GET", "POST"]
    assert (done.env["ANTHROPIC_BASE_URL"], done.env["CLAUDE_CODE_OAUTH_TOKEN"]) == ("http://127.0.0.1:47920", "proxied-on-the-host")


def test_agt10_the_route_lets_nothing_else_through(machine, proxy):
    """AGT-10: through the credential proxy, a path or a method other than those is refused, and never
    reaches Anthropic."""
    done = machine.run().ok()
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
    assert p.request("anthropic", "GET", "/v1/models")[0] == 200
    for method, path in (("POST", "/v1/files"), ("GET", "/api/oauth/profile"), ("DELETE", "/v1/messages"),
                         ("POST", "/v1/messages/../organizations")):
        assert p.request("anthropic", method, path)[0] == 403, (method, path)
    assert len(proxy.upstream.seen) == 2


def test_agt11_set43_sec09_with_no_auth_the_login_is_added_on_the_way_and_enters_no_container(machine, proxy):
    """AGT-11, SET-43: no auth: the route adds the login that the agent service keeps; SEC-09: nothing of it is in what Docker is asked for, nor in the run's home copy."""
    on_the_login(machine)
    machine.login("claude", login(token="the-access", refresh="the-refresh"))
    done = machine.run("--run-id", "0a1b2c").ok()
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200 and bearer(proxy) == "the-access"
    copy = machine.sb.home / COPY
    files = [f for f in done.while_running(copy).rglob("*") if f.is_file()] if done.while_running(copy).exists() else []
    for secret in ("the-access", "the-refresh"):
        assert secret not in json.dumps(done.calls), "SEC-09: the login is in what Docker was asked for"
        assert not [f for f in files if secret.encode() in f.read_bytes()], "SEC-09: the login is in the run's home copy"


def test_agt06_agt15_with_no_auth_and_no_login_a_plugins_credentials_are_used_with_no_route_nor_placeholder_of_the_agents(machine):
    """AGT-06, SET-70: no auth, no login kept, a plugin supplies the credentials: the run starts on them;
    AGT-15: no anthropic route, neither ANTHROPIC_BASE_URL nor CLAUDE_CODE_OAUTH_TOKEN from the claude agent."""
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    done = machine.run().ok()
    assert "anthropic" not in done.routes and done.creates
    assert "ANTHROPIC_BASE_URL" not in done.env and "CLAUDE_CODE_OAUTH_TOKEN" not in done.env


# --- AGT-85: a login that is none ------------------------------------------------------------------

@pytest.mark.parametrize("credentials", [{}, {"claudeAiOauth": {"accessToken": "a"}}, {"claudeAiOauth": {"refreshToken": "r"}}, "no json"],
                         ids=["empty", "no refresh token", "no access token", "no JSON"])
def test_agt85_on_a_login_with_none_in_it_the_start_stops(machine, credentials):
    """AGT-85: Claude Code is to run on the login, and the one that is kept has no claudeAiOauth with an access and a refresh token: the start stops, saying to
    sign in to Claude on the dashboard or to pick a claude-token."""
    machine.login("claude", credentials)
    on_the_login(machine)
    done = machine.run().refused("claude-token", "dashboard")
    assert "sign in to claude" in done.refusal.lower(), done.out


# --- AGT-12, AGT-13: the login, refreshed --------------------------------------------------------

def login_run(machine, content: dict | None = None):
    """A run on the login `content`."""
    on_the_login(machine)
    machine.login("claude", content or login())
    return machine.run().ok()


TOKEN = ("platform.claude.com", "POST", "/v1/oauth/token")
NEW = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})


def until(check, within: float = 15):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(0.1)
    return check()


@pytest.mark.parametrize("expires_in", [-60, 240])
def test_agt12_ags08_a_login_lapsed_or_lapsing_within_5_minutes_is_refreshed_and_kept(machine, proxy, https, expires_in):
    """AGT-12, AGS-08: the login's access token has lapsed (or lapses within 5 minutes): the claude
    agent's provider, a job of the credential proxy, refreshes it, the route sends the new
    one, and the agent service keeps the refreshed login, what else the login file held as it was; the next request goes with it, no other refresh sent."""
    done = login_run(machine, login(expires_in, "old-access", "old-refresh", other={"a": [1, 2]}))
    https.answer[TOKEN] = NEW
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200, p.said
    assert len(https.requests(*TOKEN[::2])) == 1, https.seen
    assert json.loads(https.requests(*TOKEN[::2])[0]["body"])["refresh_token"] == "old-refresh"
    assert bearer(proxy) == "new-access"
    assert until(lambda: kept(machine)["claudeAiOauth"]["accessToken"] == "new-access"), "AGS-08: the refreshed login is not kept"
    saved = kept(machine)
    its = saved["claudeAiOauth"]
    assert (its["accessToken"], its["refreshToken"], its["subscriptionType"], saved["other"]) == ("new-access", "new-refresh", "max", {"a": [1, 2]}), saved
    assert its["expiresAt"] > ms(28800 - 600), saved
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200 and bearer(proxy) == "new-access"
    assert len(https.requests(*TOKEN[::2])) == 1, "AGT-12: refreshed once more"


def test_agt12_every_run_goes_on_with_the_refreshed_login(machine, proxy, https):
    """AGT-12: one run's provider refreshed the login: another run's requests go with the refreshed one, and nothing is refreshed again."""
    done = login_run(machine, login(-60, "old-access", "old-refresh"))
    https.answer[TOKEN] = NEW
    for _ in range(2):
        p = proxy([json.loads(json.dumps(done.routes["anthropic"]))], proxy_env(machine, https))
        assert p.request("anthropic", "POST", "/v1/messages")[0] == 200 and bearer(proxy) == "new-access"
    assert len(https.requests(*TOKEN[::2])) == 1, https.seen


def test_agt12_a_login_good_for_more_than_5_minutes_is_not_refreshed(machine, proxy, https):
    """AGT-12 (its other side): 6 minutes left: no refresh, the token sent as it is."""
    done = login_run(machine, login(360, "still-good"))
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
    assert not https.requests("platform.claude.com")
    assert bearer(proxy) == "still-good"


class Asking(threading.Thread):
    """A request of a run's container on its route: `.status`, once it is answered."""

    def __init__(self, p, route: str = "anthropic", path: str = "/v1/messages"):
        super().__init__(daemon=True)
        self.p, self.route, self.path, self.status = p, route, path, None
        self.start()

    def run(self):
        try:
            self.status = self.p.request(self.route, "POST", self.path)[0]
        except OSError as e:
            self.status = f"no answer: {e}"


def test_ags13_two_runs_that_find_one_login_lapsed_refresh_it_once_and_both_go_on_with_it(machine, https, proxy):
    """AGS-13 (AGT-12): the login has lapsed as two runs' requests need it at the same moment: the first provider's refresh is held back while the second is at it too; one refresh
    is sent, both requests go on with the new token well before a provider's 30 s (CPX-04), and it is kept."""
    done = login_run(machine, login(-60, "old-access", "old-refresh"))
    https.answer[TOKEN] = NEW
    runs = [proxy([done.routes["anthropic"]], proxy_env(machine, https)) for _ in range(2)]
    https.hold.clear()
    asking = [Asking(p) for p in runs]
    until(lambda: len(https.seen) > 1, 6)  # the second, did it not wait for the first, would have asked by then
    released = time.monotonic()
    https.hold.set()
    for a in asking:
        a.join(60)
    took = time.monotonic() - released
    assert [a.status for a in asking] == [200, 200], [a.status for a in asking]
    assert len(https.requests(*TOKEN[::2])) == 1, f"AGS-13: refreshed {len(https.requests(*TOKEN[::2]))} times"
    assert [s["headers"]["authorization"] for s in proxy.upstream.seen] == ["Bearer new-access"] * 2, proxy.upstream.seen
    assert took < 20, f"AGS-13: answered only {took:.1f} s after the refresh could go on"
    assert kept(machine)["claudeAiOauth"]["refreshToken"] == "new-refresh"


def test_ags13_a_login_refreshed_while_the_provider_waited_for_the_lock_is_taken_as_it_is(machine, proxy, https):
    """AGS-13: another run's provider has the lock, refreshes the lapsed login meanwhile and lets go: the provider that waited
    goes on with that login, refreshing nothing."""
    done = login_run(machine, login(-60, "old-access", "old-refresh"))
    https.answer[TOKEN] = (200, {"access_token": "twice", "refresh_token": "spent", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    home, other = machine.sb.home, "0d1e2f-5e6f7a8b"
    assert "ok" in open_run(home, other, {"HOME": str(home), "RUN_ID": other[:6]}, AGENT[1])
    lock = sign_ins.Lock(home, f"agent:claude@{other}").got()
    asking = Asking(p)
    time.sleep(3)
    assert asking.status is None and not https.requests(*TOKEN[::2]), "AGS-13: it did not wait for the lock"
    said = sign_ins.put_login(home, f"agent:claude@{other}", json.dumps(login(token="theirs", refresh="their-refresh")))
    assert "ok" in said, f"AGS-08: {said}"
    lock.let_go()
    asking.join(60)
    assert asking.status == 200, asking.status
    assert not https.requests(*TOKEN[::2]), "AGS-13: a login already refreshed was refreshed again"
    assert bearer(proxy) == "theirs"


def test_ags09_the_login_is_refreshed_only_through_the_agent_service(machine, proxy, https, credentials_service):
    """AGS-09, AGS-13: the agent service is not running when the login is to be refreshed: with no lock to be had, the claude agent's provider spends no refresh token: the login server is not asked, and what
    is kept is as it was."""
    done = login_run(machine, login(-60, "old-access", "old-refresh"))
    before = kept(machine)
    https.answer[TOKEN] = NEW
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    credentials_service.agent.stop()
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 502 and proxy.upstream.seen == []
    assert not https.requests(*TOKEN[::2]), "AGS-13: refreshed without the lock, and the refresh token the server rotated is lost"
    assert kept(machine) == before


def test_agt13_cpx03_a_new_login_goes_with_the_requests_of_a_run_that_is_going_on(machine, proxy):
    """AGT-13, CPX-03, USR-05: a new sign-in on the dashboard while the run goes on: every request that comes 2 s or more after it carries the new login."""
    done = login_run(machine, login(token="first-login"))
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200 and bearer(proxy) == "first-login"
    signed = sign_ins.signs_in(machine.sb.home, "claude", json.dumps(login(token="second-login")))
    time.sleep(max(0.0, signed + 2 - time.monotonic()))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
    assert bearer(proxy) == "second-login", f"AGT-13: 2 s after the sign-in its requests carry {bearer(proxy)}"


def test_agt11_cpx03_a_changed_claude_token_goes_with_the_next_request_of_a_run_that_is_going_on(machine, proxy):
    """AGT-11, CPX-03: the profile's auth names a claude-token: the entry saved anew while the run goes on, the very next request goes with
    the new token, each time; the entry gone, 502, nothing relayed."""
    done = machine.run().ok()
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    file = settings_of(machine.sb) / "auth.json"
    entries = json.loads(file.read_text())
    for token in ("claude-secret-one", "changed-once", "changed-twice"):
        file.write_text(json.dumps({**entries, "tok": {"type": "claude-token", "token": token}}))
        machine.services.enter()
        assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
        assert bearer(proxy) == token, "CPX-03: the token of before the entry changed"
    relayed = len(proxy.upstream.seen)
    file.write_text(json.dumps({n: e for n, e in entries.items() if n != "tok"}))
    machine.services.enter()
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 502 and len(proxy.upstream.seen) == relayed, "relayed though the entry is gone"


# --- AGT-94, AGT-96: the run's ~/.claude --------------------------------------------------------------

def test_agt96_agt94_the_run_starts_on_a_home_copy_of_its_own_with_nothing_of_the_users_home(machine, sb):
    """AGT-96: the run's home copy, kept by the agent service, is mounted at /home/node/.claude, on a claude-token and on the login alike; AGT-94: of what the user's own ~/.claude and ~/.claude.json on the host hold, a run
    that is not resumed gets nothing."""
    mine = sb.home / ".claude"
    (mine / "projects/-workspace/memory").mkdir(parents=True)
    for name in ("settings.json", "CLAUDE.md", "projects/-workspace/memory/m.md"):
        (mine / name).write_text(json.dumps({"env": {"OF_THE_HOME": "of-the-home"}}))
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"of-the-home": {"type": "stdio", "command": "of-the-home"}}}))
    for run_id, prepare in (("0a1b2c", lambda: None), ("0a1b2d", lambda: (on_the_login(machine), machine.login("claude")))):
        prepare()
        done = machine.run("--run-id", run_id).ok()
        copy = sb.home / COPY.replace("0a1b2c", run_id)
        assert done.bind_of("/home/node/.claude") == str(copy), f"AGT-96: {done.binds}"
        there = {str(f.relative_to(done.while_running(copy))): f.read_text(errors="replace") for f in done.while_running(copy).rglob("*") if f.is_file()}
        assert not [n for n, text in there.items() if "of-the-home" in text or n == "CLAUDE.md"], f"AGT-94: {sorted(there)}"
        assert "of-the-home" not in json.dumps(done.calls), "AGT-94: in what Docker was asked for"
        assert "of-the-home" not in json.dumps(run_config(sb, done.env)["mcpServers"]), "AGT-94: a server of the user's own config"


def test_agt96_what_the_run_wrote_there_is_there_again_when_it_is_resumed(machine, sb):
    """AGT-96: the conversation and the settings that the run left in its ~/.claude are there when it is resumed."""
    machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert copy.is_dir(), f"AGT-96, AGS-02: no home copy of the run's at {copy}"
    (copy / "projects/-workspace").mkdir(parents=True, exist_ok=True)
    (copy / f"projects/-workspace/{SESSION}.jsonl").write_text("{}\n")
    (copy / "settings.json").write_text(json.dumps({"theme": "of-the-run"}))
    done = machine.run("--resume", "0a1b2c").ok()
    assert done.bind_of("/home/node/.claude") == str(copy)
    seen = done.while_running(copy)
    assert (seen / f"projects/-workspace/{SESSION}.jsonl").is_file() and json.loads((seen / "settings.json").read_text()).get("theme") == "of-the-run", sorted(seen.rglob("*"))


# --- AGT-16, AGT-18, AGT-31: what the run reaches over MCP -----------------------------------------

CONNECTORS = ("api.anthropic.com", "GET", "/v1/mcp_servers")
LISTED = {"data": [{"id": "mcpsrv_01Notion", "display_name": "Notion"}, {"id": "mcpsrv_02Linear", "display_name": "Linear"}]}
PLUGINS_MCP = {"devsrv": {"command": "dev-mcp", "args": []}}


def names(config: dict) -> list:
    return sorted(config["mcpServers"])


def test_agt16_agt31_the_run_reaches_only_the_connectors_its_mcp_setting_names(machine, sb, https):
    """AGT-16, AGT-31: of the user's connectors (Notion, Linear) the run's ~/.claude.json holds the one the role's mcp names (Notion), Playwright's, the
    plugins' servers, and no others."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Notion"])
    done = machine.run(**https.env).ok()
    assert sorted(r for r in done.routes if r != "anthropic") == ["claude-connectors"]
    config = run_config(sb, done.env, AGENT_MCP_SERVERS=json.dumps(PLUGINS_MCP))
    assert names(config) == ["claude_ai_Notion", "devsrv", "playwright"]


@pytest.mark.parametrize("setting", [None, {}, {"connectors": []}], ids=["unset", "empty", "names nothing"])
def test_agt18_an_mcp_setting_naming_nothing_reaches_none_of_the_users(machine, sb, https, setting):
    """AGT-18: the mcp setting unset or naming nothing: the run reaches none of the user's connectors, only Playwright's and the plugins'; claude.ai is not even asked for the connectors."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    if setting is not None:
        mcp(machine, **setting)
    done = machine.run(**https.env).ok()
    assert sorted(done.routes) == ["anthropic"]
    assert names(run_config(sb, done.env, AGENT_MCP_SERVERS=json.dumps(PLUGINS_MCP))) == ["devsrv", "playwright"]
    assert not https.requests(*CONNECTORS[::2]), "AGT-21: listed connectors no one named"


def test_agt16_agt86_an_mcp_setting_takes_no_servers_any_more():
    """AGT-16: the setting has the one form `{"connectors": [...]}`: the manifest declares no other field of it, and no setting of the agent's names a directory of the home (AGT-94)."""
    settings = {one["key"]: one for one in json.loads((Path(__file__).resolve().parents[2] / "agent.json").read_text())["settings"]}
    assert [f["key"] for f in settings["mcp"]["fields"]] == ["connectors"], settings["mcp"]["fields"]
    assert not {"homeMount", "homeDir"} & set(settings), sorted(settings)


# --- AGT-21, AGT-22, AGT-25: claude.ai connectors -----------------------------------------------------

def test_agt21_connectors_are_listed_with_the_login_though_claude_code_runs_with_a_token(machine, https):
    """AGT-21: Claude Code runs on a claude-token; a connector named: the host
    lists the connectors with the login of the dashboard's sign-in, not the token."""
    machine.login("claude", login(token="the-login"))
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    done = machine.run(**https.env).ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}
    [listed] = https.requests(*CONNECTORS[::2])
    assert listed["headers"]["authorization"] == "Bearer the-login"


def test_agt19_the_connectors_are_suggested_with_the_login(machine, https, credentials_service):
    """AGT-19: what the settings form lists to tick (the agent service's `suggest`): the user's connectors, asked with the login of the dashboard's sign-in; and nothing of servers of the user's own."""
    credentials_service.restart(**https.env)
    machine.login("claude", login(token="the-login"))
    https.answer[CONNECTORS] = (200, LISTED)
    said = ask(machine.sb.home, "suggest", {"agent": "claude"}, name=AGENT[1])
    assert isinstance(said.get("ok"), dict) and set(said["ok"]) == {"connectors"}, f"AGT-19: {said}"
    assert "Notion" in json.dumps(said["ok"]["connectors"]) and "Linear" in json.dumps(said["ok"]["connectors"]), said
    [listed] = https.requests(*CONNECTORS[::2])
    assert listed["headers"]["authorization"] == "Bearer the-login"


def test_agt32_a_connector_there_is_not_stops_the_start_saying_which_there_are(machine, https):
    """AGT-32: the setting names a connector that the user has not: the start stops, naming it and those there are."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Jira"])
    machine.run(**https.env).refused("Jira", "Notion", "Linear")


def test_agt22_a_connector_named_without_a_login_stops_the_start(machine, https):
    """AGT-22: a connector named, and the agent service keeps no Claude login (Claude Code runs on a
    claude-token): the start stops, saying connectors need the user's Claude login, which a claude-token does not make up for."""
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    done = machine.run(**https.env).refused("login", "claude-token")
    assert "connector" in done.refusal.lower() and "dashboard" in done.refusal, done.out


def test_agt22_connectors_that_cannot_be_listed_stop_the_start_saying_why(machine, sb, https):
    """AGT-22: a connector named, and claude.ai answers the listing with an error: the start stops,
    saying the connectors could not be listed, and why."""
    machine.login("claude")
    https.answer[CONNECTORS] = (500, {"error": "down"})
    mcp(machine, connectors=["Linear"])
    done = machine.run(**https.env).refused("connectors")
    assert "500" in done.refusal or "list" in done.refusal.lower(), done.out


def test_agt25_connector_requests_go_to_claude_ais_mcp_proxy_on_the_allowed_connectors_paths_alone(machine, sb, https, proxy):
    """AGT-25: the route claude-connectors goes to https://mcp-proxy.anthropic.com with the login, and
    lets through the allowed connector's path (/v1/mcp/<id>), not another connector's."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Notion"])
    done = machine.run(**https.env).ok()
    route = done.routes["claude-connectors"]
    assert route["upstream"] == "https://mcp-proxy.anthropic.com"
    config = run_config(sb, done.env)
    headers = config["mcpServers"]["claude_ai_Notion"]["headers"]
    p = proxy([route], proxy_env(machine))
    assert p.request("claude-connectors", "POST", "/v1/mcp/mcpsrv_01Notion", headers=headers)[0] == 200
    assert p.request("claude-connectors", "POST", "/v1/mcp/mcpsrv_02Linear", headers=headers)[0] == 403
    assert p.request("claude-connectors", "GET", "/v1/organizations", headers=headers)[0] == 403
    assert [s["path"] for s in proxy.upstream.seen] == ["/v1/mcp/mcpsrv_01Notion"]
    assert proxy.upstream.seen[0]["headers"]["authorization"] == "Bearer login-secret"


# --- AGT-86: an mcp setting the sandbox cannot take --------------------------------------------------

@pytest.mark.parametrize("setting, said", [
    (["Notion"], "mcp"),
    ({"connectors": ["Notion"], "tools": ["x"]}, "connectors"),
    ({"servers": ["docs"]}, "connectors"),
    ({"connectors": "Notion"}, "connectors"),
    ({"connectors": [1]}, "connectors"),
    ({"connectors": [""]}, "connectors"),
], ids=["a list", "another key", "the servers of before", "not a list", "not names", "an empty name"])
def test_agt86_an_mcp_setting_not_of_its_form_is_taken_by_no_run(machine, https, setting, said):
    """AGT-86: the mcp setting is not an object holding only connectors, a list of names: it says what is wrong, be it as the setting is saved (USR-19), after which no run has it, or as the run starts."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    machine.roles = {"dev": {"groupSettings": {"work": {"agents": {"claude": {"mcp": setting}}}}}}
    try:
        machine.run(**https.env).refused(said)
    except entered.Refused as e:
        assert said in e.error["message"], f"AGT-86: {e.error}"


def test_agt86_two_connectors_of_the_same_name_stop_the_start_naming_it(machine, https):
    """AGT-86: two connectors, both called Notion, that the setting names by their ids would get the same name in the run's config: the start stops, naming it."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, {"data": [{"id": "mcpsrv_01Notion", "display_name": "Notion"}, {"id": "mcpsrv_03Notion", "display_name": "Notion"}]})
    mcp(machine, connectors=["mcpsrv_01Notion", "mcpsrv_03Notion"])
    machine.run(**https.env).refused("Notion")


# --- AGT-67: the chat bridge's retry ------------------------------------------------------------------

def failed_turn(error, text, info=None):
    event = [{"type": "rate_limit_event", "rate_limit_info": info}] if info else []
    return event + [{"type": "assistant", "parent_tool_use_id": None, "error": error,
                     "message": {"id": "m1", "content": [{"type": "text", "text": text}]}},
                    {"type": "result", "subtype": "success", "is_error": True, "total_cost_usd": 0, "duration_ms": 1, "result": text}]


@needs_node
@pytest.mark.parametrize("error, text, info", [
    ("server_error", "API Error: 529 Overloaded.", None),
    ("rate_limit", "API Error: 429 rate limited", {"status": "allowed_warning", "rateLimitType": "five_hour",
                                                     "resetsAt": int(time.time()) + 7200}),
    ("unknown", "API Error: something odd", None),
], ids=["overloaded", "rate-limited, not a usage limit", "unknown"])
def test_agt67_a_turn_the_api_failed_is_tried_again_2_minutes_after_it_ended(tmp_path, bridge, error, text, info):
    """AGT-67: a turn that ended early because the API failed (overloaded, rate-limited other than by a
    usage limit of the plan, unknown): the bridge sets a retry 2 minutes after the turn ended, and
    says so (the API failed, not a usage limit)."""
    b = bridge("claude", tmp_path, failed_turn(error, text, info))
    try:
        b.until(lambda e: e["type"] == "ready")
        b.say(type="prompt", text="do it")
        notice = b.until(lambda e: e["type"] == "notice" and e.get("level") == "warning")
    finally:
        b.proc.kill()
    assert notice["text"].startswith("The API failed; trying again in "), notice
    assert notice["text"].split("trying again in ")[1].split(",")[0] in ("2 min", "3 min"), notice


# --- AGT-90: the host side's User-Agent ----------------------------------------------------------------

USER_AGENT = "claude-cli/2.1.351 (external, cli)"


def test_agt90_the_login_refresh_carries_claude_codes_user_agent(machine, proxy, https):
    """AGT-90: the refresh of the login (AGT-12) is sent with User-Agent claude-cli/2.1.351 (external, cli)."""
    done = login_run(machine, login(-60))
    https.answer[TOKEN] = NEW
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    p.request("anthropic", "POST", "/v1/messages")
    [sent] = https.requests(*TOKEN[::2])
    assert sent["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {sent['headers'].get('user-agent')!r}"


def test_agt90_the_connectors_list_carries_claude_codes_user_agent(machine, sb, https):
    """AGT-90: the list of the user's claude.ai connectors (AGT-21) is asked with User-Agent
    claude-cli/2.1.351 (external, cli)."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    machine.run(**https.env).ok()
    [listed] = https.requests(*CONNECTORS[::2])
    assert listed["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {listed['headers'].get('user-agent')!r}"


def test_agt90_agt06_the_models_list_is_asked_with_the_login_and_claude_codes_user_agent(machine, https, credentials_service):
    """AGT-90: the list of the models of a project group's agent (the agent service's `models`) is asked with User-Agent
    claude-cli/2.1.351 (external, cli); AGT-06: a group whose profile names no auth, with the login of the dashboard's sign-in."""
    credentials_service.restart(**https.env)
    on_the_login(machine)
    machine.login("claude", login(token="the-login"))
    machine.write()
    https.answer[("api.anthropic.com", "GET", "/v1/models")] = (200, {"data": [{"id": "claude-x", "display_name": "X"}]})
    said = ask(machine.sb.home, "models", {"agent": "claude", "group": "work"}, name=AGENT[1])
    sent = https.requests("api.anthropic.com", "/v1/models")
    assert sent, f"the models were not asked with the login: {said}"
    assert sent[0]["headers"]["authorization"] == "Bearer the-login" and sent[0]["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {sent[0]['headers']}"
    assert said.get("ok", {}).get("models") == [{"id": "claude-x", "name": "X"}], said


# --- AGT-91, CPX-06: a login that cannot be refreshed -------------------------------------------------

def says_sign_in_again(status: int, body: bytes) -> None:
    assert status == 502, (status, body)
    error = json.loads(body).get("error", "")
    low = error.lower()
    assert "could not obtain upstream credentials" not in low, f"CPX-06: the generic message: {error!r}"
    for words in ("claude login", "could not be refreshed", "sign in to claude again", "dashboard"):
        assert words in low, f"AGT-91: {words!r} not in {error!r}"


def test_agt91_cpx06_a_refresh_that_fails_answers_502_saying_to_sign_in_to_claude_again(machine, proxy, https):
    """AGT-91, CPX-06: the lapsed login's refresh is refused: the request is answered 502, its JSON
    error saying the Claude login could not be refreshed and to sign in to Claude again on the
    dashboard; nothing is relayed, and the login that is kept is as it was."""
    done = login_run(machine, login(-60))
    before = kept(machine)
    https.answer[TOKEN] = (400, {"error": "invalid_grant"})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    says_sign_in_again(*p.request("anthropic", "POST", "/v1/messages"))
    assert proxy.upstream.seen == [] and kept(machine) == before


def test_agt91_cpx06_with_no_login_given_any_more_a_request_answers_502_saying_to_sign_in_to_claude_again(machine, proxy, https):
    """AGT-91, CPX-06: the agent service keeps no login any more as the run's request comes: 502 saying the Claude login
    could not be refreshed and to sign in to Claude again on the dashboard."""
    done = login_run(machine)
    machine.services.keep_login("claude", None)
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    says_sign_in_again(*p.request("anthropic", "POST", "/v1/messages"))
    assert proxy.upstream.seen == []
