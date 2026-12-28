"""Acceptance tests: REQUIREMENTS.md › Agents › copilot (AGT-33, AGT-37..AGT-39, AGT-42..AGT-48, AGT-50,
AGT-87) and SECURITY.md › Agents › copilot (AGT-41, AGT-49), through the sandbox's run (the run process
every driver starts), the container's launch stage as the boot runs it (launch.sh), the chat bridge
(chat.mjs), the driver interface's forget_run (what a driver calls once a run is deleted for good) and
the credential proxy started on the routes the run declared.

GitHub's API is an HTTPS host of the test's, behind an HTTPS proxy of its own (conftest.py: `https`).
"""
import json
import shutil
import stat
import time
from pathlib import Path

import pytest

from acceptance.services import until, settings_of
from acceptance.test_agent_settings import auth_of, container_stage, provider_plugin

SESSION = "sandbox-0a1b2c"
USER = ("api.github.com", "GET", "/copilot_internal/user")
DEFAULT_API = "https://api.githubcopilot.com"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def copilot(machine, auth=None, home_mount=True, home_dir=None) -> Path | None:
    """The work group's runs on copilot: on the copilot-token ctok (auth), and/or the user's login on
    this machine (home_mount; config.json with a plain-text login, in home_dir or ~/.copilot)."""
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "copilot"}
    if auth:
        machine.profiles("copilot", {"name": "c", "auth": auth, "agentVersion": "1.2.3"})
    else:
        machine.profiles("copilot", {"name": "c", "agentVersion": "1.2.3"})
    machine.groups["work"]["agentProfile"] = "c"
    if home_mount:
        return machine.login("copilot", home_dir)
    machine.agent("copilot")["homeMount"] = False
    return None


def proxy_env(machine, https=None) -> dict:
    sb = machine.sb
    env = {"HOME": str(sb.home), "SANDBOX_SETTINGS_DIR": str(settings_of(sb)), "TMPDIR": sb.env["TMPDIR"]}
    return {**env, **(https.env if https else {})}


def planned_env(machine) -> dict:
    """proxy_env(), its settings directory one that has what a run's plan had as it started (USR-03)."""
    plan = machine.sb.tmp / "plan"
    plan.mkdir()
    (plan / "auth.json").write_text((settings_of(machine.sb) / "auth.json").read_text())
    (plan / "auth.json").chmod(0o600)
    return {**proxy_env(machine), "SANDBOX_SETTINGS_DIR": str(plan)}


def forget(sb, run_id):
    """What a driver does once the run's last session is deleted for good (AGT-79): the driver
    interface's forget_run."""
    from interfaces.driver.host import agents
    return agents.forget_run(run_id, sb._env({}))


# --- AGT-33: which credential Copilot CLI runs with ------------------------------------------------

def test_agt33_with_no_auth_the_login_wins_over_a_plugins_credentials(machine):
    """AGT-33: no auth, homeMount on with a plain-text login, and a plugin supplies the credentials:
    Copilot CLI runs on the login (the second that applies), not the plugin's."""
    home = copilot(machine)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert auth_of(done, "github-api") == auth_of(done, "copilot-api") == {"source": "login", "config": str(home / "config.json")}


# --- AGT-37, AGT-87: the launch in a terminal, and the run's session ---------------------------------

def launches(sb, env: dict, refuse_resume=False, **more) -> list:
    """Each argv Copilot CLI was started with by the container's launch stage in a terminal; with
    refuse_resume, it has no session to resume (exit status 2 at once, as Copilot CLI does)."""
    out = sb.tmp / "argvs"
    out.unlink(missing_ok=True)
    refuse = 'case "$*" in *--resume=*) exit 2;; esac\n' if refuse_resume else ""
    sb.stub("fake-agent", f'printf "%s\\0" "$@" >>"{out}"; printf "\\036" >>"{out}"\n{refuse}')
    container_stage(sb, {**env, "AGENT_LAUNCH_CMD": "fake-agent", **more}, "agent_run_stage launch").ok()
    return [call.split("\0")[:-1] for call in out.read_text().split("\036")[:-1]] if out.exists() else []


def message(argv):
    return argv[argv.index("-i") + 1] if "-i" in argv else None


