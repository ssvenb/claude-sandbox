"""Fixtures of the driver interface's acceptance tests: the shared ones they use (tests/acceptance/)."""
from acceptance.authed import authed  # noqa: F401
from acceptance.interfaces_fixtures import configured, machine, own_checkout  # noqa: F401
from acceptance.services_fixtures import cred, credentials_service, daemon, data, home, pytest_runtest_call  # noqa: F401
