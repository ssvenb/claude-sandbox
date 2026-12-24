"""src/interfaces/driver/host/run_jobs.py: a run's jobs that run a plugin's or an agent's code, each with the run's
environment: a provider's token and a timed credential's mint for the credentials service (CRED-06, CRED-11), a route's
provider for the credential proxy (CPX-03), a page command and a page server for the sandbox service (SBX-22..SBX-25)."""
import io
import json
import os
import sys

import pytest

from common.host import Die
from interfaces.driver.host import run_jobs
from interfaces.plugin.host import api

PROVIDER = """
def mint(request):
    if request.config(".off"):
        return None
    if request.which == "granted":
        return {"token": "t", "reuse": 60}
    return "-".join([request.type, request.which, str(request.without_role), request.config(".k", "none"),
                     request.env["PLUGIN_NAME"], request.repo or "norepo"])
def minted(run):
    return run.env["PLUGIN_NAME"] + "-" + str(run.config(".k"))
def register(api):
    api.provide_token("x", mint, gives=lambda request: not request.config(".off"), answers=["repo", "all", "granted"])
    api.provide_token("y", lambda request: b"bytes")
    api.credential("c", 60, minted)
    api.credential("bytes", 60, lambda run: b"b")
    api.credential("none", 60, lambda run: None)
    api.credential("number", 60, lambda run: 7)
"""


@pytest.fixture
def job_env(sb, monkeypatch):
    """Plugin "provider" in this checkout (sb.roots), and this process's environment the run's, as a
    job of the run's executor's has it."""
    root = sb.tmp / "plugins"
    (root / "provider").mkdir(parents=True)
    (root / "provider/plugin.json").write_text("{}")
    (root / "provider/plugin.py").write_text(PROVIDER)
    sb.roots(plugins_dir=root)

    def make(config):
        for k, v in {"PROJECT_CONFIG_JSON": json.dumps(config), "REPO_URL": "https://github.com/o/r", "RUN_ID": "abc123"}.items():
            monkeypatch.setenv(k, v)
    return make


# --- the credentials service's (CRED-06, CRED-11) ----------------------------------------------------------

def test_the_provide_and_gives_jobs_run_the_providers_code_in_the_runs_configuration(job_env):
    """CRED-11: a provider's mint handed the run's request (its own section, the core's REPO_URL, with a role); its
    token as the credentials service takes it, with the time it may be used again for where it says one; its gives, true
    where it declares none."""
    job_env({"plugins": {"provider": {"k": "v"}}})
    assert run_jobs.provide("provider", "x", "all") == {"token": "x-all-False-v-provider-https://github.com/o/r"}
    assert run_jobs.provide("provider", "x", "granted") == {"token": "t", "reuse": 60}
    assert run_jobs.provide("provider", "y", "repo") == {"token": "bytes"}
    assert run_jobs.gives("provider", "x") is True and run_jobs.gives("provider", "y") is True
    job_env({"plugins": {"provider": {"off": True}}})
    assert run_jobs.provide("provider", "x", "repo") is None and run_jobs.gives("provider", "x") is False
    with pytest.raises(Die, match="provides no z tokens"):
        run_jobs.provide("provider", "z", "repo")
    with pytest.raises(Die, match="Plugin 'nope' has no plugin.py in this checkout"):
        run_jobs.provide("nope", "x", "repo")


def test_a_mint_handed_no_token_asks_for_none_as_the_driver(sb, tmp_path, monkeypatch):
    monkeypatch.delenv("SANDBOX_SERVICE_TOKEN", raising=False)
    run = api.JobRun("provider", tmp_path, sb._env({}))
    for ask in (run.token, run.has_token):
        with pytest.raises(api.TokenError, match="handed no token"):
            ask("github")


def test_the_mint_job_runs_a_timed_credentials_mint_of_a_plugin_or_the_agent(job_env, sb):
    """CRED-06: handed a JobRun of its owner; its text, or None; a value of another type is refused, naming it."""
    job_env({"plugins": {"provider": {"k": "v"}}})
    assert run_jobs.mint("plugin", "provider", "c") == "provider-v"
    assert run_jobs.mint("plugin", "provider", "bytes") == "b" and run_jobs.mint("plugin", "provider", "none") is None
    with pytest.raises(Die, match="timed credential 'number' minted int, not text"):
        run_jobs.mint("plugin", "provider", "number")
    with pytest.raises(Die, match="Plugin 'provider' declares no timed credential 'nope'"):
        run_jobs.mint("plugin", "provider", "nope")
    (sb.tmp / "agents/a").mkdir(parents=True)
    (sb.tmp / "agents/a/agent.json").write_text("{}")
    (sb.tmp / "agents/a/agent.py").write_text("def register(api):\n    api.credential('c', 60, lambda run: run.who)\n")
    sb.roots(agents_dir=sb.tmp / "agents")
    assert run_jobs.mint("agent", "a", "c") == "Agent 'a'"
    with pytest.raises(Die, match="no such owner of a credential: driver"):
        run_jobs.mint("driver", "a", "c")


def test_a_routes_provider_is_handed_its_options_as_data(monkeypatch):
    """CPX-03: the provider's program and the route's options, as JSON on the job's command line."""
    asked = []
    monkeypatch.setattr(run_jobs.provider, "provide", lambda path, options: asked.append((path, options)) or {"headers": {}})
    assert run_jobs.credential_provider("/agents/a/host/credentials.py", '{"home": "/h --x"}') == {"headers": {}}
    assert asked == [("/agents/a/host/credentials.py", {"home": "/h --x"})]


