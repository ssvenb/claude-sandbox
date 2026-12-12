"""src/services/sandbox/host/holder.py's record(): how a session's process ended, written so that no
reader ever finds it half there (WEB-240); on_terminal(): a process on a terminal of its own."""
import os
import subprocess

import pytest

from services.sandbox.host import holder


def test_the_exit_code_is_recorded_whole_and_nothing_else_is_left_beside_it(tmp_path):
    (tmp_path / "exit").write_text("")  # what a holder killed mid-write used to leave
    holder.record(tmp_path, 7)
    assert [p.name for p in tmp_path.iterdir()] == ["exit"] and (tmp_path / "exit").read_text() == "7"


def test_a_holder_killed_before_its_exit_file_is_in_place_leaves_none_at_all(tmp_path, monkeypatch):
    """Killed between writing and moving it into place: no DIR/exit, never an empty one."""
    def killed(src, dst):
        raise KeyboardInterrupt
    monkeypatch.setattr(holder.os, "replace", killed)
    with pytest.raises(KeyboardInterrupt):
        holder.record(tmp_path, 3)
    assert not (tmp_path / "exit").exists()


def test_a_process_on_a_terminal_is_handed_back_to_wait_for_even_one_that_ended_at_once(monkeypatch):
    """#305: only its pid came back, and the process let go of was reaped as it was, where it had
    ended by then: nothing was left to wait for (ECHILD)."""
    class EndedAtOnce(subprocess.Popen):  # ended, and not reaped, before on_terminal() returns
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            os.waitid(os.P_PID, self.pid, os.WEXITED | os.WNOWAIT)
    monkeypatch.setattr(holder.subprocess, "Popen", EndedAtOnce)
    child, ours = holder.on_terminal(["sh", "-c", "exit 3"], 24, 80)
    try:
        assert child.wait(timeout=10) == 3
    finally:
        os.close(ours)
