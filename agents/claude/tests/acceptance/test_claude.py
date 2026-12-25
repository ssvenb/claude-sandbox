"""Acceptance tests: REQUIREMENTS.md › Agents › claude and › claude › MCP servers (AGT-06, AGT-09..AGT-16,
AGT-18, AGT-21, AGT-22, AGT-25, AGT-27, AGT-29, AGT-31, AGT-84..AGT-86), and › Services › The agent
service as the claude agent's login is refreshed and written (AGS-08, AGS-09, AGS-13), through the sandbox's run (the run
process every driver starts), the container's stages as the boot runs them (agent-init.sh,
launch.sh), the chat bridge (chat.mjs) and the credential proxy's daemon serving the routes the run
declared (conftest.py: `proxy`).

Anthropic's API, claude.ai's OAuth endpoint and an MCP server's authorization server are HTTPS hosts
of the test's, behind an HTTPS proxy of its own (conftest.py: `https`).
"""
import fcntl
import json
import os
import shutil
import stat
import threading
import time
from pathlib import Path

import pytest

from acceptance.test_agent_settings import auth_of, container_stage, provider_plugin
from acceptance.services import settings_of

SESSION = "5a4db0c0-0000-4000-8000-0000000a1b2c"  # what the run 0a1b2c's conversation is called
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def ms(seconds_from_now: float) -> int:
    return int((time.time() + seconds_from_now) * 1000)


def write_login(home: Path, expires_in=3600, token="login-secret", refresh="r", **more):
    (home / ".credentials.json").write_text(json.dumps(
        {"claudeAiOauth": {"accessToken": token, "refreshToken": refresh, "expiresAt": ms(expires_in)}, **more}))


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

def test_agt06_with_no_auth_the_login_wins_over_a_plugins_credentials(machine):
    """AGT-06: the profile sets no auth, homeMount is on with a login, and a plugin supplies the
    credentials too: Claude Code runs on the login (the second that applies), not the plugin's."""
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    home = machine.login("claude")
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "login", "credentials": str(home / ".credentials.json")}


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
    """AGT-84: resumed, its copy of ~/.claude holding the conversation's transcript: Claude Code is
    launched with --resume and the run's session id."""
    machine.login("claude")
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
        machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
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


def test_agt11_with_no_auth_the_login_is_read_from_homedir(machine, sb):
    """AGT-11: no auth, homeMount on: the route adds the login of .credentials.json in the agent's
    config directory (homeDir)."""
    home = machine.login("claude", sb.tmp / "my-claude")
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "login", "credentials": str(home / ".credentials.json")}


def test_agt06_agt15_with_no_auth_and_no_login_a_plugins_credentials_are_used_with_no_route_nor_placeholder_of_the_agents(machine):
    """AGT-06: no auth, homeMount off, a plugin supplies the credentials: the run starts on them;
    AGT-15: no anthropic route, neither ANTHROPIC_BASE_URL nor CLAUDE_CODE_OAUTH_TOKEN from the claude agent."""
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    done = machine.run().ok()
    assert "anthropic" not in done.routes and done.creates
    assert "ANTHROPIC_BASE_URL" not in done.env and "CLAUDE_CODE_OAUTH_TOKEN" not in done.env


# --- AGT-85: a login that is not there ------------------------------------------------------------

@pytest.mark.parametrize("credentials", [None, {}, {"claudeAiOauth": {"accessToken": "a"}},
                                         {"claudeAiOauth": {"refreshToken": "r"}}],
                         ids=["no file", "empty", "no refresh token", "no access token"])
def test_agt85_on_the_login_with_none_in_credentials_json_the_start_stops(machine, credentials):
    """AGT-85: Claude Code is to run on the login, and .credentials.json holds none (no claudeAiOauth
    with an access and a refresh token): the start stops, saying to sign in to Claude on this machine
    or to pick a claude-token."""
    home = machine.login("claude")
    (home / ".credentials.json").unlink()
    if credentials is not None:
        (home / ".credentials.json").write_text(json.dumps(credentials))
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    done = machine.run().refused()
    assert "claude-token" in done.out and "sign in to claude" in done.out.lower(), done.out


# --- AGT-12, AGT-13: the login on the host --------------------------------------------------------

def login_run(machine):
    machine.profiles("claude", {"name": "main", "agentVersion": "1.2.3"})
    home = machine.login("claude")
    return home, machine.run().ok()


TOKEN = ("platform.claude.com", "POST", "/v1/oauth/token")


