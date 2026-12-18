"""The pages: one React app (web/dist), its index.html for each."""
from fastapi import APIRouter
from fastapi.responses import HTMLResponse, PlainTextResponse
from infra import paths

from api.common import Route

router = APIRouter(route_class=Route)


PAGE = {"response_class": HTMLResponse, "include_in_schema": False}


@router.get("/", **PAGE)
@router.get("/chat", **PAGE)
@router.get("/panel", **PAGE)
@router.get("/page", **PAGE)
def page():
    """The pages are one React app: its index.html for each (it picks the page by its path)."""
    try:
        return HTMLResponse((paths.DIST / "index.html").read_bytes())
    except OSError:
        return PlainTextResponse(UNBUILT, 503)


UNBUILT = ("The web UI is not built yet: run ./install.sh, or `npm ci && npm run build` in web, "
           "and reload this page.\n")
