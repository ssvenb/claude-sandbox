#!/usr/bin/env python3
"""CFG-30, CFG-32: what `run.sh --import` hands over put in the place of what is there. Root's program (src/broker/stack.py) starts this in the sweep's container, with an export's object
(CFG-31) on its input; it saves as the web UI does, by the two services' ops and with the driver's token (settings.py), once all of it was found to be such as a save would take.
It prints one JSON object: {"ok": [what was put there, `settings`, `roles`, `group <name>`, `project <name>`, `authentication <name>`, `file <entry>/<field>`]}, {"refused": each thing at
fault}, with which nothing was changed, or {"error": why it could not be done, and what of it was by then}. No secret is in what it says."""
from __future__ import annotations

import base64
import contextlib
import copy
import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":  # as root's program runs it: the core's packages, from the same checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import Die  # noqa: E402
from interfaces.driver.host import checks, config, entered, environment, scopes, settings, settings_job  # noqa: E402
from interfaces.service.host.client import Error  # noqa: E402

PARTS = {"settings": "system", "roles": "roles", "groups": "group", "projects": "project", "authentications": "", "authentication-files": ""}  # an export's, and what a driver calls the first four
NAMED = ("groups", "projects", "authentications", "authentication-files")  # of these each thing by its name


class Faults(list):
    """What is wrong, each with the thing it is wrong with."""

    @contextlib.contextmanager
    def of(self, thing: str):
        try:
            yield
        except (ValueError, Die, Error) as e:
            self.append(f"{thing}: {str(e).removeprefix(f'{thing.partition(chr(32))[2]}: ')}")


def misshapen(what: dict) -> list[str]:
    """What in it has not the form of an export."""
    found = [f"{part}: an export has no such part" for part in what if part not in PARTS]
    for part, its in what.items():
        if part in PARTS and not isinstance(its, dict):
            found.append(f"{part}: not a JSON object")
        elif part in NAMED:
            found += [f"{part}: {name}: not a JSON object" for name, one in its.items() if not isinstance(one, dict)]
            if part == "authentication-files":
                found += [f"file {name}/{field}: not a text" for name, one in its.items() if isinstance(one, dict) for field, data in one.items() if not isinstance(data, str)]
    return found


# --- what there is, and what there is to be ------------------------------------------------------------------------

def there(env: dict) -> entered.Entered:
    """What is entered now, as a driver is shown it: a secret that is set is settings_job.MASKED."""
    held = {name: settings.read(name, env) for name in ("system", "roles")}
    for sort, names in (("group", settings.groups(env)), ("project", settings.projects(env))):
        held.update({f"{sort}:{name}": settings.read(f"{sort}:{name}", env) for name in names})
    found = settings.read("auth", env)
    return entered.Entered({name: its for name, its in held.items() if its is not None}, authentications={"entries": found["config"], "files": found["files"]})


def with_it(now: entered.Entered, what: dict) -> entered.Entered:
    """What there is once `what` was put there."""
    held = {**now.held, **{PARTS[part]: what[part] for part in ("settings", "roles") if part in what},
            **{f"{PARTS[part]}:{name}": its for part in ("groups", "projects") for name, its in what.get(part, {}).items()}}
    return entered.Entered(held, authentications={"entries": {**now.entries, **what.get("authentications", {})}, "files": now.files})


# --- checked, all of it ----------------------------------------------------------------------------------------------

def wrong(env: dict, now: entered.Entered, what: dict) -> list[str]:
    """What a save would refuse, each thing at fault named."""
    if faults := misshapen(what):
        return faults
    faults = Faults()
    then = with_it(now, what)
    saved = {name: {k: "saved" if v == settings_job.MASKED else v for k, v in entry.items()} for name, entry in now.entries.items()}
    with entered.using(entered.Entered({}, authentications={"entries": saved})):
        for name, entry in then.entries.items() if "authentications" in what else ():
            with faults.of(f"authentication {name}"):
                settings_job.with_secrets(env, {name: entry})
    with entered.using(then):
        for name, fields in what.get("authentication-files", {}).items():
            for field, data in fields.items():
                with faults.of(f"file {name}/{field}"):
                    if name not in then.entries:
                        raise ValueError(f"there is no authentication {name}")
                    settings_job.save_file(env, name, field, data)
        if "settings" in what:
            with faults.of("settings"):
                for on_the_way in (lambda old, new: new, both):
                    system = on_the_way(now.system, what["settings"])
                    checks.check_config(env, system, "system")
                    settings_job.unused(env, system, now.system)
                    settings.written(system)
        if "roles" in what:
            with faults.of("roles"):
                settings.written(what["roles"])
            for name, role in what["roles"].items():
                if role != now.roles.get(name):
                    with faults.of(f"role {name}"):
                        settings_job.named(f"role:{name}")
                        checks.check_role(env, role, name, what["roles"])
        for part in ("groups", "projects"):
            for name, its in what.get(part, {}).items():
                with faults.of(f"{PARTS[part]} {name}"):
                    settings_job.save(env, f"{PARTS[part]}:{name}", its)
    return faults


