"""Fixtures of these acceptance tests: the credentials service's daemon in the HOME of each test that
uses `sb` (acceptance/services.py), as install.sh and systemd have it answer on a user's machine."""
from acceptance import on_its_own
from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401
from acceptance.interfaces_fixtures import configured, own_checkout  # noqa: F401

standins = on_its_own.standins("plugins/orchestrator")
