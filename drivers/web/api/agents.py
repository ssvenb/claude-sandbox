"""An agent's sign-in on this machine: a link to follow, the code it ends on, whether it holds; and
what it suggests for its settings."""
from domain import signin
from fastapi import APIRouter

from api import models as m
from api.common import Route

router = APIRouter(route_class=Route)


@router.post("/api/agents/{agent}/sign-in/start", response_model=m.SignInLink)
def start_sign_in(agent: str):
    """Starts the sign-in (dropping one under way) and gives the link it prints, for the page to
    open. A POST, so that guard() checks where it came from: a GET would let any page you visit
    start one (an <img> is enough) and cancel the one you are in the middle of."""
    return {"url": signin.sign_in(agent)}


@router.post("/api/agents/{agent}/sign-in", response_model=m.SignedIn)
def finish_sign_in(agent: str, req: m.Code):
    """Signs in with the code; a failing after-sign-in hook leaves it signed in, and is the warning (WEB-277)."""
    return {"warning": signin.sign_in_code(agent, req.code)}


@router.get("/api/agents/{agent}/sign-in-status", response_model=m.SignInStatus)
def sign_in_status(agent: str):
    return {"signedIn": signin.signed_in(agent)}


@router.get("/api/agents/{agent}/suggestions", response_model=m.Suggestions)
def suggestions(agent: str):
    return signin.suggestions(agent)
