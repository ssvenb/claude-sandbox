"""Acceptance tests: REQUIREMENTS.md › Agents › deepseek (AGT-52, AGT-53, AGT-56, AGT-57, AGT-60..AGT-62,
AGT-66, AGT-88), through the sandbox's run (the run process every driver starts), the chat bridge
(chat.mjs, DeepSeek Harness's SDK stood in for: tests/stubs/sdk) with what the run handed the
container, and the driver interface's forget_run (what a driver calls once a run is deleted for good).
"""
import json
import shutil

import pytest

from acceptance.test_agent_settings import provider_plugin

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")
V4_PRO, FLASH = "deepseek-v4-pro", "deepseek-v4-flash"  # of what the SDK's stand-in offers


def model_name(model_id: str) -> str:
    """A model's name of its id in the chat (dsh's: ["<provider>", "<name>"])."""
    return json.loads(model_id)[-1] if model_id.startswith("[") else model_id


def deepseek(machine, auth="dkey", **profile):
    """The work group's runs on deepseek, its profile d setting `auth` (none where None)."""
    machine.settings["agents"] = {}
    machine.profiles("deepseek", {"name": "d", "agentVersion": "1.2.3", **({"auth": auth} if auth else {}), **profile})
    machine.groups["work"] = {"agent": "deepseek", "agentProfile": "d"}


# --- AGT-52, AGT-53, AGT-88: the API key -------------------------------------------------------------

def test_agt52_the_profiles_api_key_is_what_dsh_runs_with_even_with_a_plugins_credentials(machine):
    """AGT-52: the profile's auth names an api-key, and a plugin supplies the credentials too: the
    deepseek route adds the profile's key."""
    deepseek(machine)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run("--chat").ok()
    assert done.routes["deepseek"]["auth"]["credential"] == "dkey"


def test_agt53_without_auth_or_a_plugins_credentials_the_start_stops_saying_to_pick_an_api_key(machine):
    """AGT-53: no auth in the profile, no plugin supplying the credentials: the start stops, saying to
    pick an api-key."""
    deepseek(machine, auth=None)
    machine.run("--chat").refused("api-key")


def test_agt88_a_plugins_credentials_leave_no_route_nor_placeholder_of_the_agents(machine):
    """AGT-88: a plugin supplies the credentials and the profile sets no auth: no deepseek route, and
    neither DEEPSEEK_BASE_URL nor DEEPSEEK_API_KEY from the deepseek agent."""
    deepseek(machine, auth=None)
    provider_plugin(machine)
    machine.project["plugins"] = {"creds": {"enabled": True}}
    done = machine.run("--chat").ok()
    assert "deepseek" not in done.routes
    assert "DEEPSEEK_BASE_URL" not in done.env and "DEEPSEEK_API_KEY" not in done.env


# --- AGT-60, AGT-61, AGT-66: the deepseek route ------------------------------------------------------

@pytest.mark.parametrize("api_url, upstream", [(None, "https://api.deepseek.com"),
                                               ("https://gateway.example.com/deepseek", "https://gateway.example.com/deepseek"),
                                               ("http://192.0.2.1:8080/", "http://192.0.2.1:8080")],
                         ids=["default", "a path prefix", "http"])
def test_agt60_agt61_the_deepseek_route_goes_to_the_profiles_api_url(machine, api_url, upstream):
    """AGT-60, AGT-61: an api-key: a deepseek route to the profile's apiUrl (default
    https://api.deepseek.com, a path prefix kept), allowing only /anthropic/, /models and /v1/tools/
    with GET, POST and DELETE, adding the key as x-api-key; the container gets DEEPSEEK_BASE_URL and
    the placeholder."""
    deepseek(machine, **({"apiUrl": api_url} if api_url else {}))
    done = machine.run("--chat").ok()
    route = done.routes["deepseek"]
    assert route["upstream"] == upstream
    assert sorted(route["allowPaths"]) == ["/anthropic/", "/models", "/v1/tools/"]
    assert sorted(route["allowMethods"]) == ["DELETE", "GET", "POST"]
    assert route["auth"] == {"credential": "dkey", "header": "x-api-key"}
    assert (done.env["DEEPSEEK_BASE_URL"], done.env["DEEPSEEK_API_KEY"]) == \
        ("http://127.0.0.1:47940/anthropic", "proxied-on-the-host")
    assert "deepseek-secret-one" not in str(done.calls)


