"""src/interfaces/driver/host/holder.py's on_terminal(): a process on a terminal of its own."""
import os
import subprocess

from interfaces.driver.host import holder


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
