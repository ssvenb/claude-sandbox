"""The pages: one React app (web/dist), its index.html for each."""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse
from infra import paths

from api.common import Route

router = APIRouter(route_class=Route)


PAGE = {"response_class": HTMLResponse, "include_in_schema": False}

# A plugin's page (/page, WEB-283) draws what the session's agent wrote (a diagram, say: SECURITY.md ›
# Plugins › mermaid): whatever it holds, the browser loads nothing for it from another address
# (SEC-84, SEC-85). The pages' own scripts and styles, inline ones too (index.html's), and the web
# font stylesheet index.html names stay allowed; nothing else from elsewhere is.
PAGE_POLICY = ("default-src 'self'; script-src 'self' 'unsafe-inline'; "
               "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; "
               "img-src 'self' data: blob:; media-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'self'; "
               "form-action 'self'")


def index(headers: dict | None = None):
    """The built app's index.html, or how to build it (503)."""
    try:
        return HTMLResponse((paths.DIST / "index.html").read_bytes(), headers=headers)
    except OSError:
        return PlainTextResponse(UNBUILT, 503)


@router.get("/", **PAGE)
@router.get("/chat", **PAGE)
@router.get("/panel", **PAGE)
def page():
    """The pages are one React app: its index.html for each (it picks the page by its path)."""
    return index()


@router.get("/page", **PAGE)
def plugin_page():
    """A plugin's page for a session: the same app, under PAGE_POLICY."""
    return index({"Content-Security-Policy": PAGE_POLICY})


UNBUILT = ("The web UI is not built yet: run ./install.sh, or `npm ci && npm run build` in web, "
           "and reload this page.\n")
