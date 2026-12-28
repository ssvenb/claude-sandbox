"""Acceptance tests: REQUIREMENTS.md › Settings › Sandbox and agent settings, › Agent profiles, › Model
and reasoning effort, › Mounts and ownership, and SECURITY.md › Settings › Sandbox and agent settings
(SET-02..04, 09, 10, 35, 36, 43, 44, 48..52, 54, 55, 59, 60, 66, 67, 69..75), through the sandbox's run: the
run process every driver starts (runs.command(): what run.sh, the web UI and the orchestrator run),
with this machine's settings written where they belong (settings.json, groups/<name>.json, roles.json,
the project's file) and `docker` stood in for (tests/stubs/fake_docker.py; tests/acceptance/image_docker.py where images must stay between runs). What the container then does with what it was handed is
the agent's container stage (launch.sh, agent-init.sh) and chat bridge (chat.mjs), run as the boot runs
them. What only the image shows (the agent's uid, SET-36, SET-74) is tests/e2e/acceptance's.
"""
import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.machine import auth_of, container_stage, provider_plugin

HERE = Path(__file__).resolve().parent
SHIPPED = sorted(p.parent.name for p in (REPO / "agents").glob("*/agent.json"))
PLACEHOLDERS = ("ANTHROPIC_BASE_URL", "CLAUDE_CODE_OAUTH_TOKEN", "COPILOT_GITHUB_TOKEN", "COPILOT_API_URL",
                "COPILOT_DEBUG_GITHUB_API_URL")


# --- SET-02, SET-72: the agent CLI's version ----------------------------------------------------

def test_set02_the_profiles_agent_version_is_the_version_run_and_the_registry_not_asked(machine, registry):
    """SET-02: the run's profile sets agentVersion: the image is built with that version of the agent
    CLI, and the npm registry is not asked."""
    asked = registry()
    done = machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert done.build_args["AGENT_VERSION"] == "1.2.3"
    assert not [a for a in asked.asked if "registry.npmjs.org" in a[1]], asked.asked


def test_set02_without_a_version_the_registry_is_asked_on_every_run(machine, registry):
    """SET-02: no agentVersion in the run's profile: the npm registry is asked for the latest release,
    on each run, not once."""
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    asked = registry()
    for _ in range(2):
        machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert [a for a in asked.asked if a[1] == "registry.npmjs.org:443"] == [("CONNECT", "registry.npmjs.org:443")] * 2, asked.asked


def latest_release(package: str):
    try:
        with urllib.request.urlopen(f"https://registry.npmjs.org/{package}/latest", timeout=10) as r:
            return json.load(r)["version"]
    except Exception:  # noqa: BLE001 — offline: the test cannot tell
        return None


def test_set02_without_a_version_the_latest_release_is_run(machine):
    """SET-02: no agentVersion: the image is built with the release the npm registry names latest."""
    latest = latest_release("@anthropic-ai/claude-code")
    if latest is None:
        pytest.skip("the npm registry cannot be reached from here")
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    proxies = {k: os.environ.get(k) for k in ("HTTPS_PROXY", "https_proxy", "NO_PROXY", "no_proxy")}
    done = machine.run(**proxies).ok()
    assert done.build_args["AGENT_VERSION"] == latest


def test_set72_a_registry_that_does_not_answer_within_10s_leaves_the_version_and_the_run_goes_on(machine, registry):
    """SET-72: no agentVersion, and the registry (behind a proxy that never answers) names no release
    within 10 seconds: the run warns that it could not reach the registry and goes on, the agent CLI
    left as it is (no version asked of the build)."""
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    silent = registry(hang=True)
    start = time.monotonic()
    done = machine.run(HTTPS_PROXY=silent.url, https_proxy=silent.url, timeout=120).ok()
    took = time.monotonic() - start
    assert ("CONNECT", "registry.npmjs.org:443") in silent.asked
    assert "registry" in done.out and "⚠️" in done.out, done.out
    assert done.build_args.get("AGENT_VERSION", "") == "" and done.creates
    assert took < 10 + 20, f"the run waited {took:.0f} s for the registry"


