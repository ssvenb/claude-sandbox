"""The real plugins' and agents' pages, in a real browser and over HTTP: the dashboard of tests/support/board.py with this checkout's own plugins and agents."""
import pytest

from acceptance.services import own_block  # noqa: F401
from support.board import _no_google_fonts, board, browser  # noqa: F401


@pytest.fixture(autouse=True)
def _ports_of_its_own(own_block):  # noqa: F811  the fixture, by name
    """Each test's machine has a block of ports of its own: a run's executor that outlives its test comes to no other test's services."""
