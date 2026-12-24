"""Fixtures of the web UI's integration tests in a real browser, besides web/tests/e2e's own (`board`)."""
import pytest

from acceptance.services import own_block  # noqa: F401


@pytest.fixture(autouse=True)
def _ports_of_its_own(own_block):  # noqa: F811  the fixture, by name
    """Each test's machine has a block of ports of its own, as the acceptance tests' beside these: a run's executor that
    outlives its test comes to no other test's services, and ends with the block."""