def test_set72_an_unreachable_registry_leaves_the_version_the_sessions_image_has(machine, sb, registry):
    """SET-72: the session's image has a version of the agent CLI (built by an earlier run, pinned to
    9.9.9 then); now the profile pins none and the registry is unreachable: the run leaves the CLI at
    9.9.9: it does not rebuild the image with another version (none: npm's latest) of it."""
    machine.fresh_docker = False  # image_docker.py: the images stay from one run to the next
    sb.stub("docker", f'exec "{sys.executable}" "{REPO / "tests/acceptance/image_docker.py"}" "$@"\n')
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "9.9.9"})
    first = machine.run().ok()
    assert first.build_args["AGENT_VERSION"] == "9.9.9"
    machine.profiles("claude", {"name": "main", "auth": "tok"})
    gone = registry()
    done = machine.run(HTTPS_PROXY=gone.url, https_proxy=gone.url).ok()
    assert done.creates, done.out
    rebuilt = done.builds
    versions = [dict(b[i + 1].split("=", 1) for i, a in enumerate(b) if a == "--build-arg").get("AGENT_VERSION", "")
                for b in rebuilt]
    assert all(v == "9.9.9" for v in versions), \
        f"the image was rebuilt with the agent CLI's version {versions} instead of keeping 9.9.9:\n{done.out}"


# --- SET-03, SET-04, SET-43, SET-70: the claude agent's credentials ----------------------------

@pytest.mark.parametrize("signed_in", [False, True])
def test_set03_a_profiles_auth_is_what_claude_code_runs_with_even_where_somebody_is_signed_in(machine, signed_in):
    """SET-03: the run's profile sets auth: the credential proxy adds that claude-token, whether
    or not the agent service keeps a login of Claude."""
    if signed_in:
        machine.login("claude")
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}
    assert done.env["CLAUDE_CODE_OAUTH_TOKEN"] == "proxied-on-the-host"
    assert "claude-secret-one" not in json.dumps(done.calls) and "login-secret" not in json.dumps(done.calls)


def test_set03_a_profiles_auth_wins_over_a_plugin_that_brings_the_credentials(machine, sb):
    """SET-03: the run's profile sets auth, and a plugin provides the agent's credentials too: Claude
    Code still runs with the profile's claude-token."""
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok"}


