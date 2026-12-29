"""What a sandbox service served in a test's process leaves of itself (tests/support/daemons.py)."""
import os
import threading

from acceptance.services import until
from services.sandbox.host import daemon
from support import daemons, plans
from support.daemons import env, home, ports  # noqa: F401


def test_a_service_let_go_of_follows_its_docker_no_more_and_says_nothing_of_its_end(env, monkeypatch, capsys):  # noqa: F811
    """Else it says that its Docker is gone in the middle of another test, whose output that is then."""
    with plans.docker() as docker:
        for name, value in docker.named.items():
            monkeypatch.setenv(name, value)
        service = daemon.Sandbox()
        let_go = daemons.following(service)
        service.start({**env, "PATH": os.environ["PATH"]})
        threading.Thread(target=service.serve, daemon=True).start()
        assert until(lambda: len(let_go.streams) == 3, 20, 0.01), "it follows the services', the relaying driver's and the runs' containers"
        capsys.readouterr()
        service.stop()
        let_go()
        assert daemons.followers(service) == []
    assert "following" not in capsys.readouterr().err