@pytest.mark.parametrize("expires_in", [-60, 240])
def test_agt12_a_login_lapsed_or_lapsing_within_5_minutes_is_refreshed_and_written_back(machine, proxy, https, expires_in):
    """AGT-12 (AGS-08): the login's access token has lapsed (or lapses within 5 minutes): the claude
    agent's provider, a job of the credential proxy, refreshes it on the host, the route sends the new
    one, and the agent service writes it back to .credentials.json."""
    home, done = login_run(machine)
    write_login(home, expires_in=expires_in, token="old-access", refresh="old-refresh")
    https.answer[TOKEN] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200, p.said
    assert len(https.requests(*TOKEN[::2])) == 1, https.seen
    assert json.loads(https.requests(*TOKEN[::2])[0]["body"])["refresh_token"] == "old-refresh"
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer new-access"
    saved = until(lambda: (s := json.loads((home / ".credentials.json").read_text())["claudeAiOauth"])
                  ["accessToken"] == "new-access" and s)
    assert (saved["accessToken"], saved["refreshToken"]) == ("new-access", "new-refresh")


def test_agt12_a_login_good_for_more_than_5_minutes_is_not_refreshed(machine, proxy, https):
    """AGT-12 (its other side): 6 minutes left: no refresh, the token sent as it is."""
    home, done = login_run(machine)
    write_login(home, expires_in=360, token="still-good")
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
    assert not https.requests("platform.claude.com")
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer still-good"


def until(check, within: float = 15):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if found := check():
            return found
        time.sleep(0.1)
    return check()