@pytest.mark.parametrize("agent, token", [("claude", "claude-token"), ("copilot", "copilot-token")])
@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set04_set10_no_credentials_at_all_refuse_the_run_saying_what_to_do(machine, agent, token, profile):
    """SET-04 (claude), SET-10 (copilot): no profile, or one without auth; nobody has signed in on the dashboard; no plugin
    brings the credentials: the run is refused, saying to sign in on the dashboard or to pick a claude-token (copilot-token) for the
    profile."""
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": agent}
    if profile == "without auth":
        machine.profiles(agent, {"name": "bare", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "bare"
    done = machine.run().refused(token, "dashboard")
    said = done.refusal.lower()
    assert "profile" in said and f"sign in to {agent}" in said, done.out


@pytest.mark.parametrize("agent, secret, route, placeholder", [("claude", "login-secret", "anthropic", "CLAUDE_CODE_OAUTH_TOKEN"), ("copilot", "gho_login-secret", "github-api", "COPILOT_GITHUB_TOKEN")])
@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set43_set44_signed_in_and_with_no_auth_the_agent_runs_on_the_login_through_the_proxy(machine, agent, secret, route, placeholder, profile):
    """SET-43 (claude), SET-44 (copilot; SECURITY.md): the agent service keeps a login, and there is no profile or one without auth: the credential proxy
    adds the login; the container gets a placeholder, and the
    login itself never reaches Docker."""
    machine.login(agent)
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": agent}
    if profile == "without auth":
        machine.profiles(agent, {"name": "bare", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "bare"
    done = machine.run().ok()
    assert "credential" not in auth_of(done, route), f"SET-43, SET-44: {auth_of(done, route)}"
    assert done.env[placeholder] == "proxied-on-the-host"
    assert secret not in json.dumps(done.calls)


@pytest.mark.parametrize("agent", ["claude", "copilot"])
@pytest.mark.parametrize("profile", ["none", "without auth"])
def test_set70_a_plugin_that_brings_the_credentials_is_left_to_it(machine, sb, agent, profile):
    """SET-70: a plugin provides the agent's credentials, there is no profile or it sets no auth, and
    nobody has signed in: the claude (copilot) agent adds none of its own: no credential proxy route of
    its own, no placeholder credentials in the container."""
    provider_plugin(machine)
    machine.settings["agents"] = {}
    machine.groups["work"] = {"agent": agent}
    if profile == "without auth":
        machine.profiles(agent, {"name": "bare", "agentVersion": "1.2.3"})
        machine.groups["work"]["agentProfile"] = "bare"
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert done.routes == {}, done.routes
    assert not [k for k in PLACEHOLDERS if k in done.env], done.env
    assert not [b for b in done.binds if "/run/credential-proxy/" in b], done.binds


# --- SET-09: the copilot agent's credentials ------------------------------------------------------

@pytest.mark.parametrize("signed_in", [False, True])
def test_set09_a_profiles_auth_is_what_copilot_runs_with_even_where_somebody_is_signed_in(machine, signed_in):
    """SET-09: the run's profile sets auth: the credential proxy adds that copilot-token on Copilot's
    routes, whether or not the agent service keeps a login of Copilot."""
    machine.settings["agents"] = {}
    if signed_in:
        machine.login("copilot")
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    done = machine.run().ok()
    assert auth_of(done, "github-api") == auth_of(done, "copilot-api") == {"source": "token", "credential": "ctok"}
    assert "gho_login-secret" not in json.dumps(done.calls) and "copilot-secret-one" not in json.dumps(done.calls)


def test_set09_a_profiles_auth_wins_over_a_plugin_that_brings_the_credentials(machine, sb):
    """SET-09: the run's profile sets auth, and a plugin provides the agent's credentials too: Copilot
    still runs with the profile's copilot-token."""
    provider_plugin(machine)
    machine.settings["agents"] = {}
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run().ok()
    assert auth_of(done, "github-api") == {"source": "token", "credential": "ctok"}


# --- SET-55: the profile's environment variables ------------------------------------------------

def test_set55_the_profiles_env_is_what_claude_code_runs_with_over_the_settings_there_are(machine, sb):
    """SET-55: the profile's env reaches Claude Code's settings (~/.claude/settings.json's env), over
    the same variables of the settings.json that the run's home copy has, the others of it kept."""
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3",
                                "env": {"MY_FLAG": "1", "BASH_DEFAULT_TIMEOUT_MS": "60000"}})
    done = machine.run().ok()
    (sb.home / ".claude").mkdir()
    (sb.home / ".claude/settings.json").write_text(json.dumps({"model": "x", "env": {"MY_FLAG": "0", "KEPT": "k"}}))
    container_stage(sb, done.env, "agent_run_stage agent-init").ok()
    settings = json.loads((sb.home / ".claude/settings.json").read_text())
    assert settings["env"] == {"MY_FLAG": "1", "KEPT": "k", "BASH_DEFAULT_TIMEOUT_MS": "60000"}


def test_set55_a_profiles_env_with_a_variable_refused_runs_with_none_of_it(machine):
    """SET-55, SET-56: one variable of the profile's env refused: the run is refused, naming it, and
    no container runs with the rest."""
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3",
                                "env": {"MY_FLAG": "1", "ANTHROPIC_API_KEY": "sk"}})
    machine.refuses("ANTHROPIC_API_KEY")


# --- SET-48, SET-69: the group's agent ----------------------------------------------------------

@pytest.mark.parametrize("named, agent", [(None, "claude"), ("claude", "claude"), ("copilot", "copilot")])
@pytest.mark.parametrize("own_run", [False, True])
def test_set48_every_run_of_a_group_runs_the_groups_agent(machine, named, agent, own_run):
    """SET-48: a run of the group, its own run (--group) among them, runs the agent its `agent` names,
    claude by default."""
    machine.settings["agents"] = {}
    machine.profiles("claude", {"name": "p", "auth": "tok", "agentVersion": "1.2.3"})
    machine.profiles("copilot", {"name": "p", "auth": "ctok", "agentVersion": "1.2.3"})
    machine.groups["work"] = {"agentProfile": "p", **({"agent": named} if named else {})}
    done = machine.run(*(["--group", "work"] if own_run else [])).ok()
    assert done.build_args["AGENT"] == agent and done.env["AGENT"] == agent


@pytest.mark.parametrize("named", ["nope", "Claude"])
def test_set69_an_agent_not_shipped_refuses_the_run_naming_those_shipped(machine, named):
    """SET-69: the run's agent is none of the agents shipped: the run is refused, naming them."""
    machine.groups["work"] = {"agent": named}
    machine.refuses(*SHIPPED)


# --- SET-49, SET-50, SET-51, SET-52, SET-66: profiles -------------------------------------------