@pytest.mark.parametrize("briefing, task", [("Mind the tests.", "Fix the bug"), ("Mind the tests.", ""),
                                            ("", "Fix the bug"), ("", "")])
def test_agt37_copilot_cli_is_launched_as_the_requirement_spells_it(machine, sb, briefing, task):
    """AGT-37: in a terminal, `copilot --allow-all --name=sandbox-<RUN_ID> [-i <first message>]`: the
    briefing followed by the task, or by a request to wait for the user's task where there is none;
    -i only where there is a briefing or a task."""
    copilot(machine, auth="ctok", home_mount=False)
    done = machine.run("--run-id", "0a1b2c", *(["--task", task] if task else [])).ok()
    [argv] = launches(sb, done.env, AGENT_PROMPT=briefing)
    assert argv[:2] == ["--allow-all", f"--name={SESSION}"], argv
    first = message(argv)
    if not briefing and not task:
        assert argv == ["--allow-all", f"--name={SESSION}"]
        return
    assert argv[2] == "-i" and len(argv) == 4, argv
    if briefing:
        assert first.startswith(briefing), first
    if task:
        assert first.rstrip().endswith(task), first
    else:
        assert "wait" in first.lower() and "task" in first.lower(), first


def test_agt37_the_plugins_mcp_servers_are_handed_as_additional_mcp_config(machine, sb):
    """AGT-37: the MCP servers the plugins hand the agent go in --additional-mcp-config, before the
    session's name."""
    copilot(machine, auth="ctok", home_mount=False)
    done = machine.run("--run-id", "0a1b2c").ok()
    [argv] = launches(sb, done.env, AGENT_MCP_SERVERS=json.dumps({"devsrv": {"command": "dev-mcp"}}))
    assert argv[:2] == ["--allow-all", "--additional-mcp-config"] and argv[3] == f"--name={SESSION}", argv
    assert "devsrv" in json.loads(argv[2])["mcpServers"]


def test_agt87_a_resumed_run_carries_on_its_session_in_a_terminal(machine, sb):
    """AGT-87: resumed, Copilot CLI is started on the run's session (--resume=sandbox-<RUN_ID>)."""
    copilot(machine, auth="ctok", home_mount=False)
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c").ok()
    argvs = launches(sb, done.env)
    assert [a[:2] for a in argvs] == [["--allow-all", f"--resume={SESSION}"]], argvs


def test_agt87_a_resumed_run_whose_session_is_gone_starts_a_new_one_under_its_name(machine, sb):
    """AGT-87: resumed, and Copilot CLI has no session of that name: a new one, named sandbox-<RUN_ID>."""
    copilot(machine, auth="ctok", home_mount=False)
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c").ok()
    argvs = launches(sb, done.env, refuse_resume=True)
    assert [a[1] for a in argvs] == [f"--resume={SESSION}", f"--name={SESSION}"], argvs


@needs_node
@pytest.mark.parametrize("kept", [True, False])
def test_agt87_a_resumed_chat_carries_on_its_session_or_starts_one_under_its_name(machine, bridge, tmp_path, kept):
    """AGT-87, in a chat (--chat): resumed, the run's session sandbox-<RUN_ID> is resumed; where Copilot
    has none of that name, a new one is created under it."""
    copilot(machine, auth="ctok", home_mount=False)
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c", "--chat").ok()
    assert done.env.get("RESUME") == "1"
    history = [{"type": "user.message", "data": {"content": "Fix the bug"}}]
    b = bridge("copilot", tmp_path, [], RESUME="1", **({"FAKE_HISTORY": json.dumps(history)} if kept else {}))
    try:
        b.until(lambda e: e["type"] == "ready")
    finally:
        b.proc.kill()
    calls = b.calls()
    assert {"resume": SESSION} in calls
    created = [c["create"] for c in calls if "create" in c]
    if kept:
        assert not created, calls
    else:
        assert len(created) == 1 and created[0].get("sessionId") == SESSION, calls


COPY = ".local/state/claude-sandbox/agent/homes/copilot/0a1b2c"  # the run's home copy (AGS-02)


# --- AGT-38, AGT-39: the run's copy of the config directory -----------------------------------------

