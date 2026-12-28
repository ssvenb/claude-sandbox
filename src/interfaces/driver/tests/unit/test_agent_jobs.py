"""src/interfaces/driver/host/agent_jobs.py: the agent service's jobs, an agent's commands on this machine (its CLI
signed in through the link it prints and the code, its suggestions, its models) and its hooks outside a run
(after_sign_in, forget_run); and the polling service's, a plugin's `suggest`, with the group's repos and the entry's
authentication filled in (TOK-41)."""
import io
import json
import os
import subprocess
import sys

import pytest

from common.host import Die
from interfaces.agent.host import agents as agent_interface
from interfaces.driver.host import agent_jobs
from interfaces.plugin.host import plugins as plugin_interface
from support import sign_ins
from support.harness import REPO

# The job command (views.py job KIND ARG…) over agents of the test's own.
JOB = """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv.pop(1))
from interfaces.agent.host import agents
agents.ROOT = Path(sys.argv.pop(1))
from interfaces.driver.host import agent_jobs, jobs
sys.path.insert(0, sys.argv.pop(1))
from support import sign_ins
agent_jobs.agent_command = sign_ins.agent_command
sys.exit(jobs.main(["job", *sys.argv[1:]]))
"""


@pytest.fixture
def agent(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SANDBOX_SETTINGS_DIR", raising=False)
    (tmp_path / "home/.a").mkdir(parents=True)
    monkeypatch.setattr(agent_jobs, "agent_command", sign_ins.agent_command)
    return signing_agent


@pytest.fixture
def login(tmp_path):
    """Agent a's login file of the user."""
    return tmp_path / "home/.a/login.json"


@pytest.fixture
def sign_in(agent, tmp_path):
    """sign_in(name, code): the sign-in's job, a process of its own handed `code`: its status, the JSON values it
    answered, its complaint."""
    def run(name, code="good"):
        done = subprocess.run([sys.executable, "-c", JOB, str(REPO / "src"), str(tmp_path / "agents"), str(REPO / "tests"), "agent-sign-in", name],
                              input=f"{code}\n", capture_output=True, text=True, timeout=60)
        return done.returncode, [json.loads(line) for line in done.stdout.splitlines()], done.stderr.strip()
    return run


def agent_py(tmp_path, name, body):
    """Agent `name`'s agent.py: `body`, the lines of its register(api); `here(f)` a file beside it."""
    lines = "\n".join(f"    {line}" for line in body.splitlines())
    (tmp_path / f"agents/{name}/agent.py").write_text(
        f"import os\ndef here(f):\n    return os.path.join(os.path.dirname(__file__), f)\ndef register(api):\n{lines}\n")


# --- the sign-in (AGS-11) ------------------------------------------------------------------------------

LINK = "https://claude.com/x?a=1"


def test_an_agents_sign_in_gives_the_link_and_signs_in_with_its_code(sign_in):
    """The link as it is printed, out of its hyperlink; then what failed of the follow-up ("": nothing)."""
    assert sign_in("a") == (0, [{"link": LINK}, ""], "")
    status, said, why = sign_in("a", "bad")
    assert (status, said, why) == (1, [{"link": LINK}], "Bad code")


def test_USR_23_the_login_is_in_the_users_file_beside_what_else_it_has_theirs_alone(sign_in, login):
    login.write_text('{"token": "old", "other": 1}')
    assert sign_in("a", "bad")[0] == 1 and json.loads(login.read_text()) == {"token": "old", "other": 1}
    assert sign_in("a")[0] == 0 and json.loads(login.read_text()) == {"token": "new", "other": 1}
    assert login.stat().st_mode & 0o777 == 0o600 and [p.name for p in login.parent.iterdir()] == ["login.json"]


def test_USR_23_a_sign_in_that_leaves_no_login_or_no_json_has_failed(sign_in, agent, login):
    for leaves, why in (("", "the sign-in left no login"), ("mkdir -p ~/.a; echo nothing >~/.a/login.json", "no JSON object")):
        agent.write_text(f"#!/bin/sh\necho {LINK}\nread c\n{leaves}\nexit 0\n")
        status, said, complaint = sign_in("a")
        assert (status, said) == (1, [{"link": LINK}]) and why in complaint and not login.exists()


def test_USR_23_a_login_file_that_is_a_link_is_left_as_it_is(sign_in, login, tmp_path):
    (tmp_path / "elsewhere").write_text("{}")
    login.symlink_to(tmp_path / "elsewhere")
    status, _, why = sign_in("a")
    assert status == 1 and "is a link" in why and (tmp_path / "elsewhere").read_text() == "{}"


def test_SBX_58_what_the_build_prints_comes_before_the_link(sign_in, tmp_path, monkeypatch):
    monkeypatch.setenv("PLAYED", str(tmp_path))
    (tmp_path / "build").write_text("Step 1\n")
    assert sign_in("a") == (0, [{"building": "Step 1\n"}, {"link": LINK}, ""], "")


def test_AGS_16_the_login_is_where_this_machines_settings_have_the_config_directory(agent, tmp_path, monkeypatch):
    manifest = {"signedIn": ["cli"], "settings": [{"key": "dir", "env": "A_DIR", "scope": "system"}],
                "userFiles": [{"env": "A_DIR", "default": "~/.a", "kind": "directory", "writes": ["login.json"]}, {"default": "~/.a.json", "kind": "file"}]}
    assert agent_jobs._login("a", manifest) == (tmp_path / "home/.a/login.json", ".a/login.json")
    (tmp_path / "home/.config/claude-sandbox").mkdir(parents=True)
    (tmp_path / "home/.config/claude-sandbox/settings.json").write_text(json.dumps({"agents": {"a": {"dir": "~/else"}}}))
    assert agent_jobs._login("a", manifest) == (tmp_path / "home/else/login.json", ".a/login.json")
    with pytest.raises(Die, match="no login file"):
        agent_jobs._login("a", {"userFiles": [{"default": "~/.a", "kind": "directory"}]})


@pytest.mark.parametrize("code", ["", "  "])
def test_a_sign_in_takes_a_code(sign_in, code):
    assert sign_in("a", code) == (1, [{"link": LINK}], "no code")


@pytest.mark.parametrize("name", ["b", "nope", "../agents/b", ""])
def test_an_agent_without_a_sign_in_says_so(agent, name, tmp_path):
    with pytest.raises(Die, match="has no suggestions"):
        agent_jobs._command(name, "suggest", "suggestions")
    with pytest.raises(Die, match="has no sign-in"):
        agent_jobs._in_a_container(name, "signIn", "sign-in", agent_jobs.Login(tmp_path, "x"))


def test_a_sign_in_that_prints_no_link_says_what_it_printed(sign_in, agent):
    agent.write_text("#!/bin/sh\necho 'Already signed in'\n")
    status, said, why = sign_in("a")
    assert (status, said) == (1, []) and why.endswith("cli login gave no link: Already signed in")


def test_a_sign_in_that_fails_without_a_word_says_it_failed(sign_in, agent):
    agent.write_text("#!/bin/sh\necho https://x\nread c\nexit 1\n")
    assert sign_in("a") == (1, [{"link": "https://x"}], "the sign-in failed")


def test_an_agents_command_is_a_list_of_strings(agent, tmp_path):
    for command in ("cli login", [], ["cli", 1]):
        (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signIn": command}))
        with pytest.raises(Die, match="has no sign-in"):
            agent_jobs._in_a_container("a", "signIn", "sign-in", agent_jobs.Login(tmp_path, "x"))


# --- after_sign_in (AGS-12) ----------------------------------------------------------------------------

RAN = "api.after_sign_in(lambda: open(here('ran'), 'a').write('ran\\n'))"


def test_an_agents_sign_in_runs_its_after_sign_in_hooks_once_signed_in(sign_in, tmp_path):
    """AGT-78: once the sign-in succeeded, not before; each in its order."""
    agent_py(tmp_path, "a", f"{RAN}\napi.after_sign_in(lambda: open(here('ran'), 'a').write('and again\\n'))")
    assert sign_in("a", "bad")[0] == 1
    assert not (tmp_path / "agents/a/ran").exists()
    assert sign_in("a") == (0, [{"link": LINK}, ""], "")
    assert (tmp_path / "agents/a/ran").read_text() == "ran\nand again\n"


@pytest.mark.parametrize("fails, why", [("(_ for _ in ()).throw(RuntimeError('no login'))", "no login"), ("1 / 0", "division by zero"),
                                        ("(_ for _ in ()).throw(RuntimeError())", "its hook failed without saying why")])
def test_an_after_sign_in_hook_that_fails_leaves_the_agent_signed_in_and_is_said(sign_in, tmp_path, fails, why):
    """AGT-81, WEB-277 (#392): the sign-in done, the failing hook's report, naming the agent and why, is its answer."""
    agent_py(tmp_path, "a", f"api.after_sign_in(lambda: {fails})")
    assert sign_in("a") == (0, [{"link": LINK}, f"a: the after-sign-in hook failed: {why}"], "")


@pytest.mark.parametrize("bash", ["after-sign-in.sh", "home.sh"])
def test_an_agent_with_a_bash_host_side_runs_no_follow_up(sign_in, tmp_path, bash):
    """AGT-83: the agent is refused, its file never run, and the follow-up reported as failed."""
    (tmp_path / f"agents/a/{bash}").write_text('touch "${0%/*}/ran"\n')
    agent_py(tmp_path, "a", RAN)
    status, [_, failed], _ = sign_in("a")
    assert status == 0 and f"Agent 'a' has a {bash}" in failed and not (tmp_path / "agents/a/ran").exists()


def test_what_a_follow_up_hook_prints_is_no_answer_of_the_jobs(sign_in, tmp_path):
    """SVC-46: its standard output is the job's standard error."""
    agent_py(tmp_path, "a", "api.after_sign_in(lambda: (print('from the hook', flush=True), os.system('echo from what it starts')))")
    assert sign_in("a") == (0, [{"link": LINK}, ""], "from the hook\nfrom what it starts")


# --- whether it is signed in, what it suggests -----------------------------------------------------------

def test_an_agents_sign_in_check_is_its_signed_in_command_exiting_0_with_the_login(agent, tmp_path, login, monkeypatch):
    """AGS-16, AGS-17: without a login file no container is asked for; with one the command has it at its default place."""
    manifest = json.loads((tmp_path / "agents/a/agent.json").read_text())
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({**manifest, "signedIn": ["cli", "status"]}))
    agent.write_text("#!/bin/sh\ngrep -q good ~/.a/login.json\n")
    with monkeypatch.context() as m:
        m.setattr(agent_jobs, "agent_command", None)
        assert agent_jobs.signed_in("a") is False
    login.write_text('"lapsed"')
    assert agent_jobs.signed_in("a") is False
    login.write_text('"good"')
    assert agent_jobs.signed_in("a") is True
    with pytest.raises(Die, match="no login file"):
        agent_jobs.signed_in("b")


@pytest.fixture
def suggesting(agent, tmp_path, monkeypatch):
    """Agent a suggests with `cli suggest`, run in its directory, with its system settings."""
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({
        "suggest": ["cli", "suggest"], "settings": [{"key": "dir", "env": "A_DIR", "scope": "system"}]}))
    monkeypatch.setenv("SANDBOX_SETTINGS_DIR", str(tmp_path))  # its settings.json (SET-31)
    (tmp_path / "settings.json").write_text(json.dumps({"agents": {"a": {"dir": "/x"}}}))
    agent.write_text("#!/bin/sh\nprintf '{\"servers\": [\"%s\", \"%s\"], \"connectors\": \"not signed in\"}' \"$A_DIR\" \"$(basename \"$PWD\")\"\n")
    return agent