def test_ags08_the_refreshed_login_is_written_replacing_the_file_atomically_and_keeping_its_other_keys(machine, proxy, https):
    """AGS-08 (AGT-12): the agent service writes the refreshed login into .credentials.json by
    replacing the file (a new file renamed over it: another inode), readable by the user alone, its
    other keys (another login's MCP tokens, keys of the user's Claude Code) kept as they were."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60, token="old-access", refresh="old-refresh",
                mcpOAuth={"docs|1": {"accessToken": "kept"}}, other={"a": [1, 2]})
    before = os.stat(home / ".credentials.json").st_ino
    https.answer[TOKEN] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
    file = home / ".credentials.json"
    assert until(lambda: json.loads(file.read_text())["claudeAiOauth"]["accessToken"] == "new-access"), file.read_text()
    saved = json.loads(file.read_text())
    assert saved["mcpOAuth"] == {"docs|1": {"accessToken": "kept"}} and saved["other"] == {"a": [1, 2]}, saved
    assert os.stat(file).st_ino != before, "AGS-08: the file was written in place, not replaced"
    assert stat.S_IMODE(os.stat(file).st_mode) == 0o600
    assert not [f for f in os.listdir(home) if f not in (".credentials.json",) and f.startswith(".credentials")], \
        os.listdir(home)


def test_ags08_the_login_is_written_under_a_lock_on_its_directory(machine, proxy, https):
    """AGS-08, AGS-13: while another holds the lock (flock) on the directory of .credentials.json, the provider, which
    writes under that lock, waits for it: the login is not refreshed nor written; once it is released, it is."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60, token="old-access")
    https.answer[TOKEN] = (200, {"access_token": "new-access", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    fd = os.open(home, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    result = {}
    asking = threading.Thread(target=lambda: result.update(status=p.request("anthropic", "POST", "/v1/messages")[0]))
    file = home / ".credentials.json"
    try:
        asking.start()
        time.sleep(3)
        assert json.loads(file.read_text())["claudeAiOauth"]["accessToken"] == "old-access", \
            "AGS-08: written while its directory was locked"
        assert not https.requests(*TOKEN[::2]), "AGS-13: refreshed while another held the lock"
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)
    asking.join(60)
    assert result.get("status") == 200
    assert until(lambda: json.loads(file.read_text())["claudeAiOauth"]["accessToken"] == "new-access"), file.read_text()


def flocks(directory: Path, waiting: bool) -> bool:
    """Whether a process holds a lock (flock) on `directory`, or, `waiting`, waits for one."""
    inode = f":{os.stat(directory).st_ino}"
    rows = [line.split() for line in Path("/proc/locks").read_text().splitlines()]
    return any("FLOCK" in r and r[-3].endswith(inode) and ("->" in r) == waiting for r in rows)


class Asking(threading.Thread):
    """A request of a run's container on its route: `.status`, once it is answered."""

    def __init__(self, p, route: str, path: str):
        super().__init__(daemon=True)
        self.p, self.route, self.path, self.status = p, route, path, None
        self.start()

    def run(self):
        try:
            self.status = self.p.request(self.route, "POST", self.path)[0]
        except OSError as e:
            self.status = f"no answer: {e}"


@pytest.mark.parametrize("which", ["login", "mcp"])
def test_ags13_two_runs_that_find_one_login_lapsed_refresh_it_once_and_both_go_on_with_it(machine, sb, https, proxy, which):
    """AGS-13 (AGT-12, AGT-29): the user's login, or an MCP server's token in the same file, has lapsed as two runs' requests
    need it at the same moment: the first provider's refresh is held back until the second waits for the lock; one refresh
    is sent, both requests go on with the new token well before a provider's 30 s (CPX-04), and it is in the file."""
    if which == "login":
        home, done = login_run(machine)
        write_login(home, expires_in=-60, token="old-access", refresh="old-refresh")
        route, path, endpoint = "anthropic", "/v1/messages", TOKEN
    else:
        home, done = mcp_run(machine, sb)
        https.answer[METADATA] = (200, {"issuer": "https://auth.example.com", "token_endpoint": "https://auth.example.com/token"})
        route, path, endpoint = "mcp-docs", "/mcp", MCP_TOKEN
    https.answer[endpoint] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    runs = [proxy([done.routes[route]], proxy_env(machine, https)) for _ in range(2)]
    before = len(https.seen)
    https.hold.clear()
    asking = [Asking(p, route, path) for p in runs]
    # Both at it: one waits for the other's lock, or (what must not be) both ask. One that waits otherwise is given 8 s.
    until(lambda: len(https.seen) > before and (flocks(home, waiting=True) or len(https.seen) > before + 1), 8)
    released = time.monotonic()
    https.hold.set()
    for a in asking:
        a.join(60)
    took = time.monotonic() - released
    assert [a.status for a in asking] == [200, 200], [a.status for a in asking]
    assert len(https.requests(*endpoint[::2])) == 1, f"AGS-13: refreshed {len(https.requests(*endpoint[::2]))} times"
    assert [s["headers"]["authorization"] for s in proxy.upstream.seen] == ["Bearer new-access"] * 2, proxy.upstream.seen
    assert took < 20, f"AGS-13: answered only {took:.1f} s after the refresh could go on"
    saved = json.loads((home / ".credentials.json").read_text())
    saved = saved["claudeAiOauth"] if which == "login" else saved["mcpOAuth"]["docs|1"]
    assert (saved["accessToken"], saved["refreshToken"]) == ("new-access", "new-refresh")


def test_ags13_a_login_refreshed_while_the_provider_waited_for_the_lock_is_taken_as_it_is(machine, proxy, https):
    """AGS-13: another (the user's own Claude Code, say) refreshes the lapsed login under the lock while the provider waits for
    it: the provider reads the file again and goes on with that login, refreshing nothing."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60, token="old-access", refresh="old-refresh")
    https.answer[TOKEN] = (200, {"access_token": "twice", "refresh_token": "spent", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    fd = os.open(home, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        asking = Asking(p, "anthropic", "/v1/messages")
        until(lambda: flocks(home, waiting=True), 8)
        write_login(home, token="theirs", refresh="their-refresh")
    finally:
        os.close(fd)
    asking.join(60)
    assert asking.status == 200, asking.status
    assert not https.requests(*TOKEN[::2]), "AGS-13: a login already refreshed was refreshed again"
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer theirs"


def test_ags13_the_provider_holds_the_lock_until_the_write_is_answered(machine, sb, proxy, https, credentials_service):
    """AGS-13, AGS-08: the user's executor, played by the test, takes its time over the write (its job `user-login`, which has the lock and is
    sent the refreshed login): the provider keeps its stream, and so the lock on the login file's directory, all the while; once the write is answered it lets go: the job
    is ended, and the lock is free."""
    from acceptance.services import AGENT, Carried, Executor
    home, done = login_run(machine)
    write_login(home, expires_in=-60, token="old-access", refresh="old-refresh")
    https.answer[TOKEN] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert credentials_service is not None and credentials_service.executor is not None, "no user's executor runs"
    credentials_service.executor.stop()
    users = until(lambda: (e := Executor(sb.home, AGENT[1])) and ("ok" in e.first and e or e.close()))
    assert users, "JOB-10: the user's executor that ended still counts"
    asking = Asking(p, "anthropic", "/v1/messages")
    carried = None
    try:
        while True:  # one that only reads the login, to see that it has lapsed, lets go of the lock without a write
            said = users.said(20)
            assert isinstance(said, dict), "AGS-13: the user's executor is asked for no lock of the login, or for no write under it"
            if "start" in said:
                job = said["start"]
                assert (job["kind"], job["args"]) == ("user-login", [str(home / ".credentials.json")]), f"AGS-13: {job['kind']} {job['args']}"
                carried = Carried(users, job)
            elif "end" in said:
                carried.end()
            else:
                write = said
                break
        assert "new-access" in write["say"]["line"] and "new-refresh" in write["say"]["line"], "AGS-08: not the refreshed login"
        assert users.said(1.5) is None, "AGS-13: the provider let go before the write was answered"
        assert flocks(home, waiting=False) and asking.status is None, "AGS-13: the lock was let go before the write was answered"
        carried.say(write["say"]["line"])
        assert users.said(20) == {"end": job["id"]}, "AGS-13: the provider holds its stream on once the write is answered"
        carried.end()
        assert until(lambda: not flocks(home, waiting=False)), "AGS-13: the lock is still held"
        asking.join(60)
        assert asking.status == 200 and proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer new-access"
    finally:
        if carried is not None:
            carried.end()
        users.close()
    saved = json.loads((home / ".credentials.json").read_text())["claudeAiOauth"]
    assert (saved["accessToken"], saved["refreshToken"]) == ("new-access", "new-refresh")


def test_ags09_the_claude_agent_writes_the_users_login_only_through_the_agent_service(machine, proxy, https, credentials_service):
    """AGS-09 (AGS-08, AGS-13, AGT-12): the agent service is not running when the login is to be refreshed: the claude agent's provider writes no file on the host
    itself, so .credentials.json is left as it was, and, with no lock to be had, spends no refresh token: the login server is not asked."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60, token="old-access", refresh="old-refresh")
    file = home / ".credentials.json"
    before = file.read_text()
    https.answer[TOKEN] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    assert credentials_service is not None and credentials_service.agent is not None, "no agent service runs"
    credentials_service.agent.stop()
    p.request("anthropic", "POST", "/v1/messages")
    time.sleep(2)
    assert file.read_text() == before, "AGS-09: the login was written with no agent service to write it"
    assert not https.requests(*TOKEN[::2]), "AGS-13: refreshed without the lock, and the refresh token the server rotated is lost"


def test_agt13_a_new_login_goes_with_the_requests_of_a_run_that_is_going_on(machine, proxy):
    """AGT-13, CPX-03, USR-05: a new sign-in (a new .credentials.json) while the run goes on: a request 2 s later, by when the user's executor has told of the
    change, carries the new login."""
    home, done = login_run(machine)
    p = proxy([done.routes["anthropic"]], proxy_env(machine))
    write_login(home, token="first-login")
    p.request("anthropic", "POST", "/v1/messages")
    write_login(home, token="second-login")
    changed = time.monotonic()

    def carried() -> bool:
        p.request("anthropic", "POST", "/v1/messages")
        return proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer second-login"
    assert until(carried), f"AGT-13: 15 s later its requests carry {proxy.upstream.seen[-1]['headers']['authorization']}"
    took = time.monotonic() - changed
    assert took < 2 + 3, f"USR-05: the new login goes with a request only {took:.1f} s later"  # 2 s, and a slow machine's stalls
    assert proxy.upstream.seen[0]["headers"]["authorization"] == "Bearer first-login"


def test_agt11_cpx03_a_changed_claude_token_goes_with_the_next_request_of_a_run_that_is_going_on(machine, proxy):
    """AGT-11, CPX-03, UPX-29: the profile's auth names a claude-token: the entry changed in the user's authentication file while the run goes on, the very next request goes with
    the new token, each time, though the run's plan has the one it started with; the entry gone, 502, nothing relayed."""
    done = machine.run().ok()
    file, plan = settings_of(machine.sb) / "auth.json", machine.sb.tmp / "plan"
    plan.mkdir()
    (plan / "auth.json").write_text(file.read_text())
    (plan / "auth.json").chmod(0o600)
    p = proxy([done.routes["anthropic"]], {**proxy_env(machine), "SANDBOX_SETTINGS_DIR": str(plan)})
    entries = json.loads(file.read_text())
    for token in ("claude-secret-one", "changed-once", "changed-twice"):
        file.write_text(json.dumps({**entries, "tok": {"type": "claude-token", "token": token}}))
        assert p.request("anthropic", "POST", "/v1/messages")[0] == 200
        assert proxy.upstream.seen[-1]["headers"]["authorization"] == f"Bearer {token}", "CPX-03: the token of before the entry changed"
    relayed = len(proxy.upstream.seen)
    file.write_text(json.dumps({n: e for n, e in entries.items() if n != "tok"}))
    assert p.request("anthropic", "POST", "/v1/messages")[0] == 502 and len(proxy.upstream.seen) == relayed, "UPX-34: relayed though the entry is gone"


# --- AGT-16, AGT-18, AGT-31: what the run reaches over MCP -----------------------------------------

CONNECTORS = ("api.anthropic.com", "GET", "/v1/mcp_servers")
LISTED = {"data": [{"id": "mcpsrv_01Notion", "display_name": "Notion"}, {"id": "mcpsrv_02Linear", "display_name": "Linear"}]}
PLUGINS_MCP = {"devsrv": {"command": "dev-mcp", "args": []}}


def user_servers(sb, path: Path = None):
    """The user's Claude config (~/.claude.json, or `path`) with a remote server and a stdio one."""
    (path or sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {
        "docs": {"type": "http", "url": "https://mcp.example.com/mcp", "headers": {"X-Team": "core"}},
        "local": {"type": "stdio", "command": "local-mcp", "args": ["--x"], "env": {"LOCAL_KEY": "k"}},
        "other": {"type": "stdio", "command": "other-mcp"}}}))


