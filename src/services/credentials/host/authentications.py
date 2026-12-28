"""Layer 3, the credentials service, host side: the authentications that the user has entered, which the service keeps (AUTH-01, AUTH-03): one record of all entries
(`authentications`), each of their files a blob (`authentication-files`: entry, field), and of those what a driver may be shown of them (`file-notes`, one record: a blob
says neither what it is nor since when it is there). And what is signed for those on the sandbox's own identity (signing.py).

    authentications = Authentications(service)      declares the ops `settings` (the driver's: USR-19), `google` (the driver's: AUTH-37 to AUTH-46), `entered` and
                                                    `authentication` (the stack's executor's: USR-04), `changes` (the same: USR-05)
    exported(store)                                 the authentications with their files, in the form of an export (CFG-31)

It knows one type of them, Google's; what the others hold the worker `settings` of the stack's executor says."""
from __future__ import annotations

import base64
import json
import threading
import time

from services.credentials.host import contract
from services.credentials.host.signing import COLLECTION, Identity
from services.interface.server import STACK_EXECUTOR, Error
from services.interface.server.changes import Changes
from services.interface.server.checking import Checking

COLLECTIONS = {"authentications": ("record", 1), "authentication-files": ("blob", 2), "file-notes": ("record", 1), **COLLECTION}
ENTRIES = {"collection": "authentications", "key": ["authentications"]}
NOTES = {"collection": "file-notes", "key": ["files"]}
GOOGLE, CREDENTIAL = "gcp-service-account", "credentialFile"  # the type whose entries may be on the sandbox's own identity, unless this file is in place
CHECK = 55  # seconds the check of an entry with Google has (AUTH-44)
LOOK = 1.0  # seconds between two looks at which tokens are to be signed anew


def _of(store, at: dict) -> dict:
    found = store("record.get", **at)
    return found["value"] if found else {}


def exported(store) -> dict:
    ask = lambda op, **fields: store.ask(op, fields)  # noqa: E731
    entries = _of(ask, ENTRIES)
    files = {entry: {field: base64.b64encode(data).decode() for field in fields if (data := ask("blob.get", collection="authentication-files", key=[entry, field])) is not None}
             for entry, fields in _of(ask, NOTES).items() if entry in entries}
    return {"authentications": entries, "authentication-files": {entry: its for entry, its in files.items() if its}}


