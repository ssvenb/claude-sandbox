"""What every page test here shares (test_ui.py and acceptance/): no page load waits on Google's fonts.

web/index.html links a stylesheet from fonts.googleapis.com, and a page's load event waits for it; a
slow or failed request there would fail a test. Every browser context the tests open serves it from a
stand-in, an empty stylesheet: the pages fall back to their local fonts (#409)."""
import pytest

FONTS = "https://fonts.googleapis.com/**"


def stand_in(route):
    route.fulfill(content_type="text/css", body="")


@pytest.fixture(autouse=True)
def _no_google_fonts(monkeypatch):
    sync_api = pytest.importorskip("playwright.sync_api")
    opened = sync_api.Browser.new_context

    def new_context(self, *args, **kwargs):
        context = opened(self, *args, **kwargs)
        context.route(FONTS, stand_in)
        return context

    monkeypatch.setattr(sync_api.Browser, "new_context", new_context)
