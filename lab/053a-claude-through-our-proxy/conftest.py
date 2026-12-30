"""The product's own acceptance fixtures (its real credential proxy, agent service and executor on this machine), as agents/claude/tests has them."""
import importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("claude_acceptance", Path(__file__).resolve().parents[2] / "agents/claude/tests/acceptance/conftest.py")
module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
globals().update({n: getattr(module, n) for n in ("machine", "credentials_service", "pytest_runtest_call", "LOGIN")})
