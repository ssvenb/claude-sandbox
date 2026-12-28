"""Layer 3, the sandbox service, host side: this machine's settings, the roles', the project groups' and the projects', which the service keeps (CFG-29), each
a record of the collection `settings`: `system`, `roles`, `group/<name>`, `project/<name>`.

    settings = Settings(service)
    settings.ask(what)      a driver's request (USR-19), answered by the worker `settings` of the stack's executor (the driver interface's settings_job.py), which is
                            handed what there is and says what is to be kept from then on; Error with its kind and message where it refused, `failed` where no
                            executor is there (JOB-06) or it went meanwhile (JOB-07)
    settings.held()         {name: what it holds}, a name being `system`, `roles`, `group:<name>` or `project:<name>`
    settings.exported()     the same in the form of an export (CFG-31)

It interprets nothing of what it keeps."""
from __future__ import annotations

import base64
import re

from services.interface.server import STACK_EXECUTOR
from services.interface.server.changes import Changes
from services.interface.server.checking import Checking
from services.interface.wire import Error
from services.sandbox.host import contract

COLLECTION = {"settings": ("record", 1)}
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")  # a name that is part of a key as it is
ENCODED = "-b64"  # after the sort of one that is not: its key has it in base64


def key_of(name: str) -> str:
    """The record of what is named so. A project's name may hold what no key of the storage port may (CFG-21)."""
    sort, colon, own = name.partition(":")
    if not colon:
        return sort
    if PART.fullmatch(own) and ".." not in own and len(own) <= 150:
        return f"{sort}/{own}"
    encoded = base64.urlsafe_b64encode(own.encode("utf-8", "surrogatepass")).decode().rstrip("=")
    if len(encoded) > 180:
        raise Error("bad_request", f"the name of a {sort} is too long")
    return f"{sort}{ENCODED}/{encoded}"


def name_of(key: str) -> str:
    sort, slash, own = key.partition("/")
    if sort.endswith(ENCODED):
        return f"{sort.removesuffix(ENCODED)}:{base64.urlsafe_b64decode(own + '=' * (-len(own) % 4)).decode('utf-8', 'surrogatepass')}"
    return f"{sort}:{own}" if slash else sort


def exported(held: dict) -> dict:
    """CFG-31: what `held` has, in the form of an export."""
    named = lambda sort: {name.removeprefix(f"{sort}:"): value for name, value in held.items() if name.startswith(f"{sort}:")}  # noqa: E731
    return {"settings": held.get("system", {}), "roles": held.get("roles", {}), "groups": named("group"), "projects": named("project")}


def held(store) -> dict:
    """{name: what it holds} of the namespace `store`; one that cannot be read is an Error."""
    found = {}
    for record in store.ask("record.list", {"collection": "settings"}):
        if "error" in record:
            raise Error("failed", record["error"]["message"])
        found[name_of(record["key"][0])] = record["value"]
    return found


class Settings:
    def __init__(self, service):
        self.service = service
        self.checking = Checking(service.jobs, "settings")
        self.changes = Changes(service, self._version)
        service.op("entered", callers=(STACK_EXECUTOR,))(lambda call: self.entered())
        service.op("changes", args=contract.declared("changes"), callers=(STACK_EXECUTOR,), stream=True)(self.changes.stream)

    def held(self) -> dict:
        return held(self.service.store)

    def _version(self, name: str):
        found = self.service.kept("record.get", collection="settings", key=[key_of(name)])
        return found and found["version"]

    def entered(self) -> dict:
        """What there is, and the version of each as it was before it was read (USR-09)."""
        records = self.service.kept("record.list", collection="settings")
        versions = {name: self.changes.version(name) for name in (name_of(r["key"][0]) for r in records)}
        return {"held": self.held(), "versions": versions}

    def ask(self, what: dict):
        return self.checking.ask(what, self.held, self._keep)

    def _keep(self, keep: dict) -> None:
        for name, value in keep.items():
            if value is None:
                self.service.kept("record.remove", collection="settings", key=[key_of(name)])
            else:
                self.service.kept("record.put", collection="settings", key=[key_of(name)], value=value)
        self.changes.saved(*keep)