def test_agt38_the_runs_copy_of_homedir_is_mounted_at_home_copilot(machine, sb):
    """AGT-38: homeMount on: the copy of the config directory (homeDir), kept by the agent service as
    the run's home copy (AGS-02: ~/.local/state/claude-sandbox/agent/homes/copilot/<RUN_ID>, mode
    0700), is mounted at /home/node/.copilot."""
    home = copilot(machine, home_dir=sb.tmp / "my-copilot")
    done = machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert done.bind_of("/home/node/.copilot") == str(copy), done.binds
    assert (done.while_running(copy) / "marker").read_text() == str(home)
    assert stat.S_IMODE(copy.stat().st_mode) == 0o700, oct(copy.stat().st_mode)
    assert not (sb.home / ".local/state/claude-sandbox/copilot-home").exists(), "AGT-38: a copy where the agent kept it before"


def test_agt39_sessions_are_kept_across_starts_and_everything_else_taken_afresh(machine, sb):
    """AGT-39: what the run's sessions left (session-state/) stays in the copy from one start to the
    next; every other file is the user's again at each start (one gone from the user's is gone, one
    changed is changed, one the agent added is gone)."""
    home = copilot(machine)
    (home / "settings-a").write_text("one")
    (home / "settings-b").write_text("b")
    machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert copy.is_dir(), f"AGT-38, AGS-02: no home copy of the run's at {copy}"
    (copy / "session-state").mkdir(exist_ok=True)
    (copy / "session-state/s.json").write_text("the run's session")
    (copy / "added-by-agent").write_text("x")
    (home / "settings-a").write_text("two")
    (home / "settings-b").unlink()
    done = machine.run("--resume", "0a1b2c").ok()
    seen = done.while_running(copy)
    assert (seen / "session-state/s.json").read_text() == "the run's session"
    assert (seen / "settings-a").read_text() == "two"
    assert not (seen / "settings-b").exists() and not (seen / "added-by-agent").exists()


def test_agt39_the_sessions_go_once_the_run_is_deleted_for_good(machine, sb):
    """AGT-39 (AGT-79): the run deleted for good: its copy, sessions and all, is gone."""
    copilot(machine)
    machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert copy.is_dir(), f"AGT-38, AGS-02: no home copy of the run's at {copy}"
    (copy / "session-state").mkdir(exist_ok=True)
    (copy / "session-state/s.json").write_text("the run's session")
    assert forget(sb, "0a1b2c") == []
    assert not copy.exists()


# --- AGT-41, AGT-42: config.json in the copy -----------------------------------------------------------

def test_agt41_config_json_is_copied_without_any_token_comment_lines_and_all(machine, sb):
    """AGT-41 (SECURITY.md): config.json, a JSON object with // comment lines, is copied with its
    settings but without copilotTokens, copilot_tokens and the MCP servers' authTokens."""
    home = copilot(machine)
    (home / "config.json").write_text("// Copilot CLI's own comment\n" + json.dumps({
        "theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"},
        "copilotTokens": {"https://github.com:me": "gho_login-secret"},
        "copilot_tokens": {"https://github.com:old": "gho_old-secret"},
        "authTokens": {"https://mcp.example.com": "mcp-secret"}}, indent=2) + "\n")
    done = machine.run("--run-id", "0a1b2c").ok()
    seen = done.while_running(sb.home / COPY)
    assert seen.is_dir(), f"AGT-38, AGS-02: no home copy of the run's at {sb.home / COPY}"
    text = (seen / "config.json").read_text()
    config = json.loads(text)
    assert config["theme"] == "dark"
    assert not {"copilotTokens", "copilot_tokens", "authTokens"} & set(config), config
    assert not [s for s in ("gho_login-secret", "gho_old-secret", "mcp-secret") if s in text]


@pytest.mark.parametrize("text", ["[1, 2]", "not json {", '"a string"'], ids=["a list", "not JSON", "a string"])
def test_agt42_a_config_json_that_is_not_a_json_object_is_left_out_with_a_warning(machine, sb, text):
    """AGT-42: config.json is not a JSON object: the copy has none, the run warns that it starts
    without the user's settings, and goes on."""
    copilot(machine, auth="ctok")
    home = sb.home / ".copilot"
    (home / "config.json").write_text(text)
    done = machine.run("--run-id", "0a1b2c").ok()
    seen = done.while_running(sb.home / COPY)
    assert not (seen / "config.json").exists()
    warned = [line for line in done.out.splitlines() if "⚠️" in line and "config.json" in line]
    assert warned and "settings" in warned[0], done.out


