"""The tests of the one migration, `migrate-to-0.1.py` (REQUIREMENTS.md › The migration script: MIG-21 to MIG-27). They go with the script: once the user says that the migration is done, this folder is deleted, with its two parts in tests/acceptance/ci.json; no other test needs it. `host` is that of the root's tests."""
from acceptance.conftest import host, pytest_runtest_call  # noqa: F401
