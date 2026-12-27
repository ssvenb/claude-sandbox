"""Runs' records on this machine (the sandbox service keeps them: kept.py), what a driver asks of them, and a
run's deletion: for good, or kept while something keeps it.

    record(env, run_id)            a run's record, None for none
    records(env)                   {RUN_ID: record} of every run this machine keeps a record of
    amend(env, run_id, change)     a run's record changed in place by change(rec), no other's change in
                                   between lost: whether it has one
    works_on(rec), project_of(rec) the branch the run works on (SET-82, SET-86) and its project
    project_files(recs)            the projects' files elsewhere that these records name (INST-138)
    target_keys(target, works_on)  what a new run's record keeps of its target branch (SET-88)
    resumed(env, run_id)           a run resumed: the time kept (SET-87), its deleted mark cleared (SVC-66);
                                   whether it has a record; refused where it is being deleted (SVC-70)
    delete_run(env, run_id, project)
                                   its last session deleted (SVC-53): deleted for good, unless an item
                                   that is not done is listed on its branch, the view cannot be trusted,
                                   or a run it started has a record (SVC-54..SVC-56): then kept, its
                                   record marked `"deleted": true`. What failed, as agents.forget_run says it
    sweep_deleted_runs(env, say)   the kept runs that nothing keeps any more deleted for good (SVC-57..
                                   SVC-60, SVC-62): the sweep's container's alone (sweeper.py, SVC-65); its exit status
    sweep_now(env, say)            one asked of that container (SBX-55): each line it says, its exit status: run.sh --sweep-runs (SVC-61)

A record's keys besides pin's (config.pin): "project" (its project, a project group's run's the one it
was started on, else ""), "group" (a project group's run's group, else ""), "works_on" (the branch it works on), "role", "parent" (the RUN_ID of the
orchestrator run that started it, else ""), "target" (its target branch's name) or "target_default"
(true: its target is the repo's default branch), neither in a record created before SET-88, "started"
(ISO 8601, UTC), "deleted" (true while kept) and "deleting" (true once it is being deleted for good: its
record goes last, so that a deletion cut short is taken up by the next sweep, and no resume takes it).

Asked while the sandbox service does not answer, each refuses (Die) with its message (SVC-69).
"""
from __future__ import annotations

import datetime
import re

from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import sweep_now as asks_for_a_sweep

from . import Die, config, get_logger, kept as store

LOG = get_logger("driver interface")

RUN_ID = re.compile(r"[0-9a-f]{6}")
DELETED = "deleted"  # a kept run's mark (SVC-54)
DELETING = config.DELETING  # the mark of one that is being deleted for good


def record(env: dict, run_id: str) -> dict | None:
    if not isinstance(run_id, str) or not RUN_ID.fullmatch(run_id):
        return None
    return store.run(env, run_id)


def records(env: dict) -> dict:
    found, unread = listed(env)
    for run_id, why in unread.items():
        LOG.warning(f"run {run_id}: its record cannot be read: {why}; the run is left out")
    return found


def listed(env: dict) -> tuple[dict, dict]:
    """({RUN_ID: record}, {RUN_ID: why} of the runs whose record cannot be read): for what decides on a deletion,
    as any run may be the parent such a record names (SVC-56, SVC-69)."""
    found, unread = store.runs(env)
    return tuple({run_id: said for run_id, said in part.items() if RUN_ID.fullmatch(run_id)} for part in (found, unread))


def amend(env: dict, run_id: str, change) -> bool:
    """A run's record changed by `change(rec)` (which changes the dict it is given), so that no other's change
    in between is lost: it may be called again, on the record as it is then. False where the run has no
    record: nothing is put."""
    def changed(rec):
        if rec is not None:
            change(rec)
        return rec
    return store.change_run(env, run_id, changed) is not None


def _text(value) -> str:
    return value if isinstance(value, str) else ""


def project_files(recs) -> list[str]:
    """The projects' files that these records name: those of runs on a project's file elsewhere than among the projects' (INST-138)."""
    return sorted({rec["file"] for rec in recs if isinstance(rec.get("file"), str)})


