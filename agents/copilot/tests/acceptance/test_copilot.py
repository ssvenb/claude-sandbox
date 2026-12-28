"""Acceptance tests: REQUIREMENTS.md › Agents › copilot (AGT-33, AGT-37..AGT-39, AGT-43..AGT-48, AGT-50,
AGT-87, AGT-93, AGT-95) and SECURITY.md › Agents › copilot (AGT-49), through the sandbox's run (the run process
every driver starts), the container's launch stage as the boot runs it (launch.sh), the chat bridge
(chat.mjs), the driver interface's forget_run (what a driver calls once a run is deleted for good) and
the credential proxy started on the routes the run declared.

The login is the one that the agent service keeps (machine.login(): laid there as a sign-in left it); a sign-in while a run goes on is the
dashboard's, its container played (acceptance/sign_ins.py). GitHub's API is an HTTPS host of the test's, behind an HTTPS proxy of its own (conftest.py: `https`).
"""
import json
import shutil
import stat
import time

import pytest

from acceptance import sign_ins
from acceptance.machine import auth_of, container_stage, provider_plugin
from acceptance.services import AGENT, ask, settings_of
from support.harness import REPO

SESSION = "sandbox-0a1b2c"
USER = ("api.github.com", "GET", "/copilot_internal/user")
DEFAULT_API = "https://api.githubcopilot.com"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def copilot(machine, auth=None, login=None) -> None:
    """The work group's runs on copilot: on the copilot-token ctok (auth), and/or with a login that the agent service keeps
    (`login`: True, the plain-text one of conftest.py; or what its file holds)."""
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    machine.profiles("copilot", {"name": "c", **({"auth": auth} if auth else {}), "agentVersion": "1.2.3"})
    if login is not None:
        machine.login("copilot", None if login is True else login)


def proxy_env(machine, https=None) -> dict:
    sb = machine.sb
    env = {"HOME": str(sb.home), "SANDBOX_SETTINGS_DIR": str(settings_of(sb)), "TMPDIR": sb.env["TMPDIR"]}
    return {**env, **(https.env if https else {})}


def forget(sb, run_id):
    """What a driver does once the run's last session is deleted for good (AGT-79): the driver
    interface's forget_run."""
    from interfaces.driver.host import agents
    return agents.forget_run(run_id, sb._env({}))


# --- AGT-33: which credential Copilot CLI runs with ------------------------------------------------

def test_agt33_set44_with_no_auth_the_login_wins_over_a_plugins_credentials(machine):
    """AGT-33, SET-44: no auth, the agent service keeps a plain-text login, and a plugin supplies the credentials:
    Copilot CLI runs on the login (the second that applies), not the plugin's."""
    copilot(machine, login=True)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert not [r for r in ("github-api", "copilot-api") if "credential" in auth_of(done, r)], done.routes
    assert done.env["COPILOT_GITHUB_TOKEN"] == "proxied-on-the-host"


def test_agt33_set09_a_token_of_the_profile_wins_over_the_login(machine, https, proxy):
    """AGT-33, AGT-46, SET-09: the profile names a copilot-token and there is a login too: both routes add the token."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, auth="ctok", login=True)
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"], done.routes["copilot-api"]], proxy_env(machine))
    for ask_ in ASKS:
        assert p.request(*ask_)[0] == 200
    assert [s["headers"]["authorization"] for s in proxy.upstream.seen] == ["Bearer copilot-secret-one"] * 2


def test_set10_usr01_a_login_in_the_users_home_is_none_of_the_sandboxs(machine, sb):
    """SET-10, USR-01: nobody has signed in on the dashboard; the user's own Copilot CLI has a login in ~/.copilot: the run is refused, saying to sign in on the dashboard or to pick a copilot-token."""
    (sb.home / ".copilot").mkdir()
    (sb.home / ".copilot/config.json").write_text(json.dumps({"copilotTokens": {"https://github.com:me": "gho_of-the-home"}}))
    copilot(machine)
    done = machine.run().refused("copilot-token", "dashboard")
    assert "sign in to copilot" in done.refusal.lower(), done.out


# --- AGT-93: the sign-in -----------------------------------------------------------------------------

