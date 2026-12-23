"""The sessions: started, listed, stopped, deleted (with what of their run to tidy up), and their plugins' commands."""
from typing import Optional

from domain import plugins, projects, recorded, sessions, state
from fastapi import APIRouter, Depends

from api import models as m
from api.common import Conf, Route, conf, dumps, session

router = APIRouter(route_class=Route)


@router.get("/api/sessions", response_model=m.Sessions)
def list_sessions():
    recs = recorded.every()
    with state.lock:
        return {"sessions": [s.json(recs) for s in state.sessions.values()]}


@router.post("/api/sessions", response_model=m.Session, status_code=201)
def create_session(req: m.NewSession, c: Conf = Depends(conf)):
    if not (req.project or req.group):
        raise ValueError("a session is a project's or a project group's")
    if req.project and req.project not in projects.projects(c.projects_file):
        raise ValueError("not a configured project")
    if req.group and req.group not in projects.groups():
        raise ValueError("not a configured project group")
    if req.group and req.project and projects.group_of(req.project) != req.group:  # ORC-233
        raise ValueError("a project group's run is started on one of the group's projects")
    s = sessions.start(req.project, req.kind, req.run_id, req.task, dumps(req.images), role=req.role, branch=req.branch,
                       group=req.group, base=req.base)
    recs = s.records()
    with state.lock:
        return s.json(recs)


@router.get("/api/sessions/{sid}", response_model=m.Session)
def get_session(sid: str):
    s = session(sid)
    recs = s.records()
    with state.lock:
        return s.json(recs)


@router.delete("/api/sessions/{sid}", response_model=m.Failed)
def delete_session(sid: str, req: Optional[m.Tidy] = None):
    """Gone from the list, stopped first if it still runs; with `tidy`, the urls of its run's items
    the page's user said yes to tidying up too (cleanup-offers). The last session of its run takes
    the run's plugin servers with it (VS Code's container and data), and what its agent kept of it
    (its home copy), unless something keeps the run (SVC-53..SVC-56). A project group's has no
    plugins: nothing to tidy, no servers; the last session of an orchestrator's run takes the
    sessions that run started with it, their branches and pull requests left as they are (ORC-103):
    those first, so that whether the orchestrator's run is kept is decided on what is left of them
    (SVC-56). Says which failed."""
    s = session(sid)
    failed = []
    if s.group and s.run_id:
        with state.lock:
            last = not any(o is not s and o.run_id == s.run_id for o in state.sessions.values())
            started = [o for o in state.sessions.values() if last and o.parent == s.run_id]
        for o in started:
            failed += delete(o, [])[0]
    failed += delete(s, req.tidy if req else [])[0]
    return {"failed": failed}


def delete(s, tidy):
    """A session deleted (WEB-104), tidying up those of its run's items: what failed, and whether it
    was its run's last."""
    s.stop()
    # What the page offered came from a refresh (WEB-234): one of the kept view, which a push of an
    # older view may have overwritten, could lack the pull request it said yes to.
    said = plugins.refresh(s.project) if tidy and s.project else None
    with state.lock:
        offered = plugins.offers(s, said)
        sessions.drop(s)
        last = bool(s.run_id) and not any(o.run_id == s.run_id for o in state.sessions.values())
    failed = plugins.tidy(s, tidy, offered)
    if last:
        failed += (plugins.end_servers(s.project, s.run_id) if s.project else []) + sessions.forget_run(s.run_id, s.project)
    return failed, last


@router.post("/api/sessions/{sid}/stop", response_model=m.Ok)
def stop_session(sid: str):
    """Its container goes, its entry stays: to read, to resume."""
    session(sid).stop()
    return {}


@router.get("/api/sessions/{sid}/cleanup-offers", response_model=m.Offers)
def cleanup_offers(sid: str):
    """What its page offers to tidy up before deleting it: an option of the delete dialog each that
    names one (PLG-66), else a yes/no each. Its project's view refreshed
    first (WEB-234): the pull request a run opened a moment ago is offered too, and one closed or
    merged since is not. A project group's has no plugins, so nothing."""
    s = session(sid)
    if not s.project:
        return {"offers": []}
    said = plugins.refresh(s.project)  # its answer itself: a push of an older view cannot hide what it has
    with state.lock:
        found = plugins.offers(s, said)
    return {"offers": [{k: i.get(k) for k in ("url", "ref", "title")}
                       | {"ask": str(i["on_delete"].get("ask") or f"Tidy up {i.get('ref') or i.get('title')} too?"),
                          "option": str(i["on_delete"]["option"]) if i["on_delete"].get("option") else None}
                       for i in found]}


@router.get("/api/sessions/{sid}/plugins/{plugin}/commands/{name}", response_model=m.PluginResult)
def run_plugin_command(sid: str, plugin: str, name: str, arg: str | None = None):
    s = session(sid)
    if not s.project:  # a project group's: no plugins
        return {"result": None}
    return {"result": plugins.plugin_command(s.project, s.run_id, plugin, name, arg)}