def test_agt16_agt31_the_run_reaches_only_what_its_mcp_setting_names(machine, sb, https):
    """AGT-16, AGT-31: of the user's connectors (Notion, Linear) and servers (docs, local, other), the
    run's ~/.claude.json holds those the role's mcp names (Notion, docs, local), Playwright's, the
    plugins' servers, and no others."""
    machine.login("claude")
    user_servers(sb)
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Notion"], servers=["docs", "local"])
    done = machine.run(**https.env).ok()
    assert sorted(r for r in done.routes if r != "anthropic") == ["claude-connectors", "mcp-docs"]
    config = run_config(sb, done.env, AGENT_MCP_SERVERS=json.dumps(PLUGINS_MCP))
    assert sorted(config["mcpServers"]) == ["claude_ai_Notion", "devsrv", "docs", "local", "playwright"]


@pytest.mark.parametrize("setting", [None, {}, {"connectors": [], "servers": []}], ids=["unset", "empty", "names nothing"])
def test_agt18_an_mcp_setting_naming_nothing_reaches_none_of_the_users(machine, sb, https, setting):
    """AGT-18: the mcp setting unset or naming nothing: the run reaches none of the user's connectors
    or servers, only Playwright's and the plugins'; claude.ai is not even asked for the connectors."""
    machine.login("claude")
    user_servers(sb)
    https.answer[CONNECTORS] = (200, LISTED)
    if setting is not None:
        mcp(machine, **setting)
    done = machine.run(**https.env).ok()
    assert sorted(done.routes) == ["anthropic"]
    config = run_config(sb, done.env, AGENT_MCP_SERVERS=json.dumps(PLUGINS_MCP))
    assert sorted(config["mcpServers"]) == ["devsrv", "playwright"]
    assert not https.requests(*CONNECTORS[::2]), "AGT-21: listed connectors no one named"