def test_agt93_the_manifest_declares_a_sign_in_that_shows_a_code():
    """AGT-93, AGT-92: the manifest has a `signIn` that runs `copilot login`, the `config.json` below ~/.copilot as its login file, and says that it shows a code; it names no file of the user's."""
    manifest = json.loads((REPO / "agents/copilot/agent.json").read_text())
    said = " ".join(manifest.get("signIn") or [])
    assert "copilot login" in said or "copilot" in said and "login" in said, f"AGT-93: signIn: {manifest.get('signIn')}"
    assert (manifest.get("login"), manifest.get("signInCode")) == (".copilot/config.json", "shown"), f"AGT-93: {manifest.get('login')}, {manifest.get('signInCode')}"
    assert "userFiles" not in manifest and not {"homeMount", "homeDir"} & {one["key"] for one in manifest["settings"]}, "AGT-95: files of the user's"


def test_agt93_ags16_usr23_a_sign_in_on_the_dashboard_is_what_the_runs_go_on(machine, https, proxy):
    """AGT-93, AGS-16, USR-23, AGS-17: signed out as long as there is no login; the sign-in, whose container shows the code, leaves one: signed in from then on, and a run whose profile names no auth starts on it."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine)
    machine.write()
    home = machine.sb.home
    assert ask(home, "signed_in", {"agent": "copilot"}, name=AGENT[1]) == {"ok": False}, "AGS-17"
    sign_ins.signs_in(home, "copilot", json.dumps({"copilotTokens": {"https://github.com:me": "gho_new"}}), code="WDJB-MJHT")
    assert ask(home, "signed_in", {"agent": "copilot"}, name=AGENT[1]) == {"ok": True}, "AGS-17: there is a login"
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"]], proxy_env(machine))
    assert p.request("github-api", "GET", "/copilot_internal/user")[0] == 200
    assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer gho_new"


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
    copilot(machine, auth="ctok")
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
    copilot(machine, auth="ctok")
    done = machine.run("--run-id", "0a1b2c").ok()
    [argv] = launches(sb, done.env, AGENT_MCP_SERVERS=json.dumps({"devsrv": {"command": "dev-mcp"}}))
    assert argv[:2] == ["--allow-all", "--additional-mcp-config"] and argv[3] == f"--name={SESSION}", argv
    assert "devsrv" in json.loads(argv[2])["mcpServers"]


def test_agt87_a_resumed_run_carries_on_its_session_in_a_terminal(machine, sb):
    """AGT-87: resumed, Copilot CLI is started on the run's session (--resume=sandbox-<RUN_ID>)."""
    copilot(machine, auth="ctok")
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c").ok()
    argvs = launches(sb, done.env)
    assert [a[:2] for a in argvs] == [["--allow-all", f"--resume={SESSION}"]], argvs


def test_agt87_a_resumed_run_whose_session_is_gone_starts_a_new_one_under_its_name(machine, sb):
    """AGT-87: resumed, and Copilot CLI has no session of that name: a new one, named sandbox-<RUN_ID>."""
    copilot(machine, auth="ctok")
    machine.run("--run-id", "0a1b2c").ok()  # the run created first: SET-81 refuses resuming one that kept no branch
    done = machine.run("--resume", "0a1b2c").ok()
    argvs = launches(sb, done.env, refuse_resume=True)
    assert [a[1] for a in argvs] == [f"--resume={SESSION}", f"--name={SESSION}"], argvs


@needs_node
@pytest.mark.parametrize("kept", [True, False])
def test_agt87_a_resumed_chat_carries_on_its_session_or_starts_one_under_its_name(machine, bridge, tmp_path, kept):
    """AGT-87, in a chat (--chat): resumed, the run's session sandbox-<RUN_ID> is resumed; where Copilot
    has none of that name, a new one is created under it."""
    copilot(machine, auth="ctok")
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


# --- AGT-38, AGT-39, AGT-95: the run's ~/.copilot ---------------------------------------------------

