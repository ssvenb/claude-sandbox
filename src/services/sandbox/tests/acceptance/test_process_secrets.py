"""That nothing of a plugin's process which did not start is left (REQUIREMENTS.md › Services › The sandbox service: SBX-38, SBX-15, SBX-33): its secret holds the plugin's token and the files of the run's plan.

A session's end does start one: a plugin's exit hook may ask for a process as the machine goes down, Docker with it, and the sandbox service a moment later (test_stack_plugin_processes.py's SBX-15, "the machine booted").
Here Docker is a stand-in that fails to make its container, and the service is killed as soon as its record of the run's containers has the process no more."""
import base64
import os
import threading

import pytest

from acceptance import runtime_port as rt
from acceptance.services import SANDBOX, STATE, Daemon, close_run, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
FILES = {f"f{n}": base64.b64encode(b"x").decode() for n in range(400)}  # of its plan: enough that taking its secret away takes a moment


def test_SBX_15_SBX_38_a_process_that_did_not_start_leaves_no_secret_though_the_service_is_killed_right_then(tmp_path):
    """SBX-38, SBX-15, SBX-33: the process's start fails, and the service is killed; started again, and the run closed, it leaves no secret of it."""
    def creating(name):
        if "late" in name:
            raise RuntimeError("the test's Docker makes no container for the process")
    port = rt.Port(tmp_path, creating=creating)
    try:
        sessions = port.sb.home / STATE / "sessions"
        tied = sessions / f"runs/{rt.RUN}/tied.json"

        def recorded() -> bool:
            try:
                return "late" in tied.read_text()
            except OSError:
                return False

        def secrets() -> list[str]:
            return sorted(p.name for p in (sessions / "secrets").glob("*late*"))
        answers = []

        def start():
            try:
                answers.append(port.call("start_process", {"name": "late", "command": ["true"], "files": FILES}))
            except Exception as e:  # noqa: BLE001  the service is gone before it answers
                answers.append(e)
        asking = threading.Thread(target=start, daemon=True)
        asking.start()
        assert until(lambda: recorded() or answers, 20, 0), "the check itself: the process was never in the record"
        while recorded() and not answers:
            pass
        port.daemon.proc.kill()
        port.daemon.proc.wait(10)
        asking.join(30)
        port.daemon = Daemon(port.sb.home, port.env, name=SANDBOX[1], folder=SANDBOX[0]).start()
        close_run(port.sb.home, rt.RUN, SANDBOX[1])
        assert until(lambda: not secrets(), 30, 0.2), f"SBX-38, SBX-33: left for good: {secrets()} (the service's record of it: {recorded()})"
    finally:
        port.close()
