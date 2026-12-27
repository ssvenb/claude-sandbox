"""What the API's routes share: the server they run in (Conf), their route class, and finding what a
request names (a project, a session)."""
from domain import errors, projects, state
from fastapi import Request
from fastapi.routing import APIRoute


class Conf:
    """What one server is: the names it answers to, whether it is behind the sign-in, where the
    projects' files are, as the page says it, and whether it hands out the pages itself (WEB-343). Several can run in one process."""

    def __init__(self, hosts, subdomains, projects_file, pages=True):
        self.hosts, self.subdomains, self.projects_file, self.pages = hosts, subdomains, projects_file, pages


def conf(request: Request) -> Conf:
    return request.scope["sandbox"]


class Route(APIRoute):
    """A route of ours: it answers with the fields of its shape the server set, never a null for
    one it did not (models.py)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **{**kwargs, "response_model_exclude_unset": True})


def known(name):
    if name not in projects.projects():
        raise errors.NotFound(f"no project {name!r}")
    return name


def session(sid):
    with state.lock:
        s = state.sessions.get(sid)
    if s is None:
        raise errors.NotFound("no such session")
    return s


def tell(sid, command):
    """A command for a chat's bridge, which knows what it means."""
    session(sid).tell(command)
    return {}


def dumps(items):
    return None if items is None else [i.model_dump() for i in items]