def test_agt38_agt95_the_run_starts_on_a_home_copy_of_its_own_with_nothing_of_the_users_home(machine, sb):
    """AGT-38: the run's home copy, kept by the agent service (AGS-02: ~/.local/state/claude-sandbox/agent/homes/copilot/<RUN_ID>, mode
    0700), is mounted at /home/node/.copilot, on a copilot-token and on the login alike; AGT-95: of what the user's own ~/.copilot holds it has nothing; SEC-09: nor the login."""
    mine = sb.home / ".copilot"
    mine.mkdir()
    for name in ("config.json", "mcp-config.json", "marker"):
        (mine / name).write_text(json.dumps({"theme": "of-the-home"}))
    for run_id, how in (("0a1b2c", {"auth": "ctok"}), ("0a1b2d", {"login": True})):
        copilot(machine, **how)
        done = machine.run("--run-id", run_id).ok()
        copy = sb.home / COPY.replace("0a1b2c", run_id)
        assert done.bind_of("/home/node/.copilot") == str(copy), f"AGT-38: {done.binds}"
        assert stat.S_IMODE(copy.stat().st_mode) == 0o700, oct(copy.stat().st_mode)
        seen = done.while_running(copy)
        texts = {str(f.relative_to(seen)): f.read_text(errors="replace") for f in seen.rglob("*") if f.is_file()}
        assert not [n for n, text in texts.items() if "of-the-home" in text or n == "marker"], f"AGT-95: {sorted(texts)}"
        assert not [n for n, text in texts.items() if "gho_login-secret" in text] and "gho_login-secret" not in json.dumps(done.calls), "SEC-09: the login is in the container"


def test_agt39_sessions_are_kept_across_starts_and_everything_else_is_written_afresh(machine, sb):
    """AGT-39: what the run's sessions left (session-state/) stays in the copy from one start to the
    next; every other file is written afresh at each start (one the agent added is gone)."""
    copilot(machine, auth="ctok")
    machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert copy.is_dir(), f"AGT-38, AGS-02: no home copy of the run's at {copy}"
    (copy / "session-state").mkdir(exist_ok=True)
    (copy / "session-state/s.json").write_text("the run's session")
    (copy / "added-by-agent").write_text("x")
    done = machine.run("--resume", "0a1b2c").ok()
    seen = done.while_running(copy)
    assert (seen / "session-state/s.json").read_text() == "the run's session"
    assert not (seen / "added-by-agent").exists()


def test_agt39_the_sessions_go_once_the_run_is_deleted_for_good(machine, sb):
    """AGT-39 (AGT-79): the run deleted for good: its copy, sessions and all, is gone."""
    copilot(machine, auth="ctok")
    machine.run("--run-id", "0a1b2c").ok()
    copy = sb.home / COPY
    assert copy.is_dir(), f"AGT-38, AGS-02: no home copy of the run's at {copy}"
    (copy / "session-state").mkdir(exist_ok=True)
    (copy / "session-state/s.json").write_text("the run's session")
    assert forget(sb, "0a1b2c") == []
    assert not copy.exists()


# --- AGT-43..AGT-46, AGT-48, AGT-49: Copilot's routes ---------------------------------------------------

@pytest.mark.parametrize("credential", ["token", "login"])
def test_agt43_agt48_copilots_routes_and_the_containers_placeholders(machine, https, credential):
    """AGT-43, AGT-48: on a copilot-token or the login, a github-api route to GitHub's API allowing only
    /copilot_internal/ with GET and POST; the container gets the two proxied URLs and the placeholder."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, **({"auth": "ctok"} if credential == "token" else {"login": True}))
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
    copilot(machine, auth="ctok")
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
    copilot(machine, auth="ctok")
    done = machine.run(**https.env).ok()
    assert done.routes["copilot-api"]["upstream"] == DEFAULT_API


ASKS = (("github-api", "GET", "/copilot_internal/user"), ("copilot-api", "POST", "/chat/completions"))


def test_agt46_cpx03_the_login_is_the_last_signed_in_accounts_and_a_changed_one_goes_within_2_s(machine, https, proxy):
    """AGT-46, CPX-03, USR-05: no auth: both routes add the token of the account that the login says was last signed in; a sign-in on the dashboard while the run goes on, by another account: every request that comes 2 s or more after it goes with that one's."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    tokens = {"https://github.com:other": "gho_other", "https://github.com:me": "gho_mine"}
    copilot(machine, login={"lastLoggedInUser": {"host": "https://github.com", "login": "me"}, "copilotTokens": tokens})
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"], done.routes["copilot-api"]], proxy_env(machine))
    for one in ASKS:
        assert p.request(*one)[0] == 200
    assert [s["headers"]["authorization"] for s in proxy.upstream.seen] == ["Bearer gho_mine"] * 2
    new = {"lastLoggedInUser": {"host": "https://github.com", "login": "solo"}, "copilotTokens": {"https://github.com:solo": "gho_solo"}}
    signed = sign_ins.signs_in(machine.sb.home, "copilot", json.dumps(new), code="WDJB-MJHT")
    time.sleep(max(0.0, signed + 2 - time.monotonic()))
    for one in ASKS:
        assert p.request(*one)[0] == 200
        assert proxy.upstream.seen[-1]["headers"]["authorization"] == "Bearer gho_solo", f"AGT-46: {one[0]}: 2 s after the sign-in"


