"""The pages, of a server started from a checkout: one React app (web/dist), its index.html for each."""
from domain.errors import NotFound
from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, PlainTextResponse
from infra import paths

from api.common import Conf, Route, conf

router = APIRouter(route_class=Route)


PAGE = {"methods": ["GET", "HEAD"], "response_class": HTMLResponse, "include_in_schema": False}

# A plugin's page (/page, WEB-283) draws what the session's agent wrote (a diagram, say: SECURITY.md ›
# Plugins › mermaid): whatever it holds, the browser loads nothing for it from another address
# (SEC-84, SEC-85). The pages' own scripts and styles, inline ones too (index.html's), and the web
# font stylesheet index.html names stay allowed; nothing else from elsewhere is. One file holds the policy for the web server and this one.
PAGE_POLICY = paths.POLICY.read_text().strip()


def index(c: Conf, headers: dict | None = None):
    """The built app's index.html, or how to build it (503); in the stack nothing, since the web server has the pages (WEB-343)."""
    if not c.pages:
        raise NotFound("the web server hands out the pages")
    try:
        return HTMLResponse((paths.DIST / "index.html").read_bytes(), headers=headers)
    except OSError:
        return PlainTextResponse(UNBUILT, 503)


@router.api_route("/", **PAGE)
@router.api_route("/chat", **PAGE)
@router.api_route("/panel", **PAGE)
def page(c: Conf = Depends(conf)):
    """The pages are one React app: its index.html for each (it picks the page by its path)."""
    return index(c)


@router.api_route("/page", **PAGE)
def plugin_page(c: Conf = Depends(conf)):
    """A plugin's page for a session: the same app, under PAGE_POLICY."""
    return index(c, {"Content-Security-Policy": PAGE_POLICY})


UNBUILT = ("The web UI is not built yet: run `npm ci && npm run build` in web, "
           "and reload this page.\n")
