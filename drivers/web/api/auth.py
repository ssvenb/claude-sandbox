"""Your authentications, every secret masked, and their files."""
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