# --- a page command (SBX-22, MIR-07, MIR-13) -----------------------------------------------------------------

@pytest.fixture
def page(sb, monkeypatch):
    """page(name, *arg): plugin "p"'s page command `name` for run abc123, in a mirror of the test's; its commands: `say`
    (which prints what it was run with), `with-arg` (the same, taking an argument), and `sh …` ones that fail."""
    root, mirror = sb.tmp / "plugins", sb.tmp / "mirror"
    (root / "p/host").mkdir(parents=True)
    mirror.mkdir()
    (root / "p/plugin.json").write_text("{}")
    (root / "p/plugin.py").write_text("""
def register(api):
    api.command("say", ["host/say.py", "plain"])
    api.command("with-arg", ["host/say.py", "{arg}"])
    api.command("fails", ["sh", "-c", "echo not this; echo 'fatal: bad object' >&2; exit 3"])
    api.command("fails-quietly", ["sh", "-c", "exit 4"])
    api.command("chats", ["sh", "-c", "echo hello"])
    api.command("reads", ["sh", "-c", "wc -c"])
""")
    (root / "p/host/say.py").write_text(f"#!{sys.executable}\nimport json, os, sys\n"
                                        "print(json.dumps([sys.argv[1:], os.getcwd(), os.environ['WEB_RUN_ID'], os.environ.get('OF_THE_RUN')]))\n")
    (root / "p/host/say.py").chmod(0o755)
    sb.roots(plugins_dir=root)
    monkeypatch.setenv("RUN_ID", "abc123")
    monkeypatch.setenv("OF_THE_RUN", "yes")

    def run(name, *arg, plugin="p"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"mirror": str(mirror)})))
        return run_jobs.page_command(plugin, name, *arg)
    run.mirror = str(mirror)
    return run


def test_a_page_command_runs_in_the_runs_mirror_and_answers_the_json_it_prints(page):
    """SBX-22, MIR-07: in the mirror the job's input names, with the run's environment and its id in WEB_RUN_ID; what it
    reads is nothing of the job's input."""
    assert page("say") == {"ok": [["plain"], page.mirror, "abc123", "yes"]}
    assert page("reads") == {"ok": 0}


@pytest.mark.parametrize("arg", ["src/a b.py", "--exec=x; $(touch y)", ""])
def test_a_page_commands_argument_takes_the_place_of_its_arg_as_data(page, arg):
    assert page("with-arg", arg) == {"ok": [[arg], page.mirror, "abc123", "yes"]}


def test_MIR_13_a_command_there_is_not_or_an_argument_it_does_not_take_runs_nothing(page):
    """MIR-13: answered as not found, saying which, not as a failure: a name the plugin declares none of, an argument for a
    command that takes none, and none for one that takes one."""
    assert page("nope") == {"not_found": "the plugin p declares no page command nope"}
    assert page("say", "x") == {"not_found": "the page command say of the plugin p takes no argument"}
    assert page("with-arg") == {"not_found": "the page command with-arg of the plugin p takes an argument"}


@pytest.mark.parametrize("name, why", [("fails", "^fatal: bad object$"), ("fails-quietly", "^the page command fails-quietly exited with status 4$"),
                                       ("chats", "^the page command chats printed no JSON$")])
def test_a_page_command_that_fails_or_prints_no_json_says_why(page, name, why):
    with pytest.raises(Die, match=why):
        page(name)


# --- a page server (SBX-23, SBX-25) ----------------------------------------------------------------------------

def test_a_page_server_is_the_job_itself_on_the_socket_its_input_names(sb, monkeypatch):
    """SBX-23: the job becomes the plugin's server, so what ends the job ends it: the run's id, its socket, where its pages
    are. One of a plugin that declares none is refused."""
    root, became = sb.tmp / "plugins", []
    for name, line in (("p", "api.server(['host/serve.py', '--fast'])"), ("q", "pass")):
        (root / name).mkdir(parents=True)
        (root / name / "plugin.json").write_text("{}")
        (root / name / "plugin.py").write_text(f"def register(api):\n    {line}\n")
    sb.roots(plugins_dir=root)
    monkeypatch.setattr(run_jobs.os, "execvpe", lambda program, argv, env: became.append((program, argv, env)))
    monkeypatch.setenv("RUN_ID", "abc123")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"socket": "/run/dir/socket"})))
    run_jobs.page_server("p")
    program = f"{root}/p/host/serve.py"
    [(path, argv, env)] = became
    assert (path, argv) == (program, [program, "--fast"])
    assert env == {**os.environ, "WEB_RUN_ID": "abc123", "WEB_SOCKET": "/run/dir/socket", "WEB_BASE": "/plugins/p/abc123"}
    # A run that is deleted, whose environment is nobody's any more: its id is the job's argument (SBX-25).
    became.clear()
    monkeypatch.delenv("RUN_ID")
    run_jobs.page_forget("p", "0a1b2c")
    [(path, _, env)] = became
    assert path == program and env == {**os.environ, "WEB_RUN_ID": "0a1b2c", "WEB_DELETE": "1"} and "WEB_SOCKET" not in env
    with pytest.raises(Die, match="the plugin q declares no page server"):
        run_jobs.page_forget("q", "0a1b2c")
