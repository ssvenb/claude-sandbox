"""Fixtures of these tests: a block of ports of the test's own (acceptance/services.py), in this process's environment
and in `sb`'s, so that no service it starts or asks for is at the addresses the manifests give (17810 to 17816)."""
import pytest
from acceptance.services import ADDRESSES, own_block  # noqa: F401


@pytest.fixture(autouse=True)
def _own_ports(request, own_block):  # noqa: F811
    if "sb" in request.fixturenames:
        request.getfixturevalue("sb").env[ADDRESSES] = own_block.value
