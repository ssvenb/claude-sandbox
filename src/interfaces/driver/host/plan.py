"""A run's plan (USR-02; ARCHITECTURE.md, A run's plan): what the sandbox service starts a run with, worked out by the stack's executor (plan_job.py, runs.py's
plan_of), so that neither the driver nor the run's process nor its job asks for anything of what the user has entered:

    {run     what the run's process needs of the configuration (runs.py's own)
     files   [{path, data: base64}]: what the run has of what the user has entered (USR-03), by their paths in the plan's directory
     paths   {VARIABLE: path}: which variables are to name them, once they lie where the run's jobs are
     user    {entries: the authentications the run's configuration names (CPX-09)}
     follow  [{entry, path, version}]: the signed tokens among them (USR-12), to be put anew as others are signed (USR-13)}

    names(env, project, owners)   the authentications that the run's configuration names, and those among them that it names to mint with
    gathered(env, agent, enabled, project)   the last four, and what the run's user is warned of: the entries of the authentication file that the run's configuration
                              names, as a settings directory of their own (SETTINGS), each with its files (AUTH-03), on the sandbox's own identity its credential, whose signed
                              token lies under FURTHER; and, where an enabled plugin asks for them, the host's certificates, under CERTIFICATES. Die for more than MOST bytes of
                              them (USR-06), and for an entry to mint with that has no credential (USR-14)
    known(env)                which projects and project groups there are (INST-136), for the sandbox service to tell old images by (its still_there())
    handed()                  this process's plan, what the sandbox service handed its container of it (SEC-116, SEC-117), None for none
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from common.host import Die, google_account
from interfaces.service.host.sandbox import FURTHER, PLACE, laid_out  # noqa: F401  laid_out: the executor's, of what this process was handed
from interfaces.service.host.sandbox import handed as value_handed

from . import auth, config, entered, environment, scopes

MOST = 640 << 10  # bytes of the files together (USR-06)
SETTINGS, CERTIFICATES = "settings", "certificates"  # in the plan: the settings directory the run's jobs find, and the host's certificates
CERTIFICATES_VARIABLE = "SANDBOX_HOST_CERTIFICATES"  # by which a plugin finds those


def handed() -> dict | None:
    found = value_handed("plan")
    return json.loads(found) if found else None


class Gathered:
    """The plan's files as they come together."""

    def __init__(self):
        self.found: list = []  # (path in the plan, what it is to hold, how a message names it)
        self.paths: dict[str, str] = {}
        self.notes: list[str] = []
        self.follow: list[dict] = []

    def add(self, path: str, data: bytes, what: str) -> None:
        self.found.append((path, data, what))

    def dump(self) -> dict:
        size = sum(len(data) for _, data, _ in self.found)
        if size > MOST:  # USR-06
            _, largest, what = max(self.found, key=lambda one: len(one[1]))
            raise Die(f"The files the run is to be handed are {size / 1024:.0f} KiB together, more than {MOST >> 10} KiB: the largest is "
                      f"{what}, {len(largest) / 1024:.0f} KiB ({len(largest)} bytes).")
        return {"files": [{"path": path, "data": base64.b64encode(data).decode()} for path, data, _ in self.found], "paths": self.paths, "follow": self.follow}


def names(env: dict, project, owners) -> tuple[list[str], set[str]]:
    """By a setting of its agent's or an enabled plugin's (`owners`) that names one, or by one within a list or an object of such a setting (a route's, a VPN
    service's). To mint with (USR-12): by one that has no `fills`, or whose `fills` has the entry's credential file."""
    found, minted = [], set()

    def named(spec: dict, name) -> None:
        if not isinstance(name, str) or not name:
            return
        found.append(name)
        if not spec.get("fills") or auth.CREDENTIAL_FILE in spec["fills"]:
            minted.add(name)

    def within(spec: dict, value) -> None:
        if spec.get("type") == "auth":
            named(spec, value)
        elif isinstance(value, list):
            for one in value:
                within(spec.get("items") or {}, one)
        elif isinstance(value, dict):
            for field in spec.get("fields") or []:
                if isinstance(field, dict):
                    within(field, value.get(field.get("key")))
    for owner in owners:
        section = owner.section(project.config or {})
        for spec in config.expand_kinds(owner.settings):
            if spec.get("type") == "auth":
                named(spec, env.get(spec.get("env") or ""))  # as it is after --set
            elif not config.kinds_of(spec):  # whose names are their kinds' own, above: those of this configuration (AUTH-18)
                within(spec, section.get(spec.get("key")))
    return list(dict.fromkeys(found)), minted


def _authentications(out: Gathered, env: dict, wanted: list, minted: set) -> None:
    out.paths["SANDBOX_SETTINGS_DIR"] = SETTINGS  # AUTH-24
    now = entered.of(env)
    entries = now.entries if wanted else {}
    missing = [n for n in wanted if n not in entries]
    if missing:  # its plugin says so too, but knows the plan's file alone
        out.notes.append(f"the configuration names {', '.join(missing)}, which {auth.FILE} has no authentication of")
    held = {}
    for name in [n for n in wanted if n in entries]:
        google = entries[name].get("type") == auth.GOOGLE and name in minted
        one = now.authentication(name, google)
        held[name], files, whose = one["entry"], dict(one["files"]), f"the authentication '{name}'"
        if google and auth.CREDENTIAL not in files:
            token = f"{FURTHER}/{name}/token"
            files[auth.CREDENTIAL] = google_account.federated(auth.on_the_sandboxs(name, one)["provider"], f"{PLACE}/{token}")
            out.add(token, one["google"]["token"].encode(), whose)
            out.follow.append({"entry": name, "path": token, "version": one["version"]})
        for field, data in files.items():
            out.add(f"{SETTINGS}/auth-files/{name}/{field}", data, whose)
    if held:
        out.add(f"{SETTINGS}/auth.json", json.dumps(held).encode(), "the authentications it names")
    there = {path for path, *_ in out.found}
    out.paths.update({var: env[var] for var in config.filled_names(config.declared(env)) if env.get(var) in there})


def certificates() -> dict[str, bytes]:
    """STK-37: what ./install.sh handed over, which the stack's executor's container alone has, by its path below the host's directory."""
    folder = environment.certificates()
    return {str(Path(at, name).relative_to(folder)): Path(at, name).read_bytes() for at, _, files in os.walk(folder) for name in sorted(files)}


def gathered(env: dict, agent, enabled: list, project) -> tuple[dict, list[str]]:
    """({files, paths, follow, user}, what the run's user is warned of)."""
    out = Gathered()
    owners = [config.Owner((), config.kernel(env)), config.Owner(("agents", agent.name), agent.manifest),
              *(config.Owner(("plugins", p.name), {"settings": p.settings}) for p in enabled)]
    wanted, minted = names(env, project, owners)
    _authentications(out, env, wanted, minted)
    if any(p.host_certificates for p in enabled):
        out.paths[CERTIFICATES_VARIABLE] = CERTIFICATES
        for path, data in certificates().items():
            out.add(f"{CERTIFICATES}/{path}", data, f"the host's certificate {path}")
    return {**out.dump(), "user": {"entries": wanted}}, out.notes


def known(env: dict) -> dict:
    """{projects, groups: their names, null where they cannot be read}."""
    try:
        groups = scopes.groups(scopes.load_system(env))
    except Die:
        groups = None  # they cannot be read: none is taken to be gone
    return {"projects": entered.of(env).projects, "groups": groups}
