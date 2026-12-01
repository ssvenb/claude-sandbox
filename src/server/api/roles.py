"""The roles, which a project names and a session runs as, and this machine's own settings."""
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
def delete_role(name: str, c: Conf = Depends(conf)):
    roles.delete_role(name, projects.projects(c.projects_file))
    return roles.read_roles()


@router.get("/api/settings", response_model=m.ProjectConfig)
def get_settings():
    return roles.read_system()


@router.put("/api/settings", response_model=m.ProjectConfig)
def put_settings(config: Dict[str, Any]):
    roles.write_system(config)
    return roles.read_system()
