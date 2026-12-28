"""The web server's tests: each with sessions of its own."""
import pytest


@pytest.fixture
def own_services():
    """For a test of a server that is a process of its own, whose services the test starts itself (service_daemon)."""


OWN = {"ui", "own_services", "pages", "sb"}  # the fixtures of tests whose HOME has services of its own


@pytest.fixture(autouse=True)
def session_folders(request, monkeypatch):
    """The session daemon in this process, its sessions in one place per test: none of them yours. A test with services of
    its own (OWN) has theirs, at the addresses this one would take, unless it asks for this one too."""
    names = set(request.fixturenames)
    if OWN & names and "session_daemon" not in names:
        from domain import sessions
        monkeypatch.setattr(sessions.daemon, "client", None)  # connects anew: not to the services of a test before
        return None
    return request.getfixturevalue("session_daemon").dir
