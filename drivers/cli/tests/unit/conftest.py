"""These tests run no sandbox service: what the driver interface keeps is asked of the storage port in this process
(tests/support/records.py)."""
import pytest


@pytest.fixture(autouse=True)
def _records_here(records_here):
    pass
