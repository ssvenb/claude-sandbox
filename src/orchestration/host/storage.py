"""The storage port (REQUIREMENTS.md › Storage port; its vocabulary and what it guarantees: ARCHITECTURE.md ›
The storage port): what the services keep their state through, in terms that name no file system. A caller
names no backend; the port checks a request (STO-04) and its limits (STO-10), hands it to its one backend,
plain files (src/storage/files.py), and answers in its own terms.

    store = Storage("agent", {"homes": ("record", 1)}, env)
                                      the service's namespace (one of SERVICES), with the collections it
                                      declares: {name: (shape, how many parts a key has)}; `env` the
                                      environment whose HOME counts (this process's, by default)
    store.ask(op, args)               the operation's answer; Refused, Conflict, TooLarge or Failed

    record.get     key                        {"value", "version"}, or None
    record.put     key, value, expect         its new version
    record.remove  key, expect                whether there was one
    record.list    under                      [{"key", "value", "version"} | {"key", "error": {"kind",
                                              "message"}}, …], in the order of their keys
    log.append     key, data, limit           the position after it
    log.read       key, start, most           {"start", "data", "end"}, or None
    log.put        key, data                  the position after it
    log.list       under                      [key, …], in their order
    log.remove     key                        whether there was one
    blob.put       key, data                  None
    blob.get       key                        its bytes, or None
    blob.remove    key                        whether there was one

Each takes `collection` too. A key and `under` (a key's first parts) are lists of texts, `data` bytes. `expect`
is a version, or None: that there is no such record yet; left out, there is no condition.

Every item's content is a secret (SEC-95): a refusal names the collection and the key, nothing of the content.
"""
from __future__ import annotations

import importlib
import json
import os
import re

import storage as backends
from storage import files

from . import Conflict, Failed, PortError, Refused, TooLarge

SERVICES = ("sandbox", "agent", "credentials", "plugin-data", "credproxy", "delegation", "poll")
SHAPES = ("record", "log", "blob")
MOST = 16 << 20  # bytes of a record's JSON text, of an append, of a log put anew (STO-10)
BLOB = 1 << 30  # bytes of a blob
PARTS = 4  # parts a key has, at most
PART = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_./-]{0,199}")
NAME = re.compile(r"[a-z][a-z0-9-]{0,63}")  # a collection's


# --- a field's check: its value, or Refused with what it takes ------------------------------------------

def good_part(part) -> bool:
    return isinstance(part, str) and PART.fullmatch(part) is not None and ".." not in part and "//" not in part


def _parts(v) -> list:
    if not isinstance(v, list):
        raise Refused("a list of texts")
    for part in v:
        if not good_part(part):
            raise Refused(f"{str(part)[:210]!r} is no part of a key: 1 to 200 letters, digits, '_', '.', '-' and '/', not "
                          "starting with '.', '-' or '/', and holding no '..' or '//'")
    return list(v)