def test_an_agents_suggestions_are_what_its_command_prints(suggesting):
    assert agent_jobs.suggest("a") == {"servers": ["/x", "a"], "connectors": "not signed in"}


def test_suggestions_that_are_not_lists_of_names_are_refused(suggesting):
    suggesting.write_text("#!/bin/sh\necho '{\"servers\": [1]}'\n")
    with pytest.raises(Die, match="gave no suggestions"):
        agent_jobs.suggest("a")
    suggesting.write_text("#!/bin/sh\necho oops; exit 1\n")
    with pytest.raises(Die, match="gave no suggestions: oops"):
        agent_jobs.suggest("a")


def test_an_agent_without_suggestions_says_so(agent):
    with pytest.raises(Die, match="has no suggestions"):
        agent_jobs.suggest("a")


# --- a run gone for good (AGT-79, AGS-12) ----------------------------------------------------------------

def test_the_agents_there_are_are_those_with_a_manifest_that_is_one(agent, tmp_path):
    (tmp_path / "agents/c").mkdir()  # no manifest: no agent
    for name, text in (("d", "{"), ("e", "[]")):
        (tmp_path / f"agents/{name}").mkdir()
        (tmp_path / f"agents/{name}/agent.json").write_text(text)
    assert agent_jobs.agents() == ["a", "b"]


