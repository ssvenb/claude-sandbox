"""What the user has entered, as a driver shows and saves it (USR-19): this machine's settings, the project groups', the projects', the roles', which the sandbox
service keeps, and the authentications with their files, which the credentials service does. Each has the stack's executor check what is saved
(settings_job.py, which says no secret's value).

    read(what)                  what the file holds now, None where there is none: what being `system`, `group:<name>`, `project:<name>`,
                                `roles` or `auth` (the authentications: {config, files}, each secret masked)
    projects(), groups()        {each project: the group its file names, "" for none}; {each project group: the agent its runs take}, in their order
    save(what, value)           the file replaced by `value`, once it is one the sandbox takes; of `role:<name>`, that role alone put in the roles'
    save_file(entry, field, data)   an authentication's file put at its place
    remove(what)                a project's or a group's file gone, `role:<name>` that role
    remove_file(entry, field)   an authentication's file gone
    google(…)                   the sandbox's own identity at Google: what there is of it, or, of a check, what Google said (AUTH-37 to AUTH-46)

Each takes the environment to go by last (this process's: where the service is). What cannot be is a ValueError with why (NotFound, Conflict among them);
a Die says that the service or the stack's executor does not answer, or could not keep it."""
from __future__ import annotations

import json

from common.host import Die
from interfaces.service.host.client import Error
from interfaces.service.host.credentials import Credentials
from interfaces.service.host.sandbox import Settings

MOST = 640 << 10  # bytes a file may hold that is saved (USR-19)


class NotFound(ValueError):
    """What is asked for is not there."""


class Conflict(ValueError):
    """What is asked does not fit what is there."""


class TooLarge(ValueError):
    """More than MOST."""


KINDS = {"not_found": NotFound, "conflict": Conflict, "too_large": TooLarge, "bad_request": ValueError}


def fits(size: int) -> None:
    """TooLarge where a file of the settings may not hold that many bytes."""
    if size > MOST:
        raise TooLarge(f"this is more than a file of the settings may hold: {MOST >> 10} KiB")


def within(data: bytes) -> bytes:
    """`data`, what a file is to hold; TooLarge where that is too much."""
    fits(len(data))
    return data


def written(value) -> bytes:
    """What a file of the settings holds for `value`; TooLarge where that is too much."""
    return within(json.dumps(value, indent=2).encode() + b"\n")


def _asked(call, *args, **how):
    try:
        return call(*args, **how)
    except Error as e:
        raise KINDS.get(e.kind, Die)(e.message) from None


def read(what: str, env=None) -> dict | None:
    try:
        return _asked(Credentials(env=env).read) if what == "auth" else _asked(Settings(env).read, what)
    except NotFound:
        return None


def projects(env=None) -> dict:
    return _asked(Settings(env).read, "projects")


def groups(env=None) -> dict:
    return _asked(Settings(env).read, "groups")


def save(what: str, value: dict, env=None) -> None:
    written(value)  # looked at here too: what is far too large does not fit a request (SVC-22)
    _asked(Credentials(env=env).save, value) if what == "auth" else _asked(Settings(env).save, what, value)


def save_file(entry: str, field: str, data: bytes, env=None) -> None:
    _asked(Credentials(env=env).save_file, entry, field, within(data))


def remove(what: str, env=None) -> None:
    _asked(Settings(env).remove, what)


def remove_file(entry: str, field: str, env=None) -> None:
    _asked(Credentials(env=env).remove_file, entry, field)


def google(env=None, **what) -> dict:
    return _asked(Credentials(env=env).google, **what)