def works_on(rec: dict) -> str:
    """The branch the run works on (SET-82); for a record that keeps none (SET-86), the branch a
    project group's run was started on (ORC-235), else its own branch name, else ""."""
    on = rec.get("on") if isinstance(rec.get("on"), dict) else {}
    return _text(rec.get("works_on")) or _text(on.get("branch")) or _text(rec.get("branch"))


def project_of(rec: dict) -> str:
    on = rec.get("on") if isinstance(rec.get("on"), dict) else {}
    return _text(rec.get("project")) or _text(on.get("project"))


def target_keys(target: str, works_on: str) -> dict:
    """A new run's target branch as its record keeps it (SET-88): {"target": name}, each `{branch}`
    replaced by the branch the run works on (SET-16), for a target it is given or its role's
    (`target`, TARGET_BRANCH as SET-13 resolves it), else {"target_default": True}."""
    return {"target": target.replace("{branch}", works_on)} if target else {"target_default": True}


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def resumed(env: dict, run_id: str) -> bool:
    """A run resumed: the time kept (SET-87) and its deleted mark cleared (SVC-66), at once: of a resume and
    a sweep, the first to change the record wins (SVC-60, SVC-70). False where it has none."""
    def change(rec):
        if rec is None:
            return None
        config.not_deleting(run_id, rec)
        return {**{k: v for k, v in rec.items() if k != DELETED}, "started": now()}
    return store.change_run(env, run_id, change) is not None


def children(run_id: str, recs: dict) -> list[str]:
    """The runs whose records name `run_id` as their parent (SET-83)."""
    return [r for r, rec in recs.items() if r != run_id and rec.get("parent") == run_id]


def items(view: dict) -> list[dict]:
    """A view's items: its sections' and its run items."""
    found = [i for s in view.get("lists") or [] if isinstance(s, dict) for i in s.get("items") or []]
    found += list(view.get("run_items") or [])
    return [i for i in found if isinstance(i, dict)]


def open_on(view: dict, branch: str) -> list[dict]:
    """The items of the view that are not done (SVC-54) on `branch`."""
    return [i for i in items(view) if branch and i.get("branch") == branch and i.get("status") != "done"]


def untrusted(view) -> str:
    """Why a view cannot be trusted to list nothing (SVC-55, SVC-58): "" where it can."""
    from interfaces.service.host.poll import STILL_COMPOSING
    if not isinstance(view, dict):
        return "the polling service answered no view"
    failed = [s for s in view.get("sources") or [] if isinstance(s, dict) and s.get("last_call") == "failed"]
    if failed:
        return "; ".join(f"plugin {s.get('plugin')}'s source {s.get('source')} failed: {s.get('error')}" for s in failed)
    if view.get("described") is not True:
        return "its view is not described yet"
    if STILL_COMPOSING in (view.get("notes") or []):
        return "its view is still being composed"
    if not isinstance(view.get("sources"), list):
        return "its view says nothing of its sources' last calls"
    return ""


class NoAnswer(Exception):
    pass


def refreshed(env: dict, project: str) -> dict:
    """Project `project`'s view, its sources called again (POLL-17); NoAnswer where the polling
    service does not answer."""
    from . import views
    try:
        return views.connect(env=env).refresh(project)
    except (views.Failed, views.Refused, OSError, ValueError) as e:
        raise NoAnswer(f"the polling service did not answer: {e}") from None


def keeper(env: dict, run_id: str, rec: dict, project: str = "") -> str:
    """Why the run is kept rather than deleted for good (SVC-54..SVC-56), "" where nothing keeps it."""
    recs, unread = listed(env)
    started = children(run_id, recs)
    if started:
        return f"run {started[0]}, which it started, has a record"
    if unread:
        return f"it may have started run {next(iter(unread))}, whose record cannot be read"
    project, branch = project_of(rec) or project, works_on(rec)
    if not (project and branch):
        return ""
    try:
        view = refreshed(env, project)
    except NoAnswer as e:
        return str(e)
    why = untrusted(view)
    if why:
        return f"project {project}: {why}"
    found = open_on(view, branch)
    if found:
        return f"{found[0].get('ref') or found[0].get('title') or 'an item'} is open on its branch {branch}"
    return ""


def forget(env: dict, run_id: str) -> list[str]:
    from . import agents
    return agents.forget_run(run_id, env=env)


