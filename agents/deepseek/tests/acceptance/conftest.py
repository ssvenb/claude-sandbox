"""Fixtures of the deepseek agent's acceptance tests (REQUIREMENTS.md › Agents › deepseek).

    machine     this machine's settings and a run on them, as a driver starts it (the sandbox's run:
                runs.command()), `docker` stood in for: tests/acceptance/test_agent_settings.py's,
                as it is
"""
from acceptance.test_agent_settings import machine  # noqa: F401 — the fixture, as it is

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