def test_a_run_gone_for_good_runs_the_agents_forget_run_hooks_with_its_id(agent, tmp_path):
    """#86, AGT-79: what an agent keeps of a run on this machine goes once the run does: its forget_run hooks, handed
    the RUN_ID, in the job's environment. An agent that keeps nothing of a run has none."""
    agent_py(tmp_path, "a", "api.forget_run(lambda run_id: open(here('forgot'), 'w').write(run_id + ' ' + os.environ['HOME']))")
    agent_jobs.forget("a", "0a1b2c")
    assert (tmp_path / "agents/a/forgot").read_text() == f"0a1b2c {tmp_path / 'home'}"
    agent_jobs.forget("b", "0a1b2c")


def test_a_forget_run_hook_that_fails_says_why(agent, tmp_path):
    """AGT-81: its message, which the agent service names the agent with."""
    agent_py(tmp_path, "a", "def fail(run_id):\n    raise OSError('files owned by root')\napi.forget_run(fail)")
    with pytest.raises(Die, match="^files owned by root$"):
        agent_jobs.forget("a", "0a1b2c")
    with pytest.raises(Die, match="there is no agent 'nope'"):
        agent_jobs.forget("nope", "0a1b2c")


def test_an_agent_with_a_bash_forget_run_is_refused(agent, tmp_path):
    """AGT-83: its forget-run.sh never runs; the failure names the file."""
    (tmp_path / "agents/a/forget-run.sh").write_text('touch "${0%/*}/ran"\n')
    with pytest.raises(Die, match=r"Agent 'a' has a forget-run.sh \(agents/a/forget-run.sh\), which the sandbox does not run"):
        agent_jobs.forget("a", "0a1b2c")
    assert not (tmp_path / "agents/a/ran").exists()


