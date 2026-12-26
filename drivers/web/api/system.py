"""The dashboard's one-call view, and what the server says of itself."""
from domain import projects, recorded, roles, state, system
from fastapi import APIRouter, Depends

from api import models as m
from api.common import Conf, Route, conf

router = APIRouter(route_class=Route)


@router.get("/api/state", response_model=m.AppState)
def get_state(c: Conf = Depends(conf)):
    """Everything the dashboard draws, in one call."""
    recs = recorded.every()
    with state.lock:
        live = [s.json(recs) for s in state.sessions.values()]
    names = projects.projects(c.projects_file)
    return {"projects": names, "groups": projects.groups(), "project_groups": {n: projects.group_of(n) for n in names},
            "roles": roles.about(), "default_role": roles.default_role(), "projects_file": str(c.projects_file),
            "sessions": live, "runs": recorded.listed(recs)}


@router.get("/api/server", response_model=m.ServerInfo)
def get_server():
    return {"commit": system.RUNS, "update": system.UPDATE}