# --- put there ---------------------------------------------------------------------------------------------------------

def both(old: dict, new: dict) -> dict:
    """This machine's settings on the way from `old` to `new`, with the project groups and the agents' profiles of either: what is still to be saved may name those that go."""
    found = copy.deepcopy(new)
    if gone := [g for g in scopes.groups(old) if g not in scopes.groups(new)]:
        found["groups"] = [*scopes.groups(new), *gone]
    for agent in old.get("agents", {}):
        names = {p.get("name") for p in config.profiles_of(new, agent)}
        if left := [p for p in config.profiles_of(old, agent) if p.get("name") not in names]:
            found.setdefault("agents", {}).setdefault(agent, {})["profiles"] = [*config.profiles_of(new, agent), *left]
    return found


def steps(now: entered.Entered, what: dict):
    """(what it is, how settings.py saves it) of each thing, in an order in which each finds what it names; one whose name is None is on the way to another."""
    if entries := what.get("authentications"):
        yield [f"authentication {name}" for name in entries], (settings.save, "auth", {**now.entries, **entries})
    for name, fields in what.get("authentication-files", {}).items():
        for field, data in fields.items():
            yield [f"file {name}/{field}"], (settings.save_file, name, field, base64.b64decode(data))
    last, system, roles = [], what.get("settings"), what.get("roles")
    if new := {name: {k: v for k, v in role.items() if k != "groupSettings"} for name, role in (roles or {}).items() if name not in now.roles}:  # the settings may name it, and it a group and what that one's agent takes
        yield [], (settings.save, "roles", {**now.roles, **new})
    if system is not None:
        first = both(now.system, system)
        yield [] if first != system else ["settings"], (settings.save, "system", first)
        last += [(["settings"], (settings.save, "system", system))] if first != system else []
    for part in ("groups", "projects"):
        for name, its in what.get(part, {}).items():
            yield [f"{PARTS[part]} {name}"], (settings.save, f"{PARTS[part]}:{name}", its)
    if roles is not None:
        yield ["roles"], (settings.save, "roles", roles)
    yield from last
    for group in scopes.groups(now.system) if system is not None else ():
        if group not in scopes.groups(system) and now.group(group) is not None:  # what it held goes with it, as where it is removed in the web UI
            yield [], (settings.remove, f"group:{group}")


def put(env: dict, now: entered.Entered, what: dict) -> dict:
    done = []
    for names, (save, *args) in steps(now, what):
        try:
            save(*args, env)
        except (ValueError, Die) as e:
            if isinstance(e, ValueError) and not done:
                return {"refused": f"{', '.join(names) or 'settings'}: {e}"}
            return {"error": f"{', '.join(names) or 'settings'}: {e}; put there before it: {', '.join(in_order(done)) or 'nothing'}"}
        done += names
    return {"ok": in_order(done)}


def in_order(done: list[str]) -> list[str]:
    """As an export has them."""
    sorts = ["settings", "roles", "group", "project", "authentication", "file"]
    return sorted(done, key=lambda name: sorts.index(name.partition(" ")[0]))


def imported(env: dict, what) -> dict:
    try:
        now = there(env)
        if faults := wrong(env, now, what):
            return {"refused": "; ".join(faults)}
        return put(env, now, what)
    except (ValueError, Die) as e:
        return {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - its message is not said: it may hold a secret
        return {"error": f"what is to be imported could not be worked on ({type(e).__name__})"}


def main() -> int:
    try:
        environment.load()
    except environment.Refused as e:
        said = {"error": str(e)}
    else:
        said = imported(dict(os.environ), json.load(sys.stdin))
    json.dump(said, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
