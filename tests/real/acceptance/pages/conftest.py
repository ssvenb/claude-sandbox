"""Fixtures of the acceptance tests (in CI where the pages are built: tests/acceptance/ci.json) of the web UI server with the real plugins and agents behind it: those of the server's own (drivers/web's conftest.py), over this checkout as it is."""
from support.harness import load

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: F401

own_services = load("drivers/web/tests/conftest.py").own_services
ui = load("drivers/web/tests/acceptance/conftest.py").ui
