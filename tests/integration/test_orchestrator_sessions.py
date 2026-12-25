"""An orchestrator's sessions across a restart, the web UI server and the orchestrator service
(drivers/web, drivers/orchestrator) together: a session daemon in this process, its sessions held
by no holder, the web server's domain asking it, and the orchestrator asking it as its service does."""
import os

from support import plans
from support.harness import load

from interfaces.driver.host import sessions

main = load("drivers/orchestrator/main.py")


def test_a_session_lost_in_a_restart_and_resumed_by_the_web_server_stays_its_orchestrators(session_daemon, monkeypatch):
    """Issue #444: a restart takes a session's holder with it while its sandbox runs on (lost); the
    web UI server that starts again resumes it (revive()). Resumed, it is still the session the
    orchestrator started: listed, read, and sent messages (ORC-72)."""
    from domain import sessions as web
    from services.sandbox.host import sessions as service
    monkeypatch.setattr(service, "hold", lambda folder, token, argv, cwd, env=None, size=None, plan=None: None)
    plans.stand_in(monkeypatch)
    monkeypatch.setattr(service, "AWAY", 600.0)  # no holder ever connects: none is taken for gone (SBX-28)
    monkeypatch.setattr(service.Session, "_ctl", lambda self, message: None)
    monkeypatch.setattr(web.runs, "docker_ready", lambda: True)
    held = sessions.connect()
    orchestrator = main.Orchestrator(held, run_id="ffffff", group="work", role="lead", env=dict(os.environ),
                                     polling=lambda env: None)
    started = held.run("/p", "run", "0a1b2c", task="go", parent="ffffff")["session"]
    with session_daemon.all.lock:  # its holder went with the restart, without a word
        lost = session_daemon.all.get(started["id"])
        lost.revive = True
        lost._end(-1)
    web.revive(web.sync())  # the web UI server, started again, resumes what the daemon lost
    [listed] = orchestrator.list_()
    assert (listed["run_id"], listed["status"]) == ("0a1b2c", "starting") and listed["id"] != started["id"]
    assert orchestrator.read("0a1b2c")["session"]["id"] == listed["id"]
    assert orchestrator.handle("send", {"id": "0a1b2c", "text": "carry on"})["id"] == listed["id"]
