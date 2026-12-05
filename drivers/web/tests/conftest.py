"""The web server's tests: each with sessions of its own."""
import pytest


@pytest.fixture(autouse=True)
def session_folders(session_daemon):
    """The session daemon in this process, its sessions in one place per test: none of them yours."""
    return session_daemon.dir