# --- AGT-43..AGT-46, AGT-48, AGT-49: Copilot's routes ---------------------------------------------------

@pytest.mark.parametrize("credential", ["token", "login"])
def test_agt43_agt48_copilots_routes_and_the_containers_placeholders(machine, https, credential):
    """AGT-43, AGT-48: on a copilot-token or the login, a github-api route to GitHub's API allowing only
    /copilot_internal/ with GET and POST; the container gets the two proxied URLs and the placeholder."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, auth="ctok" if credential == "token" else None, home_mount=credential == "login")
    done = machine.run(**https.env).ok()
    github = done.routes["github-api"]
    assert github["upstream"] == "https://api.github.com"
    assert github["allowPaths"] == ["/copilot_internal/"] and sorted(github["allowMethods"]) == ["GET", "POST"]
    assert "copilot-api" in done.routes
    assert (done.env["COPILOT_DEBUG_GITHUB_API_URL"], done.env["COPILOT_API_URL"], done.env["COPILOT_GITHUB_TOKEN"]) == \
        ("http://127.0.0.1:47930", "http://127.0.0.1:47931", "proxied-on-the-host")


def test_agt44_the_copilot_api_is_the_one_github_names_for_the_account_asked_with_its_token(machine, https):
    """AGT-44: the copilot-api route goes to the Copilot API /copilot_internal/user names for the
    account (endpoints.api), asked on the host at the start with the run's token."""
    https.answer[USER] = (200, {"endpoints": {"api": "https://api.business.githubcopilot.com"}})
    copilot(machine, auth="ctok", home_mount=False)
    done = machine.run(**https.env).ok()
    assert done.routes["copilot-api"]["upstream"] == "https://api.business.githubcopilot.com"
    [asked] = https.requests(*USER[::2])
    assert asked["headers"]["authorization"] == "Bearer copilot-secret-one"


@pytest.mark.parametrize("answer", [(500, {"message": "down"}), (401, {"message": "Bad credentials"}),
                                    (200, {"endpoints": {"api": "http://api.githubcopilot.com"}}),
                                    (200, {"endpoints": {"api": "https://api.example.com"}}),
                                    (200, {"endpoints": {"api": "https://githubcopilot.com.example.com"}}),
                                    (200, {"endpoints": {"api": "https://evilgithubcopilot.com"}}),
                                    (200, {})],
                         ids=["GitHub down", "refused", "http", "another host", "a lookalike host",
                              "not under githubcopilot.com", "none named"])
def test_agt45_agt49_without_an_https_copilot_api_under_githubcopilot_com_the_default_is_used(machine, https, answer):
    """AGT-45, AGT-49 (SECURITY.md): GitHub cannot be asked, or names no https URL on a host under
    githubcopilot.com: the copilot-api route goes to https://api.githubcopilot.com."""
    https.answer[USER] = answer
    copilot(machine, auth="ctok", home_mount=False)
    done = machine.run(**https.env).ok()
    assert done.routes["copilot-api"]["upstream"] == DEFAULT_API


ASKS = (("github-api", "GET", "/copilot_internal/user"), ("copilot-api", "POST", "/chat/completions"))


