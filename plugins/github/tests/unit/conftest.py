"""Fixtures of these tests: the credentials service's daemon in the HOME of each test that uses `sb`
(acceptance/services.py), as install.sh and systemd have it answer on a user's machine: the
plugin's tokens are another plugin's (../conftest.py), which the credentials service answers (CRED-11), for a run's mints
and for the view's jobs alike."""
from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401
from support.services import run_executor  # noqa: F401