class Authentications:
    def __init__(self, service):
        self.service, self.identity = service, None
        self.failed = None  # why nothing could be signed anew last: said once
        self.checking = Checking(service.jobs, "authentications")
        self.changes = Changes(service, self._version)
        self.turning = threading.Lock()  # one change of the signing key at a time
        service.op("settings", args=contract.declared("settings"))(lambda call, **what: self.checking.ask(what, self.held, self._keep))
        service.op("google", args=contract.declared("google"))(self.google)
        service.op("entered", callers=(STACK_EXECUTOR,))(self.entered)
        service.op("changes", args=contract.declared("changes"), callers=(STACK_EXECUTOR,), stream=True)(self.changes.stream)
        service.op("authentication", args=contract.declared("authentication"), callers=(STACK_EXECUTOR,))(self.authentication)

    def start(self) -> None:
        self.identity = Identity(self.service.kept)  # AUTH-37
        threading.Thread(target=self._sign, daemon=True, name="signing").start()

    # --- what is kept ---------------------------------------------------------------------------------------------

    def held(self) -> dict:
        return {"entries": _of(self.service.kept, ENTRIES), "files": _of(self.service.kept, NOTES)}

    def _version(self, name: str):
        """Of `auth:<entry>`."""
        found, entry = self.service.kept("record.get", **ENTRIES), name.removeprefix("auth:")
        if not found or entry not in found["value"]:
            return None
        return [found["version"], _of(self.service.kept, NOTES).get(entry), self.identity.number(entry)]

    def _keep(self, keep: dict) -> None:
        saved = set()
        if "entries" in keep:
            saved |= {*_of(self.service.kept, ENTRIES), *keep["entries"]}
            self._follow(keep.get("renamed") or {})
            self.service.kept("record.put", **ENTRIES, value=keep["entries"])
            for entry, fields in _of(self.service.kept, NOTES).items():  # AUTH-03: with an entry go its files, those too that were uploaded for one that was never saved
                for field in fields if entry not in keep["entries"] else ():
                    self._keep_file(entry, field, None)
        for entry, fields in (keep.get("files") or {}).items():
            for field, file in fields.items():
                self._keep_file(entry, field, file)
            saved.add(entry)
        self.changes.saved(*(f"auth:{name}" for name in saved))

    def _follow(self, renamed: dict) -> None:
        """{an entry: its new name}: its files are there under that name too, but for one that was uploaded under it."""
        notes = _of(self.service.kept, NOTES)
        for old, new in renamed.items():
            for field, note in notes.get(old, {}).items():
                data = self.service.kept("blob.get", collection="authentication-files", key=[old, field])
                if data is not None and field not in notes.get(new, {}):
                    self.service.kept("blob.put", collection="authentication-files", key=[new, field], data=data)
                    notes = {**notes, new: {**notes.get(new, {}), field: note}}
        if renamed:
            self.service.kept("record.put", **NOTES, value=notes)

    def _keep_file(self, entry: str, field: str, file: dict | None) -> None:
        """AUTH-20; None: it goes."""
        at, notes = {"collection": "authentication-files", "key": [entry, field]}, _of(self.service.kept, NOTES)
        mine = {f: note for f, note in notes.get(entry, {}).items() if f != field}
        if file is not None:
            data = base64.b64decode(file["data"])
            self.service.kept("blob.put", **at, data=data)
            mine[field] = {"kind": file["kind"], "size": len(data), "modified": int(time.time())}
        self.service.kept("record.put", **NOTES, value={**{e: n for e, n in notes.items() if e != entry}, **({entry: mine} if mine else {})})
        if file is None:
            self.service.kept("blob.remove", **at)

    # --- for the stack's executor (USR-04, SEC-141) --------------------------------------------------------------------

    def entered(self, call) -> dict:
        versions = {f"auth:{name}": self.changes.version(f"auth:{name}") for name in _of(self.service.kept, ENTRIES)}  # before they are read (USR-09)
        return {**self.held(), "versions": versions}

    def authentication(self, call, name, mint=False) -> dict:
        return self._answered(name, self._token if mint else None)

    def _token(self, entry: str) -> dict:
        """identity.token(), and whoever follows the entry told where that was signed for this (USR-05)."""
        before, found = self.identity.number(entry), self.identity.token(entry)
        if self.identity.number(entry) != before:
            self.changes.look()
        return found

    def _answered(self, name: str, signed=None) -> dict:
        """The entry with its files and, where it is on the sandbox's own identity, what `signed` gives for it."""
        entry, notes = self._entry(name)
        google = signed(name) if signed and entry.get("type") == GOOGLE and CREDENTIAL not in notes else None
        version = self.changes.version(f"auth:{name}")
        entry, notes = self._entry(name)
        files = {field.removesuffix("File"): self.service.kept("blob.get", collection="authentication-files", key=[name, field]) for field in notes}
        return {"entry": entry, "files": {field: base64.b64encode(data).decode() for field, data in files.items() if data is not None}, "version": version,
                **({"google": google} if google else {})}

    def _entry(self, name: str) -> tuple[dict, dict]:
        """It, and what is known of its files."""
        held = self.held()
        if name not in held["entries"]:
            raise Error("not_found", f"there is no authentication '{name}'")
        return held["entries"][name], held["files"].get(name, {})

    def _sign(self) -> None:
        """AUTH-39: another token for each entry that somebody watches and was given one, once the one there is is old enough."""
        while not self.service.stopping.wait(LOOK):
            try:
                for name in self.changes.followed():
                    entry = name.removeprefix("auth:")
                    if self.identity.number(entry) is not None and self.identity.due(entry) and entry in self._own():
                        self._token(entry)
                self.failed = None
            except Exception as e:  # noqa: BLE001 - whatever it is, the next look tries again
                if str(e) != self.failed:
                    self.failed = str(e)
                    self.service.log.warning(f"no token could be signed anew: {e}; it is tried again")

    # --- the sandbox's own identity, for the driver ---------------------------------------------------------------------------

    def _own(self) -> list[str]:
        """The entries on it, once a provider is registered (AUTH-38)."""
        held = self.held()
        return sorted(name for name, entry in held["entries"].items() if entry.get("type") == GOOGLE and CREDENTIAL not in held["files"].get(name, {}))

    def google(self, call, provider=None, new_key=None, check=None, go_over=None):
        asked = [one for one in (provider, new_key, check, go_over) if one is not None]
        if len(asked) > 1:
            raise Error("bad_request", "google: one of provider, new_key, check and go_over at a time")
        if check is not None:
            return self._checked(check, self._token)
        with self.turning:
            if go_over is not None:
                return self._gone_over(go_over)
            if provider is not None:
                self.identity.register(provider)
                self.changes.look()
            if new_key:
                self.identity.new_key()
        return self.identity.shown(self._own())

    def _checked(self, name: str, signed) -> dict:
        """AUTH-44: what Google says to the credential that a run naming the entry would have."""
        entry, _ = self._entry(name)
        if entry.get("type") != GOOGLE:
            raise Error("bad_request", f"the authentication '{name}' is a {entry.get('type')}, not a {GOOGLE}: there is nothing to ask Google")
        found = self._answered(name, signed)
        if "why" in (found.get("google") or {}):
            return {"ok": False, "step": "exchange", "status": None, "said": found["google"]["why"]}
        return self.service.jobs.run("google-check", [name], timeout=CHECK, input=json.dumps(found))

    def _gone_over(self, name: str) -> dict:
        """AUTH-46."""
        if not self.identity.has_second:
            raise Error("conflict", "there is no second signing key to go over to: make a new one first")
        if name not in self._own():
            raise Error("bad_request", f"the authentication '{name}' is not on the sandbox's own identity: the change is tried with one that is")
        said = self._checked(name, self.identity.tried)
        if said.get("ok") is True:
            self.identity.went_over()
            self.changes.look()
            self.service.log.info("the second signing key has taken over from the first")
        return said
