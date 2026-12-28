"""What the user has entered, as the services keep it since step 6.2 of stage 6 (REQUIREMENTS.md: CFG-29, AUTH-03, AGS-08, USR-19): a test enters it as a driver would, or lays it where the
service that keeps it finds it.

A test, and support.harness's `sb.config`, writes what a run is to go by into a directory of the test's, in the shape that the settings directory had (settings.json, roles.json, groups/, projects/,
auth.json, auth-files/<entry>/<field without File>). Nothing of the product reads that directory: `enter(home, folder)` hands what it holds to the services.

**The forms these tests pin, where the requirements leave them open:**

    the sandbox service's op `settings`, the driver's alone, as before: {"read": what}, {"save": what, "value"}, {"remove": what}; what: `system`, `roles`, `groups`, `projects`,
                                `group:<name>`, `project:<name>`, `role:<name>`. Of `auth` and `file:…` it has nothing any more
    the credentials service's op `settings`, the driver's alone, the same for what that one keeps: {"read": "auth"} → {"config": {entry: {…}}, "files": {entry: {field: {kind, size, modified}}}},
                                {"save": "auth", "value"}, {"file": [entry, field], "data": base64}, {"remove": "file:<entry>/<field>"}
    its op `google`, the driver's alone, the sandbox's own identity (AUTH-37 to AUTH-46); each answers GOOGLE_STATE but a check:
        {}                      as it is
        {"provider": name}      the registered provider's name saved (AUTH-38); `bad_request` naming what is wrong with it
        {"new_key": true}       a second key made (AUTH-45)
        {"check": entry}        the check (AUTH-44) → CHECKED
        {"go_over": entry}      over to the second key (AUTH-46) → CHECKED
      GOOGLE_STATE              {"issuer": text, "provider": text or null, "key_sets": [JWKS, …], "subjects": {entry on the sandbox's own identity: its subject, null where its name is none}};
                                `key_sets` has one, {"keys": [<the key>]}, or, while there is a second key, two: that with both, then that with the new one alone
      CHECKED                   {"ok": true}, or {"ok": false, "step": "exchange" | "credential" | "service account", "status": the HTTP status or null, "said": the error and its description as Google
                                gave them, or why it did not answer}
    the storage port's collections (ARCHITECTURE.md, Step 6.2): sandbox `settings`, records (`system`, `roles`, `group/<name>`, `project/<name>`); credentials `authentications`, one record
                                (`authentications`), `authentication-files`, blobs (entry, field), and `signing`, one record; agent `logins`, blobs (agent)
    an export's FILE (CFG-31)   {"settings": {…}, "roles": {…}, "groups": {name: {…}}, "projects": {name: {…}}, "authentications": {name: {…}}, "authentication-files": {name: {field: base64}}},
                                the field by its whole name (`credentialFile`); an import takes any of these left out
    the broker's operations     `stack.export` {} → that object; `stack.import` {"what": such an object} → a list of texts, what was put there, by which run.sh prints one line each: `settings`, `roles`,
                                `group <name>`, `project <name>`, `authentication <name>`, `file <entry>/<field>`; or refused as every operation is, {"error": text}, the text naming each thing at fault
    the stack's option          `certificates` (STK-37): {path below /usr/local/share/ca-certificates: base64}
    the stack's executor        has them in its container in the directory `/run/stack/certificates`, each at that path (HOST_CERTIFICATES), beside `/run/stack/environment`; one that a test runs as a process looks
                                in the directory that CLAUDE_SANDBOX_CERTIFICATES names in its own environment (never the environment file's); no directory: there are none. A run whose plugin asks for them
                                has them in its plan, at the directory that SANDBOX_HOST_CERTIFICATES names (USR-03)
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

CREDENTIALS, SANDBOX = "credentials", "sessions"  # each service's name as services.py takes it
PROJECT = "project"  # the project that `sb.config` writes (support.harness)
COLLECTIONS = {"sandbox": {"settings": ("record", 1)},
               "credentials": {"authentications": ("record", 1), "authentication-files": ("blob", 2), "signing": ("record", 1)},
               "agent": {"logins": ("blob", 1)}}
HOST_CERTIFICATES = "/run/stack/certificates"
EXPORT = {"settings", "roles", "groups", "projects", "authentications", "authentication-files"}  # an export's keys


# --- asked as a driver --------------------------------------------------------------------------------------------------

def settings(home, _as: str | None = None, **what):
    """The sandbox service's op `settings`: its answer."""
    from acceptance.services import ask
    return ask(home, "settings", what, _as, SANDBOX)