def deleting(env: dict, run_id: str, only_kept: bool = False) -> bool:
    """The run's record marked as that of a run being deleted, before any service is told. False where there is
    none or, with `only_kept`, where it is a kept run's no more (it was resumed: SVC-60)."""
    def change(rec):
        if rec is None or (only_kept and rec.get(DELETED) is not True):
            return None
        return {**rec, DELETED: True, DELETING: True}
    return store.change_run(env, run_id, change) is not None


def delete_run(env: dict, run_id: str, project: str = "") -> list[str]:
    """A run's last session deleted, by whatever driver (SVC-53): the run deleted for good, unless
    something keeps it (keeper): then its record is marked deleted and nothing is told (SVC-54).
    `project`: the session's, where the record keeps none. What failed."""
    env = dict(env)
    rec = record(env, run_id)
    if rec is None:
        return forget(env, run_id)
    # One whose deletion was cut short is deleted, whatever is listed by now.
    why = "" if rec.get(DELETING) else keeper(env, run_id, rec, project)
    if not why:
        deleting(env, run_id)
        return forget(env, run_id)
    amend(env, run_id, lambda rec: rec.update({DELETED: True}))
    return []


def kept(env: dict) -> dict:
    """The kept runs' records: {RUN_ID: record} of those marked deleted."""
    return {r: rec for r, rec in records(env).items() if rec.get(DELETED) is True}


def sweep_deleted_runs(env: dict, say) -> int:
    """The sweep (SVC-57..SVC-62): each project a kept run keeps refreshed, and each kept run with no
    open item on its branch and no child with a record deleted for good, children before their
    parents; a project whose view cannot be trusted skipped, and none deleted while a run's record cannot be
    read, which may name it as its parent (SVC-69), but one whose deletion had begun. 0, or 1 where the polling service did
    not answer or a deletion for good failed. Another sweep running: nothing done, 0."""
    env = dict(env)
    try:
        with store.sweeping(env):
            return _sweep(env, say)
    except store.Busy:
        say("Another sweep of the kept runs is running already: this one deletes nothing.")
        return 0


def sweep_now(env: dict, say) -> int:
    try:
        with asks_for_a_sweep(env) as stream:
            for said in stream:
                if "error" in said:
                    raise Die(said["error"]["message"])
                if "line" in (event := said.get("event") or {}):
                    say(event["line"])
                elif "exit" in event:
                    return event["exit"]
    except Error as e:
        raise Die(e.message) from None
    raise Die("the sandbox service went before the sweep was over")


def _sweep(env: dict, say) -> int:
    status = 0
    found = kept(env)
    held = set()  # kept by an open item, or of a project skipped
    kept_yet = {r: rec for r, rec in found.items() if not rec.get(DELETING)}  # the others: a deletion cut short, to end
    for project in sorted({project_of(rec) for rec in kept_yet.values()} - {""}):
        mine = [r for r, rec in kept_yet.items() if project_of(rec) == project]
        try:
            view = refreshed(env, project)
        except NoAnswer as e:
            say(f"Skipped project {project}: {e}")
            held.update(mine)
            status = 1
            continue
        why = untrusted(view)
        if why:
            say(f"Skipped project {project}: {why}")
            held.update(mine)
            continue
        held.update(r for r in mine if open_on(view, works_on(found[r])))
    todo = [r for r in found if r not in held]
    said = set()  # the records that cannot be read, each said once
    while True:  # children first: a parent whose last child went goes in the same sweep (SVC-59)
        recs, unread = listed(env)
        if unread:
            todo = [r for r in todo if r not in kept_yet]
        for run_id in unread.keys() - said:
            say(f"Deleted no kept run anew: the record of run {run_id} cannot be read, and may name one as its parent: {unread[run_id]}")
            said.add(run_id)
        ready = [r for r in todo if not children(r, recs)]
        if not ready:
            break
        for run_id in ready:
            todo.remove(run_id)
            if not deleting(env, run_id, only_kept=True):  # resumed meanwhile (SVC-60)
                continue
            failed = forget(env, run_id)
            say(f"Deleted run {run_id} for good.")
            for why in failed:
                say(f"  run {run_id}: {why}")
                status = 1
    return status