def _json(v) -> bytes:
    """The value's JSON text; Refused, saying nothing of it, where it is not JSON."""
    def plain(x) -> bool:  # what json.dumps takes for a text, and would not give back
        return all(isinstance(k, str) and plain(y) for k, y in x.items()) if isinstance(x, dict) else \
            all(map(plain, x)) if isinstance(x, (list, tuple)) else True
    try:
        if plain(v):
            return json.dumps(v, allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        pass
    raise Refused("not a JSON value")


def _bytes(v) -> bytes:
    if not isinstance(v, (bytes, bytearray, memoryview)):
        raise Refused("bytes")
    return bytes(v)


def _expect(v):
    if v is not None and not isinstance(v, str):
        raise Refused("a version, or none")
    return v


def _whole(low=None):
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or (low is not None and v < low):
            raise Refused("a whole number" + (f" from {low} on" if low is not None else ""))
        return v
    return check


KEY, UNDER, DATA, EXPECT = {"key": (_parts, True)}, {"under": (_parts, False)}, {"data": (_bytes, True)}, {"expect": (_expect, False)}
OPS = {  # {operation: its fields besides `collection`: {name: (check, whether it must be there)}}
    "record.get": KEY,
    "record.put": {**KEY, "value": (_json, True), **EXPECT},
    "record.remove": {**KEY, **EXPECT},
    "record.list": UNDER,
    "log.append": {**KEY, **DATA, "limit": (_whole(0), False)},
    "log.read": {**KEY, "start": (_whole(), False), "most": (_whole(0), False)},
    "log.put": {**KEY, **DATA},
    "log.list": UNDER,
    "log.remove": KEY,
    "blob.put": {**KEY, **DATA},
    "blob.get": KEY,
    "blob.remove": KEY,
}


class Storage:
    """The namespace of `service`, for a process whose environment is `env` (its own, by default)."""

    def __init__(self, service: str, collections: dict, env=None):
        self._open(files, service, collections, env)

    @classmethod
    def over(cls, backend: str, service: str, collections: dict, env=None) -> "Storage":
        """The same over the backend src/storage/<backend>.py: the contract test's alone (STO-13); no service
        names one (STO-03, STO-14)."""
        self = cls.__new__(cls)
        self._open(importlib.import_module(f"storage.{backend}"), service, collections, env)
        return self

    def _open(self, backend, service, collections, env) -> None:
        if service not in SERVICES:
            raise Refused(f"there is no service '{service}' (there are: {', '.join(SERVICES)})")
        for name, (shape, parts) in collections.items():
            if not NAME.fullmatch(name) or shape not in SHAPES or parts not in range(1, PARTS + 1):
                raise Refused(f"the collection {name!r}: a name, one of {', '.join(SHAPES)}, and 1 to {PARTS} parts of a key")
        self.service, self.collections = service, dict(collections)
        try:
            self.backend = backend.Backend(service, self.collections, os.environ if env is None else env)
        except backends.Broken as e:
            raise Refused(str(e)) from None

    def check(self, op: str, args: dict) -> dict:
        """STO-04: the fields `args` as the operation `op` takes them, or Refused naming what is wrong."""
        if op not in OPS:
            raise Refused(f"the storage has no operation '{op}' (there are: {', '.join(OPS)})")
        if not isinstance(args, dict):
            raise Refused(f"{op}: its fields are a map")
        fields = OPS[op]
        for name in args:
            if name != "collection" and name not in fields:
                raise Refused(f"{op}: there is no field '{name}' (there are: collection, {', '.join(fields)})")
        collection = args.get("collection")
        if not isinstance(collection, str) or collection not in self.collections:
            raise Refused(f"{op}: the {self.service} service has no collection {collection!r} (it has: {', '.join(self.collections)})")
        shape, parts = self.collections[collection]
        if op.split(".")[0] != shape:
            raise Refused(f"{op}: the collection {collection} is one of {shape}s")
        given = {"collection": collection}
        for name, (check, needed) in fields.items():
            if name not in args:
                if needed:
                    raise Refused(f"{op}: the field '{name}' is missing")
                continue
            try:
                given[name] = check(args[name])
            except Refused as e:
                raise Refused(f"{op}: {name}: {e}") from None
        if "key" in given and len(given["key"]) != parts:
            raise Refused(f"{op}: a key of {collection} has {parts} part{'s'[:parts > 1]}, not {len(given['key'])}")
        if len(given.get("under", ())) > parts:
            raise Refused(f"{op}: a key of {collection} has {parts} part{'s'[:parts > 1]}: under names its first ones")
        return given

    def ask(self, op: str, args: dict | None = None):
        """Operation `op` with the fields `args`: its answer."""
        given = self.check(op, {} if args is None else args)
        where = " ".join([given["collection"], *given.get("key", given.get("under", []))])
        for field, most in (("value", MOST), ("data", BLOB if op.startswith("blob.") else MOST)):
            if len(given.get(field, b"")) > most:
                raise TooLarge(f"{op}: {where}: {len(given[field])} bytes, more than {most}")
        try:
            return getattr(self, op.replace(".", "_"), self._plain)(op, given)
        except (backends.Broken, OSError) as e:
            raise Failed(f"{op}: {self._why(where, e)}") from None
        except backends.Conflict:
            raise Conflict(f"{op}: {where}: it is not as expected: it has changed, is gone or is there already") from None
        except backends.TooLarge:
            raise TooLarge(f"{op}: {where}: it would hold more than {given['limit']} bytes") from None

    @staticmethod
    def _why(where: str, e: Exception) -> str:
        """Why the backend could not, naming the item; an OSError's reason in words alone."""
        return f"{where}: {(e.strerror or 'the backend could not') if isinstance(e, OSError) else e}"

    def _plain(self, op: str, given: dict):
        """An operation whose answer is the backend's own."""
        return getattr(self.backend, op.replace(".", "_"))(*given.values())

    def log_append(self, op, given):
        return self.backend.log_append(given["collection"], given["key"], given["data"], given.get("limit"))

    def log_read(self, op, given):
        found = self.backend.log_read(given["collection"], given["key"], given.get("start", 0), given.get("most"))
        return found and dict(zip(("start", "data", "end"), found))

    def log_list(self, op, given):
        return sorted(k for k in self.backend.log_list(given["collection"], given.get("under", [])) if all(map(good_part, k)))

    @staticmethod
    def _value(found) -> dict:
        data, version = found
        try:
            return {"value": json.loads(data), "version": version}
        except (ValueError, RecursionError):
            raise backends.Broken("what is kept is no JSON") from None

    def record_get(self, op, given):
        found = self.backend.record_get(given["collection"], given["key"])
        return found and self._value(found)

    def record_list(self, op, given):
        said = []
        for key, found in self.backend.record_list(given["collection"], given.get("under", [])):
            if not all(map(good_part, key)):
                continue
            try:
                if isinstance(found, Exception):
                    raise found
                said.append({"key": key, **self._value(found)})
            except (backends.Broken, OSError) as e:
                why = Failed(f"{op}: {self._why(' '.join([given['collection'], *key]), e)}")
                said.append({"key": key, "error": {"kind": why.kind, "message": why.message}})
        return sorted(said, key=lambda r: r["key"])


__all__ = ["Storage", "PortError", "Refused", "Conflict", "TooLarge", "Failed", "SERVICES"]
