"""An agent's sign-in on this machine: a link to follow, the code it ends on, whether it holds; and
what it suggests for its settings."""
import itertools
import json

from domain import signin
from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from api import models as m
from api.common import Route

router = APIRouter(route_class=Route)


@router.post("/api/agents/{agent}/sign-in/start", response_model=m.SignInStep)
def start_sign_in(agent: str):
    """Starts the sign-in (dropping one under way): a JSON line for each thing that is said of it, last the link it prints, for the page to
    open. A POST, so that guard() checks where it came from: a GET would let any page you visit
    start one (an <img> is enough) and cancel the one you are in the middle of."""
    steps = signin.sign_in(agent)
    first = next(steps)  # what fails at once is answered as any refusal

    def lines():
        try:
            for step in itertools.chain([first], steps):
                yield json.dumps({"url": step["link"]} if "link" in step else step) + "\n"
        except ValueError as e:
            yield json.dumps({"error": str(e)}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-cache"})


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
