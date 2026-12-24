"""These tests run no sandbox service: what the driver interface keeps is asked of the storage port in this process
(tests/support/records.py). Each has a block of ports of its own (acceptance/services.py), in this process's environment
and in `sb`'s, so that no service it starts or asks for is at the addresses the manifests give (17810 to 17816)."""
import pytest
from acceptance.services import ADDRESSES, own_block  # noqa: F401


@pytest.fixture(autouse=True)
def _records_here(records_here):
    pass


@pytest.fixture(autouse=True)
def _own_ports(request, own_block):  # noqa: F811
    if "sb" in request.fixturenames:
        request.getfixturevalue("sb").env[ADDRESSES] = own_block.value