def two_profiles(machine):
    machine.profiles("claude", {"name": "a", "auth": "tok", "agentVersion": "1.0.0"},
                     {"name": "b", "auth": "tok2", "agentVersion": "2.0.0"})


def test_set49_the_groups_agent_profile_is_what_its_runs_start_with(machine):
    """SET-49: the group's agentProfile names the second of the agent's profiles: its runs start with
    it (its auth, its agentVersion), not the first."""
    two_profiles(machine)
    machine.groups["work"] = {"agentProfile": "b"}
    done = machine.run().ok()
    assert done.build_args["AGENT_VERSION"] == "2.0.0"
    assert auth_of(done, "anthropic") == {"source": "token", "credential": "tok2"}


def test_set50_a_group_naming_no_profile_starts_its_runs_on_the_defaults(machine, registry):
    """SET-50: the group sets no agentProfile, the agent has profiles: its runs take none of them:
    the latest version (asked of the registry), the login of the dashboard's sign-in."""
    two_profiles(machine)
    machine.login("claude")
    machine.groups["work"] = {}
    asked = registry()
    done = machine.run(HTTPS_PROXY=asked.url, https_proxy=asked.url).ok()
    assert done.build_args.get("AGENT_VERSION", "") not in ("1.0.0", "2.0.0")
    assert ("CONNECT", "registry.npmjs.org:443") in asked.asked
    assert "credential" not in auth_of(done, "anthropic"), auth_of(done, "anthropic")


def test_set51_a_group_naming_no_profile_of_its_agent_refuses_the_run_naming_its_profiles(machine):
    """SET-51: the group's agentProfile names no profile of its agent (one of another agent's, say):
    the run is refused, naming the agent's profiles."""
    two_profiles(machine)
    machine.profiles("copilot", {"name": "c", "auth": "ctok"})
    machine.groups["work"] = {"agentProfile": "c"}
    machine.refuses("c", "a, b")


def test_set52_the_login_is_the_agents_the_same_for_every_profile_project_group_and_run(machine, proxied):
    """SET-52: one login for each agent: a run with either profile (neither sets auth), and a project group's own run, go with the same one."""
    machine.login("claude")
    machine.profiles("claude", {"name": "a", "agentVersion": "1.0.0"}, {"name": "b", "agentVersion": "2.0.0"})
    went = []
    for name, args in (("a", ()), ("b", ()), ("b", ("--group", "work"))):
        machine.groups["work"] = {"agentProfile": name}
        went.append(proxied(machine.run(*args).ok()))
    assert went == ["login-secret"] * 3, f"SET-52: {went}"


@pytest.fixture
def proxied(machine):
    """`proxied(done)`: the credential that a request of claude's reaches Anthropic with, on the route the run declared."""
    from acceptance.credproxy import Proxy, Upstream
    upstream, started = Upstream(), []

    def go(done) -> str:
        env = {"PATH": os.environ["PATH"], "HOME": str(machine.sb.home), "TMPDIR": machine.sb.env["TMPDIR"]}
        started.append(Proxy(machine.sb.home, f"0a1b2c-{len(started):08x}", "claude", [json.loads(json.dumps(done.routes["anthropic"]))], upstream, env))
        assert started[-1].request("anthropic", "POST", "/v1/messages")[0] == 200
        return upstream.seen[-1]["headers"]["authorization"].removeprefix("Bearer ")
    yield go
    for one in started:
        one.stop()
    upstream.close()


@pytest.mark.parametrize("key", ["homeMount", "homeDir"])
def test_set66_usr01_the_settings_of_the_users_home_are_none_any_more(machine, key):
    """SET-66, USR-01: `homeMount` and `homeDir`, which named the user's own config directory, are settings of no agent: in a profile and as the agent's own alike they are refused, naming the key."""
    value = True if key == "homeMount" else "/tmp"
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3", key: value})
    machine.refuses(key)
    machine.profiles("claude", {"name": "main", "auth": "tok", "agentVersion": "1.2.3"})
    machine.agent("claude")[key] = value
    machine.refuses(key)


@pytest.mark.parametrize("agent, key", [("claude", "bogus"), ("claude", "apiUrl"), ("copilot", "env"),
                                        ("copilot", "apiUrl"), ("deepseek", "env")])
