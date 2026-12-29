"""The tests here share ci_tree.py, a small repository of stand-in components, and ci_registry.py, the runs of the jobs that push, and take each other's readers of the
workflows, by a file's name alone. `host`, a host of stand-ins for the installers, is that of the root's acceptance tests (tests/acceptance/conftest.py)."""
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

from acceptance.conftest import credentials_service, host, pytest_runtest_call  # noqa: E402,F401
