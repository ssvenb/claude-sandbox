"""The projects: their files, their views (what their plugins show), their settings."""
from typing import Any, Dict

from domain import plugins, projects
from fastapi import APIRouter

from api import models as m
from api.common import Route, known

router = APIRouter(route_class=Route)


@router.get("/api/projects", response_model=m.Projects)
def list_projects():
    return {"projects": projects.projects()}


@router.post("/api/projects", response_model=m.Created, status_code=201)
def create_project(req: m.NewProject):
    projects.add_project(req.name, req.repo, req.group)
    return {"name": req.name}


@router.get("/api/projects/{name}", response_model=m.ProjectInfo)
def get_project(name: str):
    """Its view, as the polling service last composed it: lists, items, its agent (WEB-233)."""
    return plugins.view(known(name))


@router.delete("/api/projects/{name}", response_model=m.Ok)
def remove_project(name: str):
    projects.delete_project(known(name))
    return {}


@router.get("/api/projects/{name}/config", response_model=m.ProjectConfig)
def get_config(name: str):
    return projects.read_config(known(name))


@router.put("/api/projects/{name}/config", response_model=m.ProjectConfig)
def put_config(name: str, config: Dict[str, Any]):
    projects.write_config(known(name), config)
    return projects.read_config(name)


@router.post("/api/plugins/{plugin}/suggestions", response_model=m.PluginSuggestions)
def plugin_suggestions(plugin: str, req: m.SuggestionsAsked):
    """What a plugin's `suggest` offers its control, for settings made for a project group. A POST:
    the value asked about goes along, and the plugin may ask a service on your behalf."""
    return projects.plugin_suggestions(plugin, req.group, req.value)
