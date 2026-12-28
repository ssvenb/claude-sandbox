"""Fixtures of the credentials service's acceptance tests: the shared ones they use (tests/acceptance/)."""
from acceptance.services_fixtures import args_for, cred, credentials_service, daemon, home, mine, ops, pytest_runtest_call  # noqa: F401
from acceptance.moved_clock import faketime  # noqa: E402,F401
from acceptance.own_identity import google, identity  # noqa: E402,F401
