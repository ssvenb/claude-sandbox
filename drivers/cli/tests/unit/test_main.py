"""run.sh's attached(): INST-44 with two terminals attached."""
import importlib.util
from pathlib import Path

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