# --- AGT-21, AGT-22, AGT-25: claude.ai connectors -----------------------------------------------------

@pytest.mark.parametrize("home_mount", [True, False])
def test_agt21_connectors_are_listed_with_the_login_whichever_credential_claude_code_runs_with(machine, sb, https, home_mount):
    """AGT-21: Claude Code runs on a claude-token (homeMount on or off); a connector named: the host
    lists the connectors with the login of .credentials.json in the config directory, not the token."""
    home = machine.login("claude")
    machine.agent("claude")["homeMount"] = home_mount
    write_login(home, token="the-login")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    done = machine.run(**https.env).ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}
    [listed] = https.requests(*CONNECTORS[::2])
    assert listed["headers"]["authorization"] == "Bearer the-login"


def test_agt22_a_connector_named_without_a_login_stops_the_start(machine, sb, https):
    """AGT-22: a connector named, and the config directory holds no Claude login (Claude Code runs on a
    claude-token): the start stops, saying connectors need the user's Claude login."""
    (sb.home / ".claude").mkdir()
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    done = machine.run(**https.env).refused("login")
    assert "connector" in done.refusal.lower(), done.out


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
    home = machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Notion"])
    done = machine.run(**https.env).ok()
    route = done.routes["claude-connectors"]
    assert route["upstream"] == "https://mcp-proxy.anthropic.com"
    assert auth_of(done, "claude-connectors") == {"source": "login", "credentials": str(home / ".credentials.json")}
    config = run_config(sb, done.env)
    headers = config["mcpServers"]["claude_ai_Notion"]["headers"]
    p = proxy([route], proxy_env(machine))
    assert p.request("claude-connectors", "POST", "/v1/mcp/mcpsrv_01Notion", headers=headers)[0] == 200
    assert p.request("claude-connectors", "POST", "/v1/mcp/mcpsrv_02Linear", headers=headers)[0] == 403
    assert p.request("claude-connectors", "GET", "/v1/organizations", headers=headers)[0] == 403
    assert [s["path"] for s in proxy.upstream.seen] == ["/v1/mcp/mcpsrv_01Notion"]
    assert proxy.upstream.seen[0]["headers"]["authorization"] == "Bearer login-secret"