@pytest.mark.parametrize("api_url", ["ftp://api.deepseek.com", "api.deepseek.com", "https://", "file:///etc/passwd"])
def test_agt66_an_api_url_not_http_or_https_stops_the_start(machine, api_url):
    """AGT-66: the profile's apiUrl is not an http or https URL: the start stops with an error message."""
    deepseek(machine, apiUrl=api_url)
    done = machine.run("--chat").refused()
    assert "deepseek" in done.refusal.lower() or "DEEPSEEK" in done.refusal, done.out


# --- AGT-56, AGT-57: the model --------------------------------------------------------------------------

def chat(bridge, tmp_path, env: dict, **more):
    """The deepseek chat bridge, with the model the run handed the container."""
    taken = {k: v for k, v in env.items() if k == "DEEPSEEK_MODEL"}
    work = tmp_path / "bridge"
    work.mkdir(exist_ok=True)
    return bridge("deepseek", work, [], **taken, **more)


@needs_node
@pytest.mark.parametrize("model, expected", [(FLASH, FLASH), (None, V4_PRO)], ids=["the role's", "none"])
def test_agt56_a_new_conversation_starts_on_the_roles_model_else_v4_pro(machine, bridge, tmp_path, model, expected):
    """AGT-56: a new conversation starts on the role's model for the group, else on deepseek-v4-pro,
    each offered by DeepSeek Harness."""
    deepseek(machine)
    if model:
        machine.roles = {"dev": {"groupSettings": {"work": {"model": model}}}}
    done = machine.run("--chat").ok()
    b = chat(bridge, tmp_path, done.env)
    try:
        ready = b.until(lambda e: e["type"] == "ready")
    finally:
        b.proc.kill()
    assert model_name(ready["model"]) == expected


@needs_node
def test_agt57_a_model_dsh_does_not_offer_is_warned_of_by_name_and_dshs_default_kept(machine, bridge, tmp_path):
    """AGT-57: the role names a model DeepSeek Harness does not offer: the chat warns, naming it, and
    keeps dsh's default model."""
    deepseek(machine)
    machine.roles = {"dev": {"groupSettings": {"work": {"model": "gpt-9"}}}}
    done = machine.run("--chat").ok()
    b = chat(bridge, tmp_path, done.env)
    try:
        notice = b.until(lambda e: e["type"] == "notice")
        ready = b.until(lambda e: e["type"] == "ready")
    finally:
        b.proc.kill()
    assert notice["level"] == "warning" and "gpt-9" in notice["text"]
    assert not any("set" in c for c in b.calls()), "dsh's default model was changed"
    assert model_name(ready["model"]) != "gpt-9"


# --- AGT-62: the run's DeepSeek Harness home ------------------------------------------------------------

def test_agt62_the_runs_dsh_home_is_kept_on_the_host_until_the_run_is_deleted_for_good(machine, sb):
    """AGT-62: ~/.dsh is the run's own, kept by the agent service as the run's home copy (AGS-02:
    ~/.local/state/claude-sandbox/agent/homes/deepseek/<RUN_ID>) across its starts, and gone once the
    run is deleted for good (AGT-79, AGS-05); nothing at deepseek-home/<RUN_ID>, where it was before."""
    deepseek(machine)
    done = machine.run("--chat", "--run-id", "0a1b2c").ok()
    home = sb.home / ".local/state/claude-sandbox/agent/homes/deepseek/0a1b2c"
    assert done.bind_of("/home/node/.dsh") == str(home), done.binds
    assert not (sb.home / ".local/state/claude-sandbox/deepseek-home").exists(), "AGT-62: a home where the agent kept it before"
    (home / "sandbox-session").write_text("session-1")
    done = machine.run("--chat", "--resume", "0a1b2c").ok()
    assert done.bind_of("/home/node/.dsh") == str(home) and (home / "sandbox-session").read_text() == "session-1"
    from interfaces.driver.host import agents
    assert agents.forget_run("0a1b2c", sb._env({})) == []
    assert not home.exists()
