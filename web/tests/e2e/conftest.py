"""What every page test here shares (integration/ and acceptance/): the browser (`browser`), the dashboard (`board`) and no page load waiting on Google's fonts
(tests/support/board.py)."""
from support.board import _no_google_fonts, board, browser, record  # noqa: F401