# --- AGT-27: where the user's servers are -----------------------------------------------------------

def test_agt27_the_servers_are_those_of_the_config_directorys_claude_json_where_it_has_one(machine, sb):
    """AGT-27: homeDir holds a .claude.json: its servers are the ones named, not ~/.claude.json's."""
    home = machine.login("claude", sb.tmp / "my-claude")
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"inside": {"type": "stdio", "command": "in-mcp"}}}))
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"outside": {"type": "stdio", "command": "out-mcp"}}}))
    mcp(machine, servers=["inside"])
    done = machine.run().ok()
    assert "inside" in run_config(sb, done.env)["mcpServers"]
    mcp(machine, servers=["outside"])
    machine.run().refused("outside")


def test_agt27_without_one_there_the_servers_are_those_of_the_home_claude_json(machine, sb):
    """AGT-27: homeDir holds no .claude.json: ~/.claude.json's servers are the ones named."""
    machine.login("claude", sb.tmp / "my-claude")
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"outside": {"type": "stdio", "command": "out-mcp"}}}))
    mcp(machine, servers=["outside"])
    done = machine.run().ok()
    assert "outside" in run_config(sb, done.env)["mcpServers"]


# --- AGT-29: a remote MCP server's OAuth token --------------------------------------------------------

METADATA = ("auth.example.com", "GET", "/.well-known/oauth-authorization-server")
MCP_TOKEN = ("auth.example.com", "POST", "/token")


def mcp_run(machine, sb, expires_in=-60, refresh="mcp-refresh"):
    """A run allowed the user's remote server docs, whose OAuth token (kept by the user's Claude Code)
    lapses `expires_in` seconds from now."""
    home = machine.login("claude")
    user_servers(sb)
    entry = {"serverName": "docs", "serverUrl": "https://mcp.example.com/mcp", "accessToken": "mcp-old",
             "expiresAt": ms(expires_in), "discoveryState": {"authorizationServerUrl": "https://auth.example.com"}}
    if refresh:
        entry["refreshToken"] = refresh
    write_login(home, mcpOAuth={"docs|1": entry})
    mcp(machine, servers=["docs"])
    return home, machine.run().ok()


@pytest.mark.parametrize("expires_in", [-60, 240])
def test_agt29_a_lapsing_mcp_token_is_refreshed_at_the_https_endpoint_and_written_back(machine, sb, https, proxy, expires_in):
    """AGT-29: the server's token has lapsed (or lapses within 5 minutes) and there is a refresh token:
    the claude agent's provider (a job of the credential proxy) refreshes it at the https token endpoint
    its authorization server's metadata names, the route sends the new one, and the agent service
    writes it back to .credentials.json (AGS-08)."""
    home, done = mcp_run(machine, sb, expires_in)
    https.answer[METADATA] = (200, {"issuer": "https://auth.example.com", "token_endpoint": "https://auth.example.com/token"})
    https.answer[MCP_TOKEN] = (200, {"access_token": "mcp-new", "refresh_token": "mcp-refresh-2", "expires_in": 3600})
    p = proxy([done.routes["mcp-docs"]], proxy_env(machine, https))
    assert p.request("mcp-docs", "POST", "/mcp")[0] == 200, p.said
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer mcp-new"
    assert len(https.requests(*MCP_TOKEN[::2])) == 1
    assert until(lambda: json.loads((home / ".credentials.json").read_text())["mcpOAuth"]["docs|1"]["accessToken"] == "mcp-new")
    saved = json.loads((home / ".credentials.json").read_text())["mcpOAuth"]["docs|1"]
    assert (saved["accessToken"], saved["refreshToken"]) == ("mcp-new", "mcp-refresh-2")
    assert saved["serverUrl"] == "https://mcp.example.com/mcp", "AGS-08: its other keys kept"