# --- a group's models (WEB-188, WEB-189) -------------------------------------------------------------------

@pytest.fixture
def listing(agent, tmp_path, monkeypatch):
    """Agent a takes a model and lists them with `cli models`, run in its directory with the group's
    settings: its profile's token (A_AUTH, an authentication's name), its system setting (A_DIR)."""
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({
        "takes": ["model"], "models": ["cli", "models"],
        "settings": [{"key": "auth", "scope": "profile", "env": "A_AUTH", "type": "auth", "auth": "a-token"},
                     {"key": "dir", "scope": "system", "env": "A_DIR"}]}))
    (tmp_path / "settings.json").write_text(json.dumps({"groups": ["work", "other"], "agents": {"a": {
        "dir": "/x", "profiles": [{"name": "p", "auth": "tok"}]}}}))
    (tmp_path / "groups").mkdir()
    (tmp_path / "groups/work.json").write_text(json.dumps({"agent": "a", "agentProfile": "p"}))
    (tmp_path / "groups/other.json").write_text(json.dumps({"agent": "b"}))
    for name, value in (("SANDBOX_SETTINGS_DIR", tmp_path), ("A_AUTH", "yours")):  # settings.json, groups/, auth.json (SET-31)
        monkeypatch.setenv(name, str(value))
    agent.write_text("#!/bin/sh\nprintf '{\"models\": [{\"id\": \"%s\", \"name\": \"%s\"}, {\"id\": \"%s\"}, {\"no\": 1}]}' "
                     "\"$A_AUTH\" \"$A_DIR\" \"$(basename \"$PWD\")-$(test -d \"$SANDBOX_SETTINGS_DIR/groups\" && echo settings-dir)\"\n")
    return agent


def test_a_groups_models_are_what_its_agents_command_lists_with_the_groups_settings(listing):
    """WEB-188: the group's profile's token (by name: the hook reads it), not one of the executor's environment's."""
    assert agent_jobs.models("a", "work") == {
        "agent": "a", "models": [{"id": "tok", "name": "/x"}, {"id": "a-settings-dir", "name": "a-settings-dir"}]}


def test_a_groups_models_that_cannot_be_listed_say_why(listing):
    """WEB-189: what the hook said, else that it said nothing usable."""
    listing.write_text("#!/bin/sh\necho '{\"error\": \"no credential\"}'\n")
    assert agent_jobs.models("a", "work") == {"agent": "a", "error": "no credential"}
    listing.write_text("#!/bin/sh\necho 'sk-secret' >&2; exit 2\n")
    assert agent_jobs.models("a", "work") == {"agent": "a", "error": f"{listing} models listed no models (exit status 2)"}
    listing.write_text("#!/bin/sh\necho not json\n")
    assert "cannot list the models" in agent_jobs.models("a", "work")["error"]


def test_an_agent_that_takes_no_model_is_not_the_groups_or_a_group_there_is_not_lists_none(listing):
    with pytest.raises(Die, match="the b agent takes no model"):
        agent_jobs.models("b", "other")
    with pytest.raises(Die, match="the agent of the project group work is a, not b"):
        agent_jobs.models("b", "work")
    with pytest.raises(Die, match="No project group 'gone'"):
        agent_jobs.models("a", "gone")


def test_WEB_189_a_group_whose_profile_there_is_not_says_so(listing, monkeypatch):
    monkeypatch.setattr(agent_jobs.config, "load_group_agent", lambda env, group: (_ for _ in ()).throw(Die("names the profile 'gone'")))
    assert agent_jobs.models("a", "work") == {"agent": "a", "error": "names the profile 'gone'"}


