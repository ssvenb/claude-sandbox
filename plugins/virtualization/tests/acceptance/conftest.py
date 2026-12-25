"""Fixtures of these acceptance tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine."""
from acceptance.broker_stub import broker  # noqa: F401
from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401
