"""drivers/web/domain/signin.py: an agent's CLI signed in on this machine, through the link it prints and the code."""
import json
import subprocess

import pytest
from domain import errors, signin


@pytest.fixture
def agent(signing_agent, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    monkeypatch.setattr(signin, "signing_in", {})
    return signing_agent


def test_an_agents_sign_in_gives_the_link_and_takes_back_its_code(agent):
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    with pytest.raises(ValueError, match="Bad code"):
        signin.sign_in_code("a", "bad")
    with pytest.raises(errors.Conflict, match="no sign-in under way"):
        signin.sign_in_code("a", "good")
    signin.sign_in("a")
    signin.sign_in_code("a", " good ")
    assert signin.signing_in == {}


def test_a_sign_in_started_again_drops_the_one_under_way(agent):
    signin.sign_in("a")
    first = signin.signing_in["a"]
    signin.sign_in("a")
    assert first.wait(5) != 0 and signin.signing_in["a"] is not first
    signin.sign_in_code("a", "good")


@pytest.mark.parametrize("code", [None, "", "  ", 7])
def test_a_sign_in_takes_a_code(agent, code):
    with pytest.raises(ValueError, match="no code"):
        signin.sign_in_code("a", code)


@pytest.mark.parametrize("name", ["b", "nope", "../a", "", None])
def test_an_agent_without_a_sign_in_says_so(agent, name):
    with pytest.raises(ValueError, match="has no sign-in"):
        signin.sign_in(name)


def test_a_sign_in_that_prints_no_link_says_what_it_printed(agent):
    agent.write_text("#!/bin/sh\necho 'Already signed in'\n")
    with pytest.raises(ValueError, match="cli login gave no link:\nAlready signed in"):
        signin.sign_in("a")


def test_a_sign_in_that_fails_without_a_word_says_it_failed(agent):
    agent.write_text("#!/bin/sh\necho https://x\nread c\nexit 1\n")
    signin.sign_in("a")
    with pytest.raises(ValueError, match="the sign-in failed"):
        signin.sign_in_code("a", "good")


def test_a_sign_in_that_takes_its_code_and_hangs_is_given_up(agent, monkeypatch):
    signin.sign_in("a")
    proc = signin.signing_in["a"]
    monkeypatch.setattr(proc, "communicate", lambda *_, **__: (_ for _ in ()).throw(subprocess.TimeoutExpired("cli", 60)))
    with pytest.raises(ValueError, match="did not finish"):
        signin.sign_in_code("a", "good")
    assert proc.wait(5) != 0


def test_a_sign_in_that_cannot_run_says_why(agent, monkeypatch):
    def refuse(*_, **__):
        raise OSError("exec format error")
    monkeypatch.setattr(signin.subprocess, "Popen", refuse)
    with pytest.raises(ValueError, match="cannot run .*cli: exec format error"):
        signin.sign_in("a")


def test_an_agents_sign_in_runs_its_after_sign_in_sh_once_signed_in(agent, tmp_path):
    (tmp_path / "agents/a/after-sign-in.sh").write_text('echo "$0" >> "${0%/*}/ran"\n')
    signin.sign_in("a")
    with pytest.raises(ValueError, match="Bad code"):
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
    with pytest.raises(ValueError, match="has no sign-in check"):
        signin.signed_in("b")
    monkeypatch.setattr(signin.subprocess, "run", lambda *_, **__: (_ for _ in ()).throw(subprocess.TimeoutExpired("cli", 60)))
    with pytest.raises(ValueError, match="cannot check the sign-in"):
        signin.signed_in("a")


def test_an_agents_command_is_a_list_of_strings(agent, tmp_path):
    for command in ("cli login", [], ["cli", 1]):
        (tmp_path / "agents/a/agent.json").write_text(json.dumps({"signIn": command}))
        with pytest.raises(ValueError, match="has no sign-in"):
            signin.sign_in("a")


def test_an_agents_sign_in_finds_its_cli_in_local_bin_off_the_path(agent, tmp_path, monkeypatch):
    (tmp_path / ".local/bin").mkdir(parents=True)
    agent.rename(tmp_path / ".local/bin/cli")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("HOME", str(tmp_path))
    assert signin.sign_in("a") == "https://claude.com/x?a=1"
    monkeypatch.setenv("HOME", str(tmp_path / "none"))
    with pytest.raises(ValueError, match="cli is not installed on the server"):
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
    assert signin.suggestions("a") == {"servers": ["/x", "a"], "connectors": "not signed in"}


def test_suggestions_that_are_not_lists_of_names_are_refused(suggesting):
    suggesting.write_text("#!/bin/sh\necho '{\"servers\": [1]}'\n")
    with pytest.raises(ValueError, match="gave no suggestions"):
        signin.suggestions("a")
    suggesting.write_text("#!/bin/sh\necho oops; exit 1\n")
    with pytest.raises(ValueError, match="gave no suggestions:\noops"):
        signin.suggestions("a")


def test_an_agent_without_suggestions_says_so(agent):
    with pytest.raises(ValueError, match="has no suggestions"):
        signin.suggestions("a")
