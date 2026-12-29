"""The stack as install.sh leaves it, with this checkout's own drivers, plugins and agents (CMP-12, CMP-20): `host` and `user` are those of the root's tests (tests/acceptance/conftest.py)."""
from acceptance.conftest import credentials_service, host, pytest_runtest_call, user  # noqa: F401