def test_agt46_cpx03_a_changed_copilot_token_goes_with_the_next_request_of_a_run_that_is_going_on(machine, https, proxy):
    """AGT-46, CPX-03: the profile's auth names a copilot-token: both routes add it; the entry saved anew while the run goes on, the very next request on
    either goes with the new token."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, auth="ctok")
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"], done.routes["copilot-api"]], proxy_env(machine))
    file = settings_of(machine.sb) / "auth.json"
    for token in ("copilot-secret-one", "changed-once", "changed-twice"):
        file.write_text(json.dumps({**json.loads(file.read_text()), "ctok": {"type": "copilot-token", "token": token}}))
        machine.services.enter()
        for one in ASKS:
            assert p.request(*one)[0] == 200
            assert proxy.upstream.seen[-1]["headers"]["authorization"] == f"Bearer {token}", f"CPX-03: {one[0]}: the token of before the entry changed"


def test_agt49_the_github_token_reaches_nothing_of_githubs_api_but_copilot_internal(machine, https, proxy):
    """AGT-49 (SECURITY.md), AGT-43: through the credential proxy, GitHub's API outside /copilot_internal/,
    or with another method, is refused and never reached with the token."""
    https.answer[USER] = (200, {"endpoints": {"api": DEFAULT_API}})
    copilot(machine, auth="ctok")
    done = machine.run(**https.env).ok()
    p = proxy([done.routes["github-api"]], proxy_env(machine))
    assert p.request("github-api", "GET", "/copilot_internal/user")[0] == 200
    assert p.request("github-api", "POST", "/copilot_internal/v2/token")[0] == 200
    for method, path in (("GET", "/user"), ("GET", "/repos/me/secret"), ("DELETE", "/copilot_internal/user"),
                         ("PUT", "/copilot_internal/user"), ("GET", "/copilot_internal/../user")):
        assert p.request("github-api", method, path)[0] == 403, (method, path)
    assert len(proxy.upstream.seen) == 2


# --- AGT-47: a login that holds no token ------------------------------------------------------------

@pytest.mark.parametrize("login", [{"theme": "dark", "lastLoggedInUser": {"host": "https://github.com", "login": "me"}}, {"copilotTokens": {}}, "no json"], ids=["no token", "no account", "no JSON"])
def test_agt47_with_a_login_without_a_plain_text_token_the_start_stops_saying_what_to_do(machine, login):
    """AGT-47: Copilot CLI is to run on the login, and the one that is kept holds no token in plain text: the start
    stops, saying to sign in to Copilot on the dashboard or to pick a copilot-token."""
    copilot(machine, login=login)
    done = machine.run().refused("dashboard", "copilot-token")
    assert "sign in to copilot" in done.refusal.lower(), done.out


# --- AGT-50: a plugin's credentials ----------------------------------------------------------------

def test_agt50_a_plugins_credentials_leave_no_route_nor_placeholder_of_the_agents(machine):
    """AGT-50, SET-70: a plugin supplies the credentials, no auth, no login kept: neither Copilot route, and none
    of COPILOT_DEBUG_GITHUB_API_URL, COPILOT_API_URL, COPILOT_GITHUB_TOKEN from the copilot agent."""
    copilot(machine)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert not {"github-api", "copilot-api"} & set(done.routes)
    assert not {"COPILOT_DEBUG_GITHUB_API_URL", "COPILOT_API_URL", "COPILOT_GITHUB_TOKEN"} & set(done.env)