def test_set66_a_profile_holding_a_key_no_profile_of_its_agent_has_refuses_the_run(machine, agent, key):
    """SET-66: the run's profile holds a key other than name, model, effort and its agent's profile
    settings (auth, agentVersion; deepseek's apiUrl; claude's env): it is refused, naming the key."""
    auth = {"claude": "tok", "copilot": "ctok", "deepseek": "dkey"}[agent]
    machine.settings["agents"] = {}
    machine.profiles(agent, {"name": "odd", "auth": auth, "agentVersion": "1.2.3",
                             key: {"X": "1"} if key == "env" else "https://example.com" if key == "apiUrl" else "x"})
    machine.groups["work"] = {"agent": agent, "agentProfile": "odd"}
    machine.refuses(key)


@pytest.mark.parametrize("agent, extra", [("claude", {"env": {"X": "1"}}), ("deepseek", {"apiUrl": "https://example.com"}),
                                          ("claude", {"model": "haiku", "effort": "low"})])
def test_set66_a_profile_holding_only_its_agents_settings_runs(machine, agent, extra):
    """SET-66 (its other side): name, auth, agentVersion, the agent's own (claude's env, deepseek's
    apiUrl), and a model and an effort left in it (SET-62): the run goes on."""
    auth = {"claude": "tok", "deepseek": "dkey"}[agent]
    machine.settings["agents"] = {}
    machine.profiles(agent, {"name": "fine", "auth": auth, "agentVersion": "1.2.3", **extra})
    machine.groups["work"] = {"agent": agent, "agentProfile": "fine"}
    machine.run().ok()


# --- SET-54, SET-67, SET-75: a resumed run ---------------------------------------------------------

def start_run(machine, run_id="0a1b2c"):
    """A run started (and ended) under `run_id` with the group's agent and profile as set."""
    machine.run("--run-id", run_id).ok()


def test_set54_a_resumed_run_keeps_the_agent_and_profile_it_started_with(machine):
    """SET-54: a run started on copilot with profile c; the group then names claude and its profile b:
    resumed, it runs copilot with c again."""
    machine.settings["agents"] = {}
    machine.profiles("claude", {"name": "b", "auth": "tok", "agentVersion": "1.0.0"})
    machine.profiles("copilot", {"name": "c", "auth": "ctok", "agentVersion": "3.0.0"})
    machine.groups["work"] = {"agent": "copilot", "agentProfile": "c"}
    start_run(machine)
    machine.groups["work"] = {"agent": "claude", "agentProfile": "b"}
    done = machine.run("--resume", "0a1b2c").ok()
    assert done.env["AGENT"] == "copilot" and done.env["RESUME"] == "1"
    assert done.build_args["AGENT_VERSION"] == "3.0.0"
    assert auth_of(done, "github-api") == {"source": "token", "credential": "ctok"}


def test_set54_a_run_started_with_no_profile_is_resumed_with_none(machine):
    """SET-54: a run started with no profile (the group named none); the group then names one: resumed,
    it runs with none (the login, not the profile's token)."""
    machine.login("claude")
    machine.profiles("claude", {"name": "b", "auth": "tok", "agentVersion": "1.0.0"})
    machine.groups["work"] = {}
    start_run(machine)
    machine.groups["work"] = {"agentProfile": "b"}
    done = machine.run("--resume", "0a1b2c").ok()
    assert "credential" not in auth_of(done, "anthropic"), auth_of(done, "anthropic")
    assert done.build_args.get("AGENT_VERSION", "") != "1.0.0"


def test_set67_a_resumed_run_whose_profile_is_gone_is_refused_naming_it_and_the_agents_profiles(machine):
    """SET-67: a run started with profile a; a is then removed (b, c remain): resumed, the run is
    refused, naming a and the agent's profiles."""
    machine.profiles("claude", {"name": "a", "auth": "tok", "agentVersion": "1.0.0"})
    machine.groups["work"] = {"agentProfile": "a"}
    start_run(machine)
    machine.profiles("claude", {"name": "b", "auth": "tok"}, {"name": "c", "auth": "tok2"})
    machine.groups["work"] = {"agentProfile": "b"}
    machine.run("--resume", "0a1b2c").refused("'a'", "b, c")


def role(machine, **settings):
    """The one role, `dev`, setting these for the group (model, effort)."""
    machine.roles = {"dev": {"groupSettings": {"work": settings}}}


def pick(sb, run_id, key, value):
    """What the run's composer picks (WEB-216), as a driver keeps it through the driver interface."""
    from interfaces.driver.host import config
    config.pick(sb._env({}), run_id, key, value)


