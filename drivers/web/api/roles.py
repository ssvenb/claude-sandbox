"""The roles, which a session of any project runs as, and this machine's own settings."""
from typing import Any, Dict

from domain import projects, roles
from fastapi import APIRouter, Depends

from api import models as m
from api.common import Conf, Route, conf

router = APIRouter(route_class=Route)


@router.get("/api/roles", response_model=m.ProjectConfig)
def get_roles():
    """Every role, by name ({name: its settings}), with what the sandbox declares."""
    return roles.read_roles()


@router.put("/api/roles/{name}", response_model=m.ProjectConfig)
def put_role(name: str, role: Dict[str, Any]):
    """Adds the role, or replaces it."""
    roles.write_role(name, role)
    return roles.read_roles()


@router.delete("/api/roles/{name}", response_model=m.ProjectConfig)
def delete_role(name: str):
    roles.delete_role(name)
    return roles.read_roles()


@router.get("/api/groups", response_model=m.Groups)
def get_groups(c: Conf = Depends(conf)):
    """The project groups, each with its projects."""
    return {"groups": roles.read_groups(projects.projects(c.projects_file))}


@router.post("/api/groups", response_model=m.Groups, status_code=201)
def post_group(req: m.NewGroup, c: Conf = Depends(conf)):
    roles.add_group(req.name)
    return get_groups(c)


@router.delete("/api/groups/{name}", response_model=m.Groups)
def delete_group(name: str, c: Conf = Depends(conf)):
    roles.delete_group(name, projects.projects(c.projects_file))
    return get_groups(c)


@router.get("/api/groups/{name}/models", response_model=m.GroupModels)
def get_group_models(name: str):
    """The models the group's agent's API lists, for a role's model there (asked with the group's
    credential, which never comes here)."""
    return roles.group_models(name)


@router.get("/api/groups/{name}", response_model=m.ProjectConfig)
def get_group(name: str):
    """A project group's own settings: what every project of it shares."""
    return roles.read_group(name)


@router.put("/api/groups/{name}", response_model=m.ProjectConfig)
def put_group(name: str, config: Dict[str, Any]):
    roles.write_group(name, config)
    return roles.read_group(name)


@router.get("/api/settings", response_model=m.ProjectConfig)
def get_settings():
    return roles.read_system()


@router.put("/api/settings", response_model=m.ProjectConfig)
def put_settings(config: Dict[str, Any], c: Conf = Depends(conf)):
    roles.write_system(config, projects.projects(c.projects_file))
    return roles.read_system()
