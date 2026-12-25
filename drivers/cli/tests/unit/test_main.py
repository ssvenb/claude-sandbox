"""run.sh's attached(): INST-44 with two terminals attached."""
import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location("cli_main", Path(__file__).resolve().parents[2] / "main.py")
main = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(main)


class Held:
    def remove(self, sid):
        raise main.sessions.NotFound("no such session")


def test_INST_44_a_session_another_terminal_forgot_already_still_gives_its_exit_status(monkeypatch):
    monkeypatch.setattr(main.terminal, "attach", lambda held, sid, **how: ("ended", 5))
    assert main.attached(Held(), {"id": "s1"}, "run.sh") == 5


def test_SVC_61_sweep_runs_runs_the_sweep_once_with_or_without_a_terminal(monkeypatch):
    """SVC-61: `run.sh --sweep-runs` is the driver interface's sweep, its exit status run.sh's."""
    swept = []
    monkeypatch.setattr(main.records, "sweep_deleted_runs", lambda env, say: swept.append(env) or 1)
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
            return {"events": [{"type": "boot", "text": "🤖 Agent: claude\n❌ no Sysbox\n"}, {"type": "user", "text": "hi"}, {"type": "exit", "code": 7}]}
    monkeypatch.setattr(main.sessions, "connect", Sessions)
    monkeypatch.setattr(main, "in_a_terminal", lambda: False)
    assert main.main(["--project", "app", "--chat", "--role", "coder", "--run-id", "0a1b2c"]) == 7
    assert asked == [(["--project", "app", "--chat", "--role", "coder", "--run-id", "0a1b2c"], {
        "project": "app", "kind": "run", "run_id": "0a1b2c", "role": "coder", "branch": "", "group": "", "parent": ""})]
    [out] = printed
    assert out.out == "s1\n" and ("is running already" in out.err) is not new
    assert capsys.readouterr().out == ("🤖 Agent: claude\n❌ no Sysbox\n" if new else "")  # what the run said, once it is over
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
