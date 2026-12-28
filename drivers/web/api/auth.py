"""Your authentications, every secret masked, their files, and the sandbox's own identity at Google."""
from typing import Any, Dict

from domain import authentications
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from api import models as m
from api.common import Route

router = APIRouter(route_class=Route)


@router.get("/api/auth", response_model=m.AuthConfig)
def get_auth():
    return authentications.read_auth()


@router.put("/api/auth", response_model=m.AuthConfig)
def put_auth(entries: Dict[str, Any]):
    authentications.write_auth(entries)
    return authentications.read_auth()


@router.put("/api/auth/{name}/files/{field}", response_model=m.AuthFileState)
async def upload_auth_file(name: str, field: str, request: Request):
    """The body: the file itself, not read on once it is more than may be saved."""
    declared = request.headers.get("content-length", "")
    authentications.fits(int(declared) if declared.isdecimal() else 0)
    data = bytearray()
    async for part in request.stream():
        data += part
        authentications.fits(len(data))
    return await run_in_threadpool(authentications.put_auth_file, name, field, bytes(data))


@router.delete("/api/auth/{name}/files/{field}", response_model=m.AuthFileState)
def delete_auth_file(name: str, field: str):
    return authentications.put_auth_file(name, field, None)


@router.get("/api/google", response_model=m.GoogleState)
def get_google():
    return authentications.google()


@router.put("/api/google", response_model=m.GoogleState)
def register_with_google(req: m.GoogleProvider):
    return authentications.google(provider=req.provider)


@router.post("/api/google/keys", response_model=m.GoogleState)
def new_signing_key():
    """A second signing key (AUTH-45)."""
    return authentications.google(new_key=True)


@router.post("/api/google/checks", response_model=m.GoogleChecked)
def check_at_google(req: m.GoogleEntry):
    """AUTH-44."""
    return authentications.google(check=req.entry)


@router.post("/api/google/change", response_model=m.GoogleChecked)
def go_over_to_the_second_key(req: m.GoogleEntry):
    """AUTH-46: once the check passes with it."""
    return authentications.google(go_over=req.entry)
