"""What the driver interface keeps on this machine: the runs' records and what each project's agent last
offered, records of the sandbox service (SBX-17), which takes their content as it comes. Nothing else of the
driver interface or a driver asks for them, and none keeps a file of its own.

    run(env, run_id)               a run's record, None for none
    runs(env)                      {RUN_ID: record} of every run that has one
    change_run(env, run_id, change)
                                   the record replaced by change(record, or None where there is none): what
                                   change answered, None where that was None (nothing is put). Another
                                   process's change in between is never lost (SBX-18): the record is read
                                   again, and changed again
    remove_run(env, run_id)        the record gone
    offers(env), offer(env, project, what)
                                   {project: what its agent last offered}; a project's kept
    sweeping(env)                  held by one sweep of the kept runs at a time (SBX-19): Busy for another

A record that cannot be read is a refusal (Die) with the service's own message, never no record (SVC-69).
"""
from __future__ import annotations

from contextlib import contextmanager

from common.host import Die, get_logger
from interfaces.service.host.client import Error, Unreachable
from interfaces.service.host.sandbox import Records

RECORDS, OFFERS = "run-records", "offers"  # its collections, and the one key of the second
LOG = get_logger("driver interface")


class Busy(Exception):
    """Another sweep of the kept runs is running."""


class Unreadable(Die):
    """The service answers, but what it keeps there cannot be read."""


def _asked(ask, *args):
    try:
        return ask(*args)
    except Error as e:
        raise (Die if isinstance(e, Unreachable) or e.kind != "failed" else Unreadable)(e.message) from None


def _get(env: dict, collection: str, key: str) -> tuple[dict | None, str | None]:
    """(the record, its version), (None, None) for none."""
    found = _asked(Records(env).get, collection, key)
    if found is None:
        return None, None
    if not isinstance(found["value"], dict):
        raise Unreadable(f"the record {collection} {key} of the sandbox service holds no JSON object")
    return found["value"], found["version"]


def _change(env: dict, collection: str, key: str, change) -> dict | None:
    while True:
        value, version = _get(env, collection, key)
        new = change(value)
        if new is None:
            return None
        try:
            Records(env).put(collection, key, new, version)
            return new
        except Error as e:
            if e.kind != "conflict":
                raise Die(e.message) from None


def run(env: dict, run_id: str) -> dict | None:
    return _get(env, RECORDS, run_id)[0]


def runs(env: dict) -> dict:
    found = {}
    for said in _asked(Records(env).list, RECORDS):
        [run_id] = said["key"]
        if isinstance(said.get("value"), dict):
            found[run_id] = said["value"]
        else:
            why = said["error"]["message"] if "error" in said else "it holds no JSON object"
            LOG.warning(f"run {run_id}: its record cannot be read: {why}; the run is left out")
    return found


def change_run(env: dict, run_id: str, change) -> dict | None:
    return _change(env, RECORDS, run_id, change)


def remove_run(env: dict, run_id: str) -> None:
    _asked(Records(env).remove, RECORDS, run_id)


def offers(env: dict) -> dict:
    return _get(env, OFFERS, OFFERS)[0] or {}


def offer(env: dict, project: str, what: dict) -> dict:
    """Every project's, once `project`'s is `what`. A record of them that cannot be read is begun anew: each
    agent offers again as it is ready."""
    def change(known):
        return None if (known or {}).get(project) == what else {**(known or {}), project: what}
    try:
        return _change(env, OFFERS, OFFERS, change) or offers(env)
    except Unreadable:
        _asked(Records(env).put, OFFERS, OFFERS, {project: what})
        return {project: what}


@contextmanager
def sweeping(env: dict):
    try:
        stream = Records(env).sweep()
    except Error as e:
        if e.kind == "conflict":
            raise Busy(e.message) from None
        raise Die(e.message) from None
    with stream:
        yield
