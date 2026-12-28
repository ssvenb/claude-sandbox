"""drivers/cli/main.py: run.sh's commands, with the sandbox service stood in for, and the program that asks the Docker broker for its token (SEC-125)."""
import importlib.util
import subprocess
import sys
import types
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("cli_main", Path(__file__).resolve().parents[2] / "main.py")
main = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(main)


@pytest.fixture(autouse=True)
def program(monkeypatch):
    """What asks the broker: `.asked` its command lines, `.answer` (its exit status, its output); `.known` the tokens this process was then told to go by."""
    p = types.SimpleNamespace(asked=[], answer=(0, "driver.mac"), known=[])

    def run(argv, **how):
        p.asked.append(argv)
        assert how == {"input": b"", "stdout": subprocess.PIPE}  # this process's environment, and why it gives none it says itself
        return types.SimpleNamespace(returncode=p.answer[0], stdout=p.answer[1].encode())
    monkeypatch.setattr(main.subprocess, "run", run)
    monkeypatch.setattr(main.sessions, "go_by", p.known.append)
    return p


COMMANDS = {"--list": ["--list"], "--attach": ["--attach", "s1"], "--stop": ["--stop", "s1"], "--log": ["--log", "s1"], "--sweep-runs": ["--sweep-runs"], "--chat": ["--chat"], "a run": []}


@pytest.mark.parametrize("command", COMMANDS)
def test_SEC_125_each_command_asks_for_the_token_once_and_first_and_without_one_does_nothing(monkeypatch, program, command):
    reached = []

    def reach(*_):
        reached.append(list(program.known))
        raise main.sessions.Conflict("that will do")
    monkeypatch.setattr(main.sessions, "connect", reach)
    monkeypatch.setattr(main.records, "sweep_now", reach)
    monkeypatch.setattr(main, "in_a_terminal", lambda: True)
    assert main.main(COMMANDS[command], prog="/home/x/.local/bin/claude-sandbox") == 1 and reached == [["driver.mac"]]
    assert program.asked == [[sys.executable, "-I", str(main.STACK), "token", "claude-sandbox"]] and main.STACK.is_file()
    program.answer = (1, "")
    assert main.main(COMMANDS[command]) == 1 and len(reached) == len(program.known) == 1


def test_what_run_sh_is_not_asked_for_well_needs_no_token(monkeypatch, program, capsys):
    monkeypatch.setattr(main, "in_a_terminal", lambda: False)
    assert main.main(["--nonsense"]) != 0 and main.main([]) == 1 and program.asked == []
    assert "needs a terminal" in capsys.readouterr().err


class Held:
    def remove(self, sid):
        raise main.sessions.NotFound("no such session")


def test_INST_44_a_session_another_terminal_forgot_already_still_gives_its_exit_status(monkeypatch):
    monkeypatch.setattr(main.terminal, "attach", lambda held, sid, **how: ("ended", 5))
    assert main.attached(Held(), {"id": "s1"}, "run.sh") == 5


def test_INST_163_log_prints_each_containers_log_under_its_name_with_or_without_a_terminal(monkeypatch, capsys, program):
    said = [{"container": "claude-sandbox-run-s1", "log": "one\ntwo\n"}, {"container": "claude-sandbox-executor-s1", "log": ""}, {"container": "p", "log": "three"}]

    def find(name):
        if name not in ("s1", "0a1b2c"):
            raise main.sessions.NotFound("no such session")
        return {"id": "s1"}
    held = types.SimpleNamespace(find=find, log=lambda sid: said if sid == "s1" else [])
    monkeypatch.setattr(main.sessions, "connect", lambda *_: held)
    monkeypatch.setattr(main, "in_a_terminal", lambda: False)
    for by in ("s1", "0a1b2c"):
        assert main.main(["--log", by]) == 0
        assert capsys.readouterr().out == "▸ claude-sandbox-run-s1\none\ntwo\n▸ claude-sandbox-executor-s1\n▸ p\nthree\n"
    assert main.main(["--log", "s2"]) == 1


def test_SVC_61_sweep_runs_runs_the_sweep_once_with_or_without_a_terminal(monkeypatch):
    """SVC-61: `run.sh --sweep-runs` has the sweep's container sweep, its exit status run.sh's."""
    swept = []
    monkeypatch.setattr(main.records, "sweep_now", lambda env, say: swept.append(env) or 1)
    monkeypatch.setattr(main, "in_a_terminal", lambda: False)
    assert main.main(["--sweep-runs"]) == 1 and len(swept) == 1


@pytest.mark.parametrize("new", [True, False])
def test_INST_111_a_chat_is_a_session_whose_id_is_printed_while_it_runs(monkeypatch, capsys, new):
    """Its arguments as they were given with the run's id among them; its exit status run.sh's, no terminal needed."""
    asked, printed = [], []

    class Sessions:
        def chat(self, args, **of):
            asked.append((args, of))
            return {"session": {"id": "s1"}, "new": new}

        def wait(self, sid):
            printed.append(capsys.readouterr())
            return 7

        def snapshot(self, sid):
            if not new:
                raise main.sessions.NotFound("deleted as it ended")
            return {"events": [{"type": "boot", "text": "🤖 Agent: an-agent\n❌ no Sysbox\n"}, {"type": "user", "text": "hi"}, {"type": "exit", "code": 7}]}
    monkeypatch.setattr(main.sessions, "connect", Sessions)
    monkeypatch.setattr(main, "in_a_terminal", lambda: False)
    assert main.main(["--project", "app", "--chat", "--role", "coder", "--run-id", "0a1b2c"]) == 7
    assert asked == [(["--project", "app", "--chat", "--role", "coder", "--run-id", "0a1b2c"], {
        "project": "app", "run_id": "0a1b2c", "group": ""})]
    [out] = printed
    assert out.out == "s1\n" and ("is running already" in out.err) is not new
    assert capsys.readouterr().out == ("🤖 Agent: an-agent\n❌ no Sysbox\n" if new else "")  # what the run said, once it is over
    main.main(["--chat"])
    args, of = asked[1]
    assert args == ["--chat", "--run-id", of["run_id"]] and len(of["run_id"]) == 6


def test_a_chat_that_is_waited_for_no_more_runs_on(monkeypatch):
    class Sessions:
        chat = staticmethod(lambda args, **of: {"session": {"id": "s1"}, "new": True})

        def wait(self, sid):
            raise KeyboardInterrupt
    monkeypatch.setattr(main.sessions, "connect", Sessions)
    assert main.main(["--chat"]) == 130