def test_agt46_the_login_is_the_last_signed_in_accounts_else_the_only_one_and_a_changed_one_goes_within_2_s(machine, https, proxy):
    """AGT-46, CPX-03, USR-05: no auth, homeMount on: both routes add the token of the account last signed in; config.json changed (one account, none named), the
    only one stored goes with every request that comes 2 s or more after the file changed."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    home = copilot(machine)
    (home / "config.json").write_text(json.dumps({
        "lastLoggedInUser": {"host": "https://github.com", "login": "me"},
        "copilotTokens": {"https://github.com:other": "gho_other", "https://github.com:me": "gho_mine"}}))
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"], done.routes["copilot-api"]], proxy_env(machine))
    for ask in ASKS:
        assert p.request(*ask)[0] == 200
    assert [s["headers"]["authorization"] for s in proxy.upstream.seen] == ["Bearer gho_mine"] * 2
    (home / "config.json").write_text(json.dumps({"copilotTokens": {"https://github.com:solo": "gho_solo"}}))
    changed = time.monotonic()
    for ask in ASKS:  # each on its own: one may go with the new login sooner than the other

        def carried() -> bool:
            assert p.request(*ask)[0] == 200
            return proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer gho_solo"
        assert until(carried, 15), f"AGT-46: 15 s later {ask[0]}'s requests go with {proxy.upstream.seen[-1]['headers']['authorization']}"
        took = time.monotonic() - changed
        assert took < 2 + 3, f"USR-05: the new login goes with {ask[0]}'s requests only {took:.1f} s later"  # 2 s, and a slow machine's stalls


def test_agt46_cpx03_a_changed_copilot_token_goes_with_the_next_request_of_a_run_that_is_going_on(machine, https, proxy):
    """AGT-46, CPX-03, UPX-29: the profile's auth names a copilot-token: both routes add it; the entry changed while the run goes on, the very next request on
    either goes with the new token, though the run's plan has the one it started with."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, auth="ctok", home_mount=False)
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"], done.routes["copilot-api"]], planned_env(machine))
    file = settings_of(machine.sb) / "auth.json"
    for token in ("copilot-secret-one", "changed-once", "changed-twice"):
        file.write_text(json.dumps({**json.loads(file.read_text()), "ctok": {"type": "copilot-token", "token": token}}))
        for ask in ASKS:
            assert p.request(*ask)[0] == 200
            assert proxy.upstream.seen[-1]["headers"]["authorization"] == f"Bearer {token}", f"CPX-03: {ask[0]}: the token of before the entry changed"


def test_agt49_the_github_token_reaches_nothing_of_githubs_api_but_copilot_internal(machine, https, proxy):
    """AGT-49 (SECURITY.md), AGT-43: through the credential proxy, GitHub's API outside /copilot_internal/,
    or with another method, is refused and never reached with the token."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine)
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"]], proxy_env(machine))
    assert p.request("github-api", "GET", "/copilot_internal/user")[0] == 200
    assert p.request("github-api", "POST", "/copilot_internal/v2/token")[0] == 200
    for method, path in (("GET", "/user"), ("GET", "/repos/me/secret"), ("DELETE", "/copilot_internal/user"),
                         ("PUT", "/copilot_internal/user"), ("GET", "/copilot_internal/../user")):
        assert p.request("github-api", method, path)[0] == 403, (method, path)
    assert len(proxy.upstream.seen) == 2


# --- AGT-47: a login not stored as plain text ------------------------------------------------------

@pytest.mark.parametrize("config", [{"theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"}},
                                    None], ids=["in a keychain", "no config.json"])
def test_agt47_without_a_plain_text_login_the_start_stops_saying_what_to_do(machine, sb, config):
    """AGT-47: Copilot CLI is to run on the login, and config.json holds none as plain text: the start
    stops, saying to sign in with `copilot login` storing the token as plain text, or to pick a
    copilot-token."""
    home = copilot(machine)
    (home / "config.json").unlink()
    if config is not None:
        (home / "config.json").write_text(json.dumps(config))
    done = machine.run().refused()
    assert "copilot login" in done.out and "plain text" in done.out and "copilot-token" in done.out, done.out


# --- AGT-50: a plugin's credentials ----------------------------------------------------------------

def test_agt50_a_plugins_credentials_leave_no_route_nor_placeholder_of_the_agents(machine):
    """AGT-50: a plugin supplies the credentials, no auth, homeMount off: neither Copilot route, and none
    of COPILOT_DEBUG_GITHUB_API_URL, COPILOT_API_URL, COPILOT_GITHUB_TOKEN from the copilot agent."""
    copilot(machine, home_mount=False)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert not {"github-api", "copilot-api"} & set(done.routes)
    assert not {"COPILOT_DEBUG_GITHUB_API_URL", "COPILOT_API_URL", "COPILOT_GITHUB_TOKEN"} & set(done.env)
