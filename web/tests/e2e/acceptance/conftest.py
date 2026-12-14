"""The browser and the dashboard (`board`) of web/tests/e2e/test_ui.py, used as they are."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("e2e_test_ui", Path(__file__).resolve().parents[1] / "test_ui.py")
_ui = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_ui)

browser = _ui.browser
board = _ui.board
