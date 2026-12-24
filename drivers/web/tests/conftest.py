"""The web server's tests: each with sessions of its own."""
import pytest


@pytest.fixture
def own_services():
    """For a test of a server that is a process of its own, whose services the test starts itself (service_daemon)."""


@pytest.fixture(autouse=True)
def session_folders(request):
    """The session daemon in this process, its sessions in one place per test: none of them yours. A test whose server is a
    process of its own (`ui`, `own_services`) has that server's services, at the addresses this one would take."""
    if {"ui", "own_services"} & set(request.fixturenames):
        return None
    return request.getfixturevalue("session_daemon").dir
