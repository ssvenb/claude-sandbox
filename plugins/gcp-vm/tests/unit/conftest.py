"""Each test has a block of ports of its own, and a host with a name."""
import pytest
from support.services import _own_ports, own_block  # noqa: F401


@pytest.fixture(autouse=True)
def _host_name(monkeypatch):
    """What a run's plan says of its host (USR-10), for the broker's code in this process."""
    monkeypatch.setenv("SANDBOX_HOST_NAME", "a-host")
