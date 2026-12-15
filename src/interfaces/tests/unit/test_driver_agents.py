"""src/interfaces/driver/host/agents.py: an agent's hooks, run for a driver: its CLI signed in on
this machine through the link it prints and the code, its follow-up (its agent.py's after_sign_in),
its suggestions, what it drops of a run gone for good (its forget_run)."""
import json
import os
import subprocess

import pytest

from interfaces.driver.host import agents as signin


@pytest.fixture
def agent(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(signin, "_signing_in", {})
    return signing_agent


def test_an_agents_sign_in_gives_the_link_and_takes_back_its_code(agent):
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    with pytest.raises(signin.HookFailed, match="Bad code"):
        signin.sign_in_code("a", "bad")
    with pytest.raises(signin.NoSignIn, match="no sign-in under way"):
        signin.sign_in_code("a", "good")
    signin.sign_in("a")
    signin.sign_in_code("a", " good ")
    assert signin._signing_in == {}


def test_a_sign_in_started_again_drops_the_one_under_way(agent):
    signin.sign_in("a")
    first = signin._signing_in["a"]
    signin.sign_in("a")
    assert first.wait(5) != 0 and signin._signing_in["a"] is not first
    signin.sign_in_code("a", "good")


@pytest.mark.parametrize("code", [None, "", "  ", 7])
def test_a_sign_in_takes_a_code(agent, code):
    with pytest.raises(signin.HookFailed, match="no code"):
        signin.sign_in_code("a", code)


@pytest.mark.parametrize("name", ["b", "nope", "../a", "", None])
def test_an_agent_without_a_sign_in_says_so(agent, name):
    with pytest.raises(signin.HookFailed, match="has no sign-in"):
        signin.sign_in(name)


def test_a_sign_in_that_prints_no_link_says_what_it_printed(agent):
    agent.write_text("#!/bin/sh\necho 'Already signed in'\n")
    with pytest.raises(signin.HookFailed, match="cli login gave no link:\nAlready signed in"):
        signin.sign_in("a")


def test_a_sign_in_that_fails_without_a_word_says_it_failed(agent):
    agent.write_text("#!/bin/sh\necho https://x\nread c\nexit 1\n")
    signin.sign_in("a")
    with pytest.raises(signin.HookFailed, match="the sign-in failed"):
        signin.sign_in_code("a", "good")


def test_a_sign_in_that_takes_its_code_and_hangs_is_given_up(agent, monkeypatch):
    signin.sign_in("a")
    proc = signin._signing_in["a"]
    monkeypatch.setattr(proc, "communicate", lambda *_, **__: (_ for _ in ()).throw(subprocess.TimeoutExpired("cli", 60)))
    with pytest.raises(signin.HookFailed, match="did not finish"):
        signin.sign_in_code("a", "good")
    assert proc.wait(5) != 0


def test_a_sign_in_that_cannot_run_says_why(agent, monkeypatch):
    def refuse(*_, **__):
        raise OSError("exec format error")
    monkeypatch.setattr(signin.subprocess, "Popen", refuse)
    with pytest.raises(signin.HookFailed, match="cannot run .*cli: exec format error"):
        signin.sign_in("a")


def agent_py(tmp_path, name, body):
    """Agent `name`'s agent.py: `body`, the lines of its register(api); `here(f)` a file beside it."""
    lines = "\n".join(f"    {line}" for line in body.splitlines())
    (tmp_path / f"agents/{name}/agent.py").write_text(
        f"import os\ndef here(f):\n    return os.path.join(os.path.dirname(__file__), f)\ndef register(api):\n{lines}\n")


RAN = "api.after_sign_in(lambda: open(here('ran'), 'a').write(os.environ.get('WHO', 'ran') + '\\n'))"


def test_an_agents_sign_in_runs_its_after_sign_in_hooks_once_signed_in(agent, tmp_path):
    """AGT-78: once the sign-in succeeded, not before."""
    agent_py(tmp_path, "a", RAN)
    signin.sign_in("a")
    with pytest.raises(signin.HookFailed, match="Bad code"):
        signin.sign_in_code("a", "bad")
    assert not (tmp_path / "agents/a/ran").exists()
    signin.sign_in("a")
    signin.sign_in_code("a", "good")
    assert (tmp_path / "agents/a/ran").read_text() == "ran\n"


def test_an_after_sign_in_hook_that_fails_leaves_the_agent_signed_in(agent, tmp_path):
    """AGT-81: reported as failed (after_sign_in: False), the sign-in done all the same."""
    agent_py(tmp_path, "a", "api.after_sign_in(lambda: 1 / 0)")
    signin.sign_in("a")
    signin.sign_in_code("a", "good")
    assert signin.after_sign_in("a") is False


def test_a_sign_in_gives_what_failed_of_its_follow_up_for_the_warning(agent, tmp_path):
    """WEB-277 (#392): the sign-in done, the failing hook's report is its answer; "" where none failed."""
    signin.sign_in("a")
    assert signin.sign_in_code("a", "good") == ""  # no agent.py
    agent_py(tmp_path, "a", "api.after_sign_in(lambda: (_ for _ in ()).throw(RuntimeError('no login')))")
    signin.sign_in("a")
    said = signin.sign_in_code("a", "good")
    assert said.startswith("a: the after-sign-in hook failed: ") and "no login" in said


def test_a_failing_after_sign_in_hook_is_reported_naming_the_agent_and_the_message(agent, tmp_path, capsys):
    """AGT-81: the report names the agent and the exception's message, not a bare failure."""
    agent_py(tmp_path, "a", "api.after_sign_in(lambda: (_ for _ in ()).throw(RuntimeError('no login')))")
    assert signin.after_sign_in("a") is False
    said = capsys.readouterr().err
    assert "a:" in said and "no login" in said and "after-sign-in" in said


def test_an_agents_sign_in_check_is_its_signed_in_command_exiting_0(agent, tmp_path, monkeypatch):
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signedIn": ["cli", "status"]}))
    agent.write_text('#!/bin/sh\n[ -e "$0.in" ]\n')
    assert signin.signed_in("a") is False
    (tmp_path / "cli.in").touch()
    assert signin.signed_in("a") is True
    with pytest.raises(signin.HookFailed, match="has no sign-in check"):
        signin.signed_in("b")
    monkeypatch.setattr(signin.subprocess, "run", lambda *_, **__: (_ for _ in ()).throw(subprocess.TimeoutExpired("cli", 60)))
    with pytest.raises(signin.HookFailed, match="cannot check the sign-in"):
        signin.signed_in("a")


def test_an_agents_command_is_a_list_of_strings(agent, tmp_path):
    for command in ("cli login", [], ["cli", 1]):
        (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signIn": command}))
        with pytest.raises(signin.HookFailed, match="has no sign-in"):
            signin.sign_in("a")


def test_an_agents_sign_in_finds_its_cli_in_local_bin_off_the_path(agent, tmp_path, monkeypatch):
    (tmp_path / ".local/bin").mkdir(parents=True)
    agent.rename(tmp_path / ".local/bin/cli")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    monkeypatch.setenv("HOME", str(tmp_path / "none"))
    with pytest.raises(signin.HookFailed, match="cli is not installed on the server"):
        signin.sign_in("a")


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
    assert signin.suggest("a") == {"servers": ["/x", "a"], "connectors": "not signed in"}


def test_suggestions_that_are_not_lists_of_names_are_refused(suggesting):
    suggesting.write_text("#!/bin/sh\necho '{\"servers\": [1]}'\n")
    with pytest.raises(signin.HookFailed, match="gave no suggestions"):
        signin.suggest("a")
    suggesting.write_text("#!/bin/sh\necho oops; exit 1\n")
    with pytest.raises(signin.HookFailed, match="gave no suggestions:\noops"):
        signin.suggest("a")


def test_an_agent_without_suggestions_says_so(agent):
    with pytest.raises(signin.HookFailed, match="has no suggestions"):
        signin.suggest("a")


def test_the_follow_up_runs_alone_and_says_whether_it_did(agent, tmp_path):
    """after_sign_in, for a driver that signed in some other way: the agent's after_sign_in hooks, if
    any (AGT-78), each in its order, in a process of their own with the environment given; whether
    they ran and succeeded (AGT-81)."""
    assert signin.after_sign_in("a") is False  # no agent.py
    agent_py(tmp_path, "a", "api.on_start(lambda run: None)")
    assert signin.after_sign_in("a") is False  # none registered
    agent_py(tmp_path, "a", f"{RAN}\napi.after_sign_in(lambda: open(here('ran'), 'a').write(str(os.getpid()) + '\\n'))")
    assert signin.after_sign_in("a", {**os.environ, "WHO": "scheduler"}) is True
    first, pid = (tmp_path / "agents/a/ran").read_text().splitlines()
    assert first == "scheduler" and int(pid) != os.getpid()
    agent_py(tmp_path, "a", "api.after_sign_in(lambda: (_ for _ in ()).throw(RuntimeError('no login')))")
    assert signin.after_sign_in("a") is False
    assert signin.after_sign_in("nope") is False and signin.after_sign_in("../agents/a") is False


@pytest.mark.parametrize("bash", ["after-sign-in.sh", "home.sh"])
def test_an_agent_with_a_bash_host_side_runs_no_follow_up(agent, tmp_path, bash):
    """AGT-83: the agent is refused, its file never run, and the follow-up reported as failed."""
    (tmp_path / f"agents/a/{bash}").write_text('touch "${0%/*}/ran"\n')
    agent_py(tmp_path, "a", RAN)
    assert signin.after_sign_in("a") is False
    assert not (tmp_path / "agents/a/ran").exists()


def test_a_hook_runs_in_the_environment_it_is_given(agent, tmp_path):
    """A driver may hand its own (a scheduler's, say), else the process's is used."""
    (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signedIn": ["cli"]}))
    agent.write_text('#!/bin/sh\n[ "$WHO" = scheduler ]\n')
    import os
    assert signin.signed_in("a") is False
    assert signin.signed_in("a", {**os.environ, "WHO": "scheduler"}) is True


def test_a_refusal_is_the_interfaces_own():
    """What a driver catches: a HookFailed is a Die, and NoSignIn one of them."""
    assert issubclass(signin.NoSignIn, signin.HookFailed) and issubclass(signin.HookFailed, signin.Die)


# --- a run gone for good ------------------------------------------------------------------------------

FORGOT = "api.forget_run(lambda run_id: open(here('forgot'), 'w').write(run_id + ' ' + os.environ['HOME'] + '\\n'))"


def test_a_run_gone_for_good_runs_each_agents_forget_run_hooks_with_its_id(agent, tmp_path):
    """#86, AGT-79: what an agent keeps of a run on this machine (its home copy) goes once the run
    does: every agent's forget_run hooks, handed the RUN_ID, in the environment given."""
    agent_py(tmp_path, "a", FORGOT)
    agent_py(tmp_path, "b", FORGOT)
    (tmp_path / "agents/c").mkdir()  # no manifest: no agent
    agent_py(tmp_path, "c", FORGOT)
    (tmp_path / "agents/d").mkdir()  # an agent that keeps nothing of a run: no hook
    (tmp_path / "agents/d/agent.json").write_text("{}")
    agent_py(tmp_path, "d", "api.on_start(lambda run: None)")
    pinned = tmp_path / "home/.local/state/claude-sandbox/runs/0a1b2c.json"  # the agent and profile it started with (SET-54)
    pinned.parent.mkdir(parents=True)
    pinned.write_text("{}")
    home = str(tmp_path / "home")
    assert signin.forget_run("0a1b2c", {**os.environ, "HOME": home}) == []
    assert [(tmp_path / f"agents/{n}/forgot").read_text() for n in "ab"] == [f"0a1b2c {home}\n"] * 2
    assert not (tmp_path / "agents/c/forgot").exists() and not pinned.exists()


def test_a_forget_run_hook_that_fails_says_why_and_the_others_still_run(agent, tmp_path):
    """AGT-81: "<agent>: why", the run deleted all the same."""
    agent_py(tmp_path, "a", "def fail(run_id):\n    raise OSError('files owned by root')\napi.forget_run(fail)")
    agent_py(tmp_path, "b", FORGOT)
    assert signin.forget_run("0a1b2c") == ["a: files owned by root"]
    assert (tmp_path / "agents/b/forgot").exists()


def test_an_agent_with_a_bash_forget_run_is_refused_and_the_others_still_run(agent, tmp_path):
    """AGT-83: its forget-run.sh never runs; the failure names the file."""
    (tmp_path / "agents/a/forget-run.sh").write_text('touch "${0%/*}/ran"\n')
    agent_py(tmp_path, "b", FORGOT)
    assert signin.forget_run("0a1b2c") == [
        "a: Agent 'a' has a forget-run.sh (agents/a/forget-run.sh), which the sandbox does not run: "
        "an agent's host side is its agent.py."]
    assert not (tmp_path / "agents/a/ran").exists() and (tmp_path / "agents/b/forgot").exists()


@pytest.mark.parametrize("run_id", ["", "../x", "0A1B2C", "0a1b2c/..", None, "0a1b2"])
def test_only_a_run_id_is_forgotten(agent, tmp_path, run_id):
    """It ends up in a path the hooks delete."""
    agent_py(tmp_path, "a", FORGOT)
    with pytest.raises(signin.HookFailed, match="not a run id"):
        signin.forget_run(run_id)
    assert not (tmp_path / "agents/a/forgot").exists()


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
    """WEB-188: the group's profile's token (by name: the hook reads it), not one of your environment's."""
    assert signin.models("work") == {"agent": "a", "models": [{"id": "tok", "name": "/x"}, {"id": "a-settings-dir", "name": "a-settings-dir"}]}


def test_a_groups_models_that_cannot_be_listed_say_why(listing):
    """WEB-189: what the hook said, else that it said nothing usable."""
    listing.write_text("#!/bin/sh\necho '{\"error\": \"no credential\"}'\n")
    assert signin.models("work") == {"agent": "a", "error": "no credential"}
    listing.write_text("#!/bin/sh\necho 'sk-secret' >&2; exit 2\n")
    assert signin.models("work") == {"agent": "a", "error": f"{listing} models listed no models (exit status 2)"}
    listing.write_text("#!/bin/sh\necho not json\n")
    assert "cannot list the models" in signin.models("work")["error"]


def test_an_agent_that_takes_no_model_or_a_group_there_is_not_lists_none(listing):
    with pytest.raises(signin.HookFailed, match="the b agent takes no model"):
        signin.models("other")
    with pytest.raises(signin.Die, match="No project group 'gone'"):
        signin.models("gone")
