"""What the user has entered (interfaces/driver/host/entered.py), for a test in whose process no service answers: a directory in the shape of an export stands in for the two
that keep it, the one that SANDBOX_SETTINGS_DIR names in the environment asked with, else ~/.config/claude-sandbox: settings.json, roles.json, groups/<name>.json,
projects/<name>.json, auth.json, auth-files/<entry>/<field without File>. The product reads none of it."""
import base64
import hashlib
import json
import os
import shutil
from pathlib import Path

from common.host import google_account
from interfaces.driver.host import auth, entered, plan, settings_job
from interfaces.service.host.client import Error, file_token
from interfaces.service.host.credentials import Credentials


WHERE = "ENTERED_HERE"  # names that directory in an environment in which the product has set SANDBOX_SETTINGS_DIR for plugin code (AUTH-24) or has taken it out (SET-31)
_last: dict = {}  # where it was for the environment asked with last, of a test that names it by SANDBOX_SETTINGS_DIR alone


def folder(env) -> Path:
    named = env.get(WHERE) or env.get("SANDBOX_SETTINGS_DIR")
    if not env.get(WHERE) and named in (plan.SETTINGS, str(entered.settings_dir())):
        named = os.environ.get("SANDBOX_SETTINGS_DIR") or _last.get("folder")
    _last["folder"] = str(Path(named or Path(env.get("HOME") or os.path.expanduser("~"), ".config/claude-sandbox")).absolute())
    return Path(_last["folder"])


def _json(path: Path):
    return json.loads(path.read_text()) if path.is_file() else None


def held(env) -> dict:
    """{name: what it holds}, as the sandbox service has it."""
    at = folder(env)
    named = {f"{sort}:{f.stem}": _json(f) for sort in ("group", "project") for f in sorted((at / f"{sort}s").glob("*.json")) if not f.name.startswith(".")}
    return {name: value for name, value in {"system": _json(at / "settings.json"), "roles": _json(at / "roles.json"), **named}.items() if value is not None}


def files_of(env, name: str) -> dict:
    at = folder(env) / "auth-files" / name
    return {f.name: f.read_bytes() for f in sorted(at.iterdir()) if f.is_file()} if at.is_dir() else {}


def authentications(env) -> dict:
    """{entries, files, versions}, as the credentials service has them."""
    at, entries = folder(env), _json(folder(env) / "auth.json") or {}
    files = {d.name: {f"{field}File": {"kind": settings_job.described(data, f"{field}File"), "size": len(data), "modified": int((d / field).stat().st_mtime)}
                      for field, data in files_of(env, d.name).items()} for d in sorted((at / "auth-files").glob("*/")) if files_of(env, d.name)}
    return {"entries": entries, "files": files, "versions": {f"auth:{name}": version(entry) for name, entry in entries.items()}}


def version(value) -> str:
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()


def authentication(env, name: str, mint: bool = False) -> dict:
    """GOOGLE names what the credentials service would have signed: {provider, token} as JSON in the environment; without, what the one of that HOME signs, where a test has one."""
    entry, files = (_json(folder(env) / "auth.json") or {})[name], files_of(env, name)
    signed = mint and entry.get("type") == auth.GOOGLE and auth.CREDENTIAL not in files
    return {"entry": entry, "files": files, "version": version(entry),
            **({"google": json.loads(env["GOOGLE"]) if env.get("GOOGLE") else _signed(env, name)} if signed else {})}


def _signed(env, name: str) -> dict:
    try:
        return Credentials(file_token(entered.EXECUTOR, env), env).authentication(name, True)["google"]
    except Error:
        return {"why": "the sandbox is not registered with Google"}


def planned(env, into: Path) -> Path:
    """The settings directory that a stage has of a run's plan: the test's own, or, where an authentication there is on the sandbox's own identity, a copy with its credential (USR-12)."""
    at, entries = folder(env), _json(folder(env) / "auth.json")
    own = [name for name, entry in (entries if isinstance(entries, dict) else {}).items() if isinstance(entry, dict) and entry.get("type") == auth.GOOGLE and auth.CREDENTIAL not in files_of(env, name)]
    signed = {name: google for name in own if (google := authentication(env, name, True)["google"]).get("token")}
    if not signed:
        return at
    shutil.rmtree(into, ignore_errors=True)
    shutil.copytree(at, into)
    for name, google in signed.items():
        place = into / "auth-files" / name
        place.mkdir(parents=True)
        (place / "token").write_text(google["token"])
        (place / auth.CREDENTIAL).write_bytes(google_account.federated(google["provider"], str(place / "token")))
    return into


def standing_in(env) -> entered.Entered:
    """of(): each time as the directory is by then."""
    if entered._now is not None:
        return entered._now
    env, there = dict(env), held(env)
    return entered.Entered(there, {name: version(value) for name, value in there.items()}, lambda: authentications(env), lambda name, mint: authentication(env, name, mint))


def keep(env, kept: dict) -> None:
    """What a save is to have kept, written as the services keep it."""
    at = folder(env)

    def write(path: Path, data: bytes | None) -> None:
        if data is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    for old, new in kept.pop("renamed", {}).items():
        shutil.copytree(at / "auth-files" / old, at / "auth-files" / new, dirs_exist_ok=True)
    for name, value in kept.items():
        if name == "entries":
            write(at / "auth.json", json.dumps(value).encode())
            for its in (at / "auth-files").glob("*/"):  # with an entry go its files
                if its.name not in value:
                    shutil.rmtree(its)
        elif name == "files":
            for entry, fields in value.items():
                for field, file in fields.items():
                    write(at / "auth-files" / entry / field.removesuffix("File"), file and base64.b64decode(file["data"]))
        else:
            sort, _, own = name.partition(":")
            write(at / ({"system": "settings.json", "roles": "roles.json"}.get(name) or f"{sort}s/{own}.json"), value and json.dumps(value).encode())


def asked(env, what: dict) -> dict:
    """A driver's request answered as the service that keeps it would, the job `settings` in this process: {"ok"} or {"error"}."""
    named = what.get("read") or what.get("save") or what.get("remove") or ""
    its = "file" in what or named == "auth" or str(named).startswith("file:")
    known = authentications(env)
    now = {"of": "authentications", "held": {k: known[k] for k in ("entries", "files")}} if its else {"of": "settings", "held": held(env)}
    said = json.loads(json.dumps(settings_job.answer(dict(env), json.loads(json.dumps({**what, **now})))))
    keep(env, said.pop("keep", {}))
    return said
