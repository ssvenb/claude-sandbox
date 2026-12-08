"""src/interfaces/driver/host/agents.py: an agent's hooks, run for a driver: its CLI signed in on
this machine through the link it prints and the code, its follow-up, its suggestions."""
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


def test_an_agents_sign_in_runs_its_after_sign_in_sh_once_signed_in(agent, tmp_path):
    (tmp_path / "agents/a/after-sign-in.sh").write_text('echo "$0" >> "${0%/*}/ran"\n')
    signin.sign_in("a")
    with pytest.raises(signin.HookFailed, match="Bad code"):
        signin.sign_in_code("a", "bad")
    assert not (tmp_path / "agents/a/ran").exists()
    signin.sign_in("a")
    signin.sign_in_code("a", "good")
    assert (tmp_path / "agents/a/ran").read_text() == f"{tmp_path}/agents/a/after-sign-in.sh\n"


def test_an_after_sign_in_sh_that_fails_leaves_the_agent_signed_in(agent, tmp_path):
    (tmp_path / "agents/a/after-sign-in.sh").write_text("exit 1\n")
    signin.sign_in("a")
    signin.sign_in_code("a", "good")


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
    monkeypatch.setenv("SANDBOX_SETTINGS_FILE", str(tmp_path / "settings.json"))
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
    """after_sign_in, for a driver that signed in some other way: the agent's after-sign-in.sh, if any."""
    assert signin.after_sign_in("a") is False  # none
    (tmp_path / "agents/a/after-sign-in.sh").write_text('echo ran > "${0%/*}/ran"\n')
    assert signin.after_sign_in("a") is True and (tmp_path / "agents/a/ran").read_text() == "ran\n"
    (tmp_path / "agents/a/after-sign-in.sh").write_text("exit 3\n")
    assert signin.after_sign_in("a") is False
    assert signin.after_sign_in("nope") is False and signin.after_sign_in("../agents/a") is False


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

def test_a_run_gone_for_good_runs_each_agents_forget_run_sh_with_its_id(agent, tmp_path):
    """#86: what an agent keeps of a run on this machine (its home copy) goes once the run does."""
    (tmp_path / "agents/a/forget-run.sh").write_text('echo "$RUN_ID" > "${0%/*}/forgot"\n')
    (tmp_path / "agents/b/forget-run.sh").write_text('echo "$RUN_ID" > "${0%/*}/forgot"\n')
    (tmp_path / "agents/c").mkdir()  # no manifest: no agent
    (tmp_path / "agents/c/forget-run.sh").write_text('echo "$RUN_ID" > "${0%/*}/forgot"\n')
    pinned = tmp_path / "home/.local/state/claude-sandbox/runs/0a1b2c.json"  # the agent and profile it started with (SET-54)
    pinned.parent.mkdir(parents=True)
    pinned.write_text("{}")
    assert signin.forget_run("0a1b2c", {**os.environ, "HOME": str(tmp_path / "home")}) == []
    assert [(tmp_path / f"agents/{n}/forgot").read_text() for n in "ab"] == ["0a1b2c\n"] * 2
    assert not (tmp_path / "agents/c/forgot").exists() and not pinned.exists()


def test_a_forget_run_sh_that_fails_says_why_and_the_others_still_run(agent, tmp_path):
    (tmp_path / "agents/a/forget-run.sh").write_text("echo 'files owned by root' >&2; exit 1\n")
    (tmp_path / "agents/b/forget-run.sh").write_text('touch "${0%/*}/forgot"\n')
    assert signin.forget_run("0a1b2c") == ["a: files owned by root"]
    assert (tmp_path / "agents/b/forgot").exists()


@pytest.mark.parametrize("run_id", ["", "../x", "0A1B2C", "0a1b2c/..", None, "0a1b2"])
def test_only_a_run_id_is_forgotten(agent, tmp_path, run_id):
    """It ends up in a path the hooks delete."""
    (tmp_path / "agents/a/forget-run.sh").write_text('touch "${0%/*}/forgot"\n')
    with pytest.raises(signin.HookFailed, match="not a run id"):
        signin.forget_run(run_id)
    assert not (tmp_path / "agents/a/forgot").exists()