# --- a plugin's suggest (POLL-45, TOK-41) --------------------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    plugins, config = tmp_path / "plugins", tmp_path / "config"
    projects = config / "claude-sandbox/projects"  # the settings directory's (SET-31)
    (plugins / "p").mkdir(parents=True)
    (plugins / "git").mkdir()
    projects.mkdir(parents=True)
    (plugins / "git/plugin.json").write_text(json.dumps({"enabledBy": "settings", "settings": [
        {"key": "repo", "env": "REPO_URL", "type": "string"}]}))
    (plugins / "p/plugin.json").write_text(json.dumps({
        "suggest": "s.sh", "authTypes": {"x": {"required": ["id"], "optional": [], "secrets": []}},
        "settings": [{"key": "tokens", "scope": "role", "type": "list",
                      "kinds": {"x": {"env": "X_AUTH", "fills": {"id": "X_ID"}}}}]}))
    script = plugins / "p/s.sh"
    script.write_text('#!/bin/sh\nprintf \'{"asked": %s, "id": "%s"}\' "$(cat)" "${X_ID:-}"\n')
    script.chmod(0o755)
    for name, group, repo in (("a", "work", "https://github.com/o/a"), ("b", "work", None), ("c", "home", "https://github.com/o/c")):
        (projects / f"{name}.json").write_text(json.dumps({"group": group, **({"plugins": {"git": {"repo": repo}}} if repo else {})}))
    (config / "claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    auth = config / "claude-sandbox/auth.json"
    auth.write_text(json.dumps({"bot": {"type": "x", "id": "42"}}))
    auth.chmod(0o600)
    monkeypatch.setattr(plugin_interface, "ROOT", plugins)  # the checkout's, for this test (SEC-28)
    monkeypatch.setattr(agent_interface, "ROOT", tmp_path / "agents")
    for name in list(os.environ):  # this process's as the user's executor's
        monkeypatch.delenv(name)
    for name, value in (("SANDBOX_SETTINGS_DIR", config / "claude-sandbox"), ("HOME", tmp_path), ("PATH", "/usr/bin:/bin"), ("X_ID", "the executor's")):
        monkeypatch.setenv(name, str(value))

    def suggested(name, value, group="work"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(value)))
        return agent_jobs.plugin_suggest(name, group)
    return suggested


def test_it_is_asked_with_the_groups_repos_and_the_entrys_authentication(world):
    assert world("p", {"kind": "x", "auth": "bot"}) == {
        "asked": {"group": "work", "repos": ["https://github.com/o/a"], "value": {"kind": "x", "auth": "bot"}}, "id": "42"}


def test_an_authentication_that_is_none_is_said_and_nothing_of_the_executors_is_handed_over(world):
    got = world("p", {"kind": "x", "auth": "ghost"})
    assert got["id"] == "" and "No authentication 'ghost'" in got["error"]


@pytest.mark.parametrize("name", ["git", "nope", "../p"])
def test_a_plugin_without_suggest_says_so(world, name):
    with pytest.raises(Die, match="suggests nothing"):
        world(name, None)


@pytest.mark.parametrize("body, why", [("exit 3", "suggested nothing: "), ("echo '[]'; echo why >&2", r"suggested nothing: \[\]\nwhy")])
def test_a_program_that_suggests_nothing_a_page_can_read_says_what_it_printed(world, tmp_path, body, why):
    (tmp_path / "plugins/p/s.sh").write_text(f"#!/bin/sh\n{body}\n")
    with pytest.raises(Die, match=f"plugin 'p' {why}"):
        world("p", None)


@pytest.mark.parametrize("given", ["absolute", "relative", "unset"])
def test_it_is_handed_the_settings_directory_as_an_absolute_path(world, tmp_path, monkeypatch, given):
    """AUTH-24 (#390): where an entry without `fills` would be read from."""
    (tmp_path / "plugins/p/s.sh").write_text('#!/bin/sh\ncat >/dev/null; printf \'{"dir": "%s"}\' "${SANDBOX_SETTINGS_DIR:-}"\n')
    monkeypatch.chdir(tmp_path)
    expected = os.environ["SANDBOX_SETTINGS_DIR"]
    if given == "relative":
        monkeypatch.setenv("SANDBOX_SETTINGS_DIR", "config/claude-sandbox")
    elif given == "unset":
        monkeypatch.delenv("SANDBOX_SETTINGS_DIR")
        expected = str(tmp_path / ".config/claude-sandbox")
    assert world("p", None) == {"dir": expected}