def authentications(home, _as: str | None = None, **what):
    """The credentials service's op `settings`: its answer."""
    from acceptance.services import ask
    return ask(home, "settings", what, _as, CREDENTIALS)


def google(home, _as: str | None = None, **what):
    """The credentials service's op `google`: its answer."""
    from acceptance.services import ask
    return ask(home, "google", what, _as, CREDENTIALS)


def ok(said, what: str = "USR-19"):
    assert isinstance(said, dict) and "ok" in said, f"{what}: answered {str(said)[:1500]}"
    return said["ok"]


def error(said, what: str = "USR-19") -> dict:
    found = said.get("error") if isinstance(said, dict) else None
    assert isinstance(found, dict) and found.get("kind") and found.get("message", "").strip(), f"{what}: answered {str(said)[:1500]}, not refused with a kind and a message"
    return found


def keeps(home) -> bool:
    """Whether the services of `home` keep what the user has entered (step 6.2): the credentials service has the op `settings`. Without, a test's settings lie where the version before reads
    them, and there is nothing to enter: what fails then is what the test looks at, and not every test at its first line."""
    from acceptance.services import address_of, driver_token, greeted
    try:
        with greeted(address_of(home, CREDENTIALS), driver_token(home)) as w:
            return "settings" in w.call("hello")["ok"]["ops"]
    except (OSError, AssertionError):
        return False


# --- entered ------------------------------------------------------------------------------------------------------------

def _json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.is_file() else {}


def staged(folder) -> dict:
    """What the directory `folder` holds, in an export's form."""
    folder = Path(folder)
    named = lambda sub: {f.stem: _json(f) for f in sorted((folder / sub).glob("*.json"))}  # noqa: E731
    files = {d.name: {f"{f.name}File": base64.b64encode(f.read_bytes()).decode() for f in sorted(d.iterdir()) if f.is_file()} for d in sorted((folder / "auth-files").glob("*/"))}
    return {"settings": _json(folder / "settings.json"), "roles": _json(folder / "roles.json"), "groups": named("groups"), "projects": named("projects"),
            "authentications": _json(folder / "auth.json"), "authentication-files": files}


class Refused(AssertionError):
    """A save that a service refused: `.what`, `.error` {kind, message}."""

    def __init__(self, what: str, error: dict):
        super().__init__(f"USR-19: {what} is not saved: {error}")
        self.what, self.error = what, error


def enter(home, folder, lays: bool = False) -> bool:
    """What `folder` holds is what the services of `home` keep from now on, entered as a driver enters it: what is there and is not in `folder` goes. Refused where one is not saved, or, with `lays`, that one is
    laid beside the service, which reads what it keeps at each request: for a test of what a plugin or a run makes of settings that no save takes. False, and nothing done, where they keep nothing yet (keeps())."""
    if not keeps(home):
        return False
    put(home, staged(folder), lays)
    return True