def test_agt29_an_mcp_token_good_for_more_than_5_minutes_is_not_refreshed(machine, sb, https, proxy):
    """AGT-29 (its other side): 6 minutes left: sent as it is, no refresh."""
    _, done = mcp_run(machine, sb, 360)
    p = proxy([done.routes["mcp-docs"]], proxy_env(machine, https))
    p.request("mcp-docs", "POST", "/mcp")
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer mcp-old"
    assert not https.requests("auth.example.com")


@pytest.mark.parametrize("case", ["refresh fails", "http endpoint", "no refresh token"])
def test_agt29_where_the_refresh_fails_or_cannot_be_the_route_sends_the_token_it_has(machine, sb, https, proxy, case):
    """AGT-29: the token endpoint refuses, or the metadata names an http one (not https), or there is no
    refresh token: no token is got there, and the route sends the one it has."""
    home, done = mcp_run(machine, sb, refresh=None if case == "no refresh token" else "mcp-refresh")
    endpoint = "http://auth.example.com/token" if case == "http endpoint" else "https://auth.example.com/token"
    https.answer[METADATA] = (200, {"issuer": "https://auth.example.com", "token_endpoint": endpoint})
    https.answer[MCP_TOKEN] = (400, {"error": "invalid_grant"}) if case == "refresh fails" else \
        (200, {"access_token": "mcp-new", "expires_in": 3600})
    p = proxy([done.routes["mcp-docs"]], proxy_env(machine, https))
    p.request("mcp-docs", "POST", "/mcp")
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer mcp-old"
    if case != "refresh fails":
        assert not https.requests(*MCP_TOKEN[::2])
    assert json.loads((home / ".credentials.json").read_text())["mcpOAuth"]["docs|1"]["accessToken"] == "mcp-old"


# --- AGT-86: an mcp setting the sandbox cannot take --------------------------------------------------

@pytest.mark.parametrize("setting, said", [
    (["docs"], "mcp"),
    ({"servers": ["docs"], "tools": ["x"]}, "connectors"),
    ({"servers": "docs"}, "servers"),
    ({"connectors": [1]}, "connectors"),
    ({"servers": [""]}, "servers"),
], ids=["a list", "another key", "not a list", "not names", "an empty name"])
def test_agt86_an_mcp_setting_not_of_its_form_stops_the_start_saying_which(machine, sb, setting, said):
    """AGT-86: the mcp setting is not an object holding only connectors and servers, each a list of
    names: the start stops, saying what is wrong."""
    machine.login("claude")
    user_servers(sb)
    machine.roles = {"dev": {"groupSettings": {"work": {"agents": {"claude": {"mcp": setting}}}}}}
    machine.run().refused(said)


@pytest.mark.parametrize("server", [{"type": "ws", "url": "wss://mcp.example.com/mcp"},
                                    {"type": "http", "url": "ftp://mcp.example.com/mcp"},
                                    {"type": "sse", "url": "not a url"},
                                    {"type": "http"}],
                         ids=["unknown type", "ftp url", "no url", "url missing"])
def test_agt86_a_server_of_no_kind_the_sandbox_takes_stops_the_start_naming_it(machine, sb, server):
    """AGT-86: the setting names a server that is neither stdio nor an http or sse server with an http or
    https URL: the start stops, naming it."""
    machine.login("claude")
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"oddone": server}}))
    mcp(machine, servers=["oddone"])
    machine.run().refused("oddone")