def test_set75_a_resumed_run_runs_on_the_model_and_effort_it_started_with_whatever_its_role_says_now(machine):
    """SET-75: started on the role's sonnet at high; the role then says haiku at low: resumed from a
    terminal, it runs on sonnet at high."""
    role(machine, model="sonnet", effort="high")
    start_run(machine)
    role(machine, model="haiku", effort="low")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("sonnet", "high")


def test_set75_a_resumed_run_runs_on_what_its_composer_picked_last(machine, sb):
    """SET-75: started on sonnet at high; its composer then picked opus at max; the role says haiku at
    low by then: resumed from a terminal, it runs on opus at max."""
    role(machine, model="sonnet", effort="high")
    start_run(machine)
    pick(sb, "0a1b2c", "model", "opus")
    pick(sb, "0a1b2c", "effort", "max")
    role(machine, model="haiku", effort="low")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("opus", "max")


def test_set75_a_run_started_with_no_model_or_effort_set_resumes_on_what_its_composer_picked(machine, sb):
    """SET-75: a run started while its role set no model and no effort (the agent's defaults), whose
    composer picked opus at max since; its role says haiku at low by then: resumed from a terminal, it
    runs on opus at max, as a chat would."""
    role(machine)
    start_run(machine)
    pick(sb, "0a1b2c", "model", "opus")
    pick(sb, "0a1b2c", "effort", "max")
    role(machine, model="haiku", effort="low")
    done = machine.run("--resume", "0a1b2c").ok()
    assert (done.env.get("CLAUDE_MODEL"), done.env.get("CLAUDE_EFFORT")) == ("opus", "max")


# --- SET-59, SET-60: a new claude run's effort and model ----------------------------------------
# (in a terminal: agents/claude/tests/acceptance/test_claude.py's AGT-09 tests)

@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
@pytest.mark.parametrize("settings, expected", [({"model": "claude-sonnet-5-5", "effort": "high"}, ("high", "claude-sonnet-5-5")),
                                                ({}, ("medium", "claude-opus-5-5"))])
def test_set59_set60_a_new_claude_chat_starts_at_the_roles_effort_else_medium_on_its_model_else_claude_opus_5_5(
        machine, sb, bridge, tmp_path, settings, expected):
    """SET-59, SET-60, behind the chat bridge (--chat): Claude Code is started at the role's effort,
    else medium, on its model, else claude-opus-5-5."""
    role(machine, **settings)
    done = machine.run("--chat").ok()
    taken = {k: v for k, v in done.env.items() if k in ("CLAUDE_EFFORT", "CLAUDE_MODEL")}
    work = tmp_path / "bridge"
    work.mkdir()
    b = bridge("claude", work, [], **taken)
    try:
        b.until(lambda e: e["type"] == "ready")
        options = b.calls()[0]["options"]
        assert (options["effort"], options["model"]) == expected
    finally:
        b.proc.kill()


# --- SET-71: the role's model --------------------------------------------------------------------

@pytest.mark.parametrize("model", ["-opus", "opus 4", "a" * 129, "op$us", ""])
def test_set71_a_role_model_not_a_models_name_refuses_the_run_naming_the_setting(machine, model):
    """SET-71: the role's model for the group is not 1 to 128 letters, digits, '.', '_', ':', '/', '[',
    ']' or '-' starting with a letter or a digit: the run is refused, naming the setting."""
    role(machine, model=model)
    machine.refuses("model")


@pytest.mark.parametrize("model", ["claude-opus-5-5", "opus", "us.anthropic.claude-opus-5-5:0", "claude-opus-5-5[1m]",
                                   "a" * 128, "org/model_1"])
def test_set71_a_role_model_that_is_a_models_name_runs(machine, model):
    """SET-71 (its other side): such a name runs, on that model."""
    role(machine, model=model)
    assert machine.run().ok().env["CLAUDE_MODEL"] == model


# --- SET-36: the agent's user ------------------------------------------------

def test_set36_the_agents_user_is_given_the_uid_of_whoever_runs_the_run(machine):
    """SET-36 (the run's part; the image's is tests/e2e/acceptance's): the run, not root's, hands the
    container the uid of whoever runs it, for the agent's user to take."""
    if os.getuid() == 0:
        pytest.skip("run as root: SET-74's case")
    assert machine.run().ok().env["HOST_UID"] == str(os.getuid())