def put(home, new: dict, lays: bool = False) -> None:
    """The same of what is in an export's form."""
    def did(what: str, said, value=None) -> None:
        if "ok" in (said or {}) or what.endswith("(removed)") and (said.get("error") or {}).get("kind") == "not_found":  # a file goes with its authentication
            return
        if not lays or value is None:
            raise Refused(what, (said or {}).get("error") or {"kind": "none", "message": str(said)})
        service, collection, key = ("credentials", "authentications", ["authentications"]) if what == "auth" else ("sandbox", "settings", [what.replace(":", "/")])
        store(home, service).ask("record.put", {"collection": collection, "key": key, "value": value})
    there = ok(settings(home, read="projects"))
    system = settings(home, read="system").get("ok") or {}
    kept = authentications(home, read="auth").get("ok") or {}
    for name in sorted(set(there) - set(new["projects"])):
        did(f"project:{name} (removed)", settings(home, remove=f"project:{name}"))
    if new["authentications"] or kept.get("config"):
        did("auth", authentications(home, save="auth", value=new["authentications"]), new["authentications"])
    for name, files in new["authentication-files"].items():
        for field, data in files.items():
            did(f"file {name}/{field}", authentications(home, file=[name, field], data=data))
    for name, files in kept.get("files", {}).items():
        for field in sorted(set(files) - set(new["authentication-files"].get(name, {}))):
            did(f"file:{name}/{field} (removed)", authentications(home, remove=f"file:{name}/{field}"))
    # Each names what the ones before hold: the groups first, the old ones among them until nothing names them any more
    both = {**new["settings"], "groups": sorted({*new["settings"].get("groups", []), *system.get("groups", [])})}
    did("system", settings(home, save="system", value=both), both)
    did("roles", settings(home, save="roles", value=new["roles"]), new["roles"])
    for sort, held in (("group", new["groups"]), ("project", new["projects"])):
        for name, value in held.items():
            if sort == "project" or name in both["groups"]:
                did(f"{sort}:{name}", settings(home, save=f"{sort}:{name}", value=value), value)
    if both != new["settings"]:
        did("system", settings(home, save="system", value=new["settings"]), new["settings"])


# --- laid through the storage port, where the service that keeps it is not running ----------------------------------------------

def store(home, service: str):
    """The storage port's namespace of the service, with the collections that hold what the user entered."""
    from orchestration.host.storage import Storage
    return Storage(service, COLLECTIONS[service], {**os.environ, "HOME": str(home)})


def lay(home, folder) -> None:
    """What the staged directory `folder` holds is what the sandbox and the credentials service of `home` keep: laid before they start, by a test in which one of them is not there to save it."""
    held = staged(folder)
    named = {"system": held["settings"], "roles": held["roles"], **{f"{sort}/{name}": value for sort in ("group", "project") for name, value in held[f"{sort}s"].items()}}
    for key, value in named.items():
        store(home, "sandbox").ask("record.put", {"collection": "settings", "key": [key], "value": value})
    store(home, "credentials").ask("record.put", {"collection": "authentications", "key": ["authentications"], "value": held["authentications"]})


def keep_login(home, agent: str, data: bytes | str | None) -> None:
    """The login that the agent service of `home` keeps of `agent` (AGS-08), laid before that service starts; None: none."""
    port = store(home, "agent")
    if data is None:
        port.ask("blob.remove", {"collection": "logins", "key": [agent]})
    else:
        port.ask("blob.put", {"collection": "logins", "key": [agent], "data": data.encode() if isinstance(data, str) else data})


def login_of(home, agent: str) -> bytes | None:
    """The login of `agent` that is kept in `home`; None: none."""
    return store(home, "agent").ask("blob.get", {"collection": "logins", "key": [agent]})


def of_the_project(args) -> list:
    """A run's arguments, `--project project` before them where they name neither a project nor a project group: since step 6.2 no run is started without one of the two (CFG-20)."""
    args = [str(a) for a in args]
    return args if {"--project", "--group"} & set(args) else ["--project", PROJECT, *args]


# --- what is kept, by the names it had as files: for tests of a server, which look at what a save left and change it beside the server ------------------------

FILES = {"settings.json": "system", "roles.json": "roles", "auth.json": "auth"}


class Kept:
    """What the services of `home` keep of what the user has entered: `kept / "roles.json"`, `/ "settings.json"`, `/ "groups/<name>.json"`, `/ "projects/<name>.json"`, `/ "auth.json"` and
    `/ "auth-files/<entry>/<field without File>"`, each a Held. Until the services keep it (keeps()) each is the file of that name in the settings directory `~/.config/claude-sandbox`."""

    def __init__(self, home):
        self.home, self.new = Path(home), False

    def moved(self) -> bool:
        self.new = self.new or keeps(self.home)
        return self.new

    def __truediv__(self, name) -> Held:
        return Held(self, str(name))


