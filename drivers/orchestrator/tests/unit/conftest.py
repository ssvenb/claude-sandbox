"""These tests run no sandbox service: what the driver interface keeps is asked of the storage port in this process, the
user's settings of the job that reads and saves them (tests/support/records.py)."""
import pytest


@pytest.fixture(autouse=True)
def _here(records_here, settings_here):
    pass