def test_agt86_a_connector_and_a_server_of_the_same_name_stop_the_start_naming_it(machine, sb, https):
    """AGT-86: a connector (Notion: claude_ai_Notion in the run's config) and a server the user called
    claude_ai_Notion would get the same name: the start stops, naming it."""
    machine.login("claude")
    (sb.home / ".claude.json").write_text(json.dumps({"mcpServers": {"claude_ai_Notion": {"type": "stdio", "command": "n"}}}))
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Notion"], servers=["claude_ai_Notion"])
    machine.run(**https.env).refused("claude_ai_Notion")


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
    """AGT-90: the refresh of the user's login (AGT-12) is sent with User-Agent claude-cli/2.1.351 (external, cli)."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60)
    https.answer[TOKEN] = (200, {"access_token": "new-access", "refresh_token": "new-refresh", "expires_in": 28800})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    p.request("anthropic", "POST", "/v1/messages")
    [sent] = https.requests(*TOKEN[::2])
    assert sent["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {sent['headers'].get('user-agent')!r}"


def test_agt90_the_mcp_metadata_and_token_requests_carry_claude_codes_user_agent(machine, sb, https, proxy):
    """AGT-90: a remote MCP server's authorization server metadata and token requests (AGT-29) are sent
    with User-Agent claude-cli/2.1.351 (external, cli)."""
    _home, done = mcp_run(machine, sb)
    https.answer[METADATA] = (200, {"issuer": "https://auth.example.com", "token_endpoint": "https://auth.example.com/token"})
    https.answer[MCP_TOKEN] = (200, {"access_token": "mcp-new", "refresh_token": "mcp-refresh-2", "expires_in": 3600})
    p = proxy([done.routes["mcp-docs"]], proxy_env(machine, https))
    p.request("mcp-docs", "POST", "/mcp")
    sent = https.requests(*METADATA[::2]) + https.requests(*MCP_TOKEN[::2])
    assert len(sent) == 2, https.seen
    assert [s["headers"].get("user-agent") for s in sent] == [USER_AGENT] * 2, "AGT-90"


def test_agt90_the_connectors_list_carries_claude_codes_user_agent(machine, sb, https):
    """AGT-90: the list of the user's claude.ai connectors (AGT-21) is asked with User-Agent
    claude-cli/2.1.351 (external, cli)."""
    machine.login("claude")
    https.answer[CONNECTORS] = (200, LISTED)
    mcp(machine, connectors=["Linear"])
    machine.run(**https.env).ok()
    [listed] = https.requests(*CONNECTORS[::2])
    assert listed["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {listed['headers'].get('user-agent')!r}"


def test_agt90_the_models_list_carries_claude_codes_user_agent(sb, https):
    """AGT-90: the list of models (agent.json's models command, host/models.py) is asked with User-Agent
    claude-cli/2.1.351 (external, cli)."""
    import subprocess
    import sys
    claude_dir = sb.home / ".claude"
    claude_dir.mkdir(exist_ok=True)
    write_login(claude_dir)
    https.answer[("api.anthropic.com", "GET", "/v1/models")] = (200, {"data": [{"id": "claude-x", "display_name": "X"}]})
    script = Path(__file__).resolve().parents[2] / "host" / "models.py"
    env = {"PATH": os.environ["PATH"], "HOME": str(sb.home), "CLAUDE_HOME_DIR": str(claude_dir),
           "CLAUDE_HOME_MOUNT": "1", **https.env}
    out = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=60)
    sent = https.requests("api.anthropic.com", "/v1/models")
    assert sent, f"the models were not asked: {out.stdout} {out.stderr}"
    assert sent[0]["headers"].get("user-agent") == USER_AGENT, f"AGT-90: {sent[0]['headers'].get('user-agent')!r}"


# --- AGT-91, CPX-06: a login that cannot be refreshed -------------------------------------------------

def says_sign_in_again(status: int, body: bytes) -> None:
    assert status == 502, (status, body)
    error = json.loads(body).get("error", "")
    low = error.lower()
    assert "could not obtain upstream credentials" not in low, f"CPX-06: the generic message: {error!r}"
    for words in ("claude login", "could not be refreshed", "sign in to claude again", "dashboard", "this machine"):
        assert words in low, f"AGT-91: {words!r} not in {error!r}"


def test_agt91_cpx06_a_refresh_that_fails_answers_502_saying_to_sign_in_to_claude_again(machine, proxy, https):
    """AGT-91, CPX-06: the lapsed login's refresh is refused: the request is answered 502, its JSON
    error saying the Claude login could not be refreshed and to sign in to Claude again, on the
    dashboard or on this machine; nothing is relayed."""
    home, done = login_run(machine)
    write_login(home, expires_in=-60)
    https.answer[TOKEN] = (400, {"error": "invalid_grant"})
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    says_sign_in_again(*p.request("anthropic", "POST", "/v1/messages"))
    assert proxy.upstream.seen == []


def test_agt91_cpx06_a_login_that_cannot_be_read_answers_502_saying_to_sign_in_to_claude_again(machine, proxy, https):
    """AGT-91, CPX-06: .credentials.json no longer holds a readable login: 502 saying the Claude login
    could not be refreshed and to sign in to Claude again, on the dashboard or on this machine."""
    home, done = login_run(machine)
    (home / ".credentials.json").write_text("not json")
    p = proxy([done.routes["anthropic"]], proxy_env(machine, https))
    says_sign_in_again(*p.request("anthropic", "POST", "/v1/messages"))
    assert proxy.upstream.seen == []