class Held:
    """One of them, with the names of pathlib's: `.read_text()` (JSON's text; FileNotFoundError where there is none), `.read_bytes()`, `.write_text(text)` entered as a driver enters it,
    `.unlink()`, `.exists()`; `.lay(value)`: what no save would take, laid in the storage port beside the service, which is taken to read what it keeps at each request."""

    def __init__(self, kept: Kept, name: str):
        self.kept, self.name, self.file = kept, name, kept.home / ".config/claude-sandbox" / name
        folder, _, rest = name.partition("/")
        self.what = FILES.get(name) or f"{folder.removesuffix('s')}:{rest.removesuffix('.json')}"
        self.entry = (rest.partition("/")[0], rest.partition("/")[2] + "File") if folder == "auth-files" else None

    def __truediv__(self, name) -> Held:
        return Held(self.kept, f"{self.name}/{name}")

    def __str__(self) -> str:
        return self.name

    def _port(self, op: str, **more):
        if self.entry:
            return store(self.kept.home, "credentials").ask(f"blob.{op}", {"collection": "authentication-files", "key": list(self.entry), **more})
        if self.what == "auth":
            return store(self.kept.home, "credentials").ask(f"record.{op}", {"collection": "authentications", "key": ["authentications"], **more})
        return store(self.kept.home, "sandbox").ask(f"record.{op}", {"collection": "settings", "key": [self.what.replace(":", "/")], **more})

    def read_bytes(self) -> bytes:
        if not self.kept.moved():
            return self.file.read_bytes()
        found = self._port("get") if self.entry or self.what == "auth" else settings(self.kept.home, read=self.what).get("ok")  # the port, for a secret, which no service answers
        if found is None:
            raise FileNotFoundError(self.name)
        return found if self.entry else json.dumps(found["value"] if self.what == "auth" else found).encode()

    def read_text(self) -> str:
        return self.read_bytes().decode()

    def exists(self) -> bool:
        try:
            self.read_bytes()
        except FileNotFoundError:
            return False
        return True

    def write_bytes(self, data: bytes) -> None:
        if not self.kept.moved():
            for folder in (self.file.parent.parent, self.file.parent):
                folder.mkdir(parents=True, exist_ok=True, mode=0o700)
            self.file.write_bytes(data)
            if self.entry or self.what == "auth":
                self.file.chmod(0o600)
            return
        if self.entry:
            said = authentications(self.kept.home, file=list(self.entry), data=base64.b64encode(data).decode())
        else:
            said = (authentications if self.what == "auth" else settings)(self.kept.home, save=self.what, value=json.loads(data))
        if "ok" not in (said or {}):
            raise Refused(self.name, (said or {}).get("error") or {"kind": "none", "message": str(said)})

    def write_text(self, text: str) -> None:
        self.write_bytes(text.encode())

    def lay(self, value) -> None:
        if not self.kept.moved():
            self.write_text(json.dumps(value))
        else:
            self._port("put", value=value)

    def unlink(self) -> None:
        if not self.kept.moved():
            return self.file.unlink()
        said = authentications(self.kept.home, remove=f"file:{'/'.join(self.entry)}") if self.entry else settings(self.kept.home, remove=self.what)
        assert "ok" in said, f"USR-19: {self.name} is not removed: {said}"
        return None


def served(home, env: dict, root) -> object:
    """For a fixture that starts a server's services one by one: the credentials service of `home` beside them where none answers yet (its Daemon, to stop, else None), and what the fixture has written into
    `~/.config/claude-sandbox` entered, where the services keep it and nothing is entered yet."""
    from acceptance.services import service_daemon
    started = service_daemon(home, (CREDENTIALS, CREDENTIALS), env, root=root)
    folder = Path(home) / ".config/claude-sandbox"
    if keeps(home) and (folder / "settings.json").is_file() and not settings(home, read="system").get("ok"):
        put(home, staged(folder))
    return started
