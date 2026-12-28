"""The worker `watch` (USR-04, USR-05, USR-09; jobs.py; ARCHITECTURE.md, The worker watch): what one service has to know of what the others keep. Core code: it loads
no plugin's or agent's. It lives as long as its service, and asks the others as the stack's executor. A name is `system`, `roles`, `group:<name>`, `project:<name>`
(the sandbox service's), `auth:<entry>` (the credentials service's) or `login:<agent>` (the agent service's). Each line either way is one JSON object:

    {"ready": true}                          first
    {"watch": [name, …], "seen"?: {name: version}, "as"?: {name: token}}
                                             these too, on top of those that are watched already: {"changed": name, "version": version} each time one is another; with `seen` also at
                                             once for each whose version is not the one given, or that `seen` lacks. `as`: the token by which a name's service is asked, an agent's own
                                             for its login (AGS-08)
    {"look": name}                           {"look": name, "version": version} as it is now
    {"get": entry, "token"?: true}           {"get": entry, "entry", "files": {field without File: base64}, "google"?: {provider, token}}: the authentication as it is now, to mint with;
                                             with `token` {"get": entry, "token": base64, "version"}, the token signed for it alone (USR-13). Else {"get": entry, "error": why}

A version is the service's own that keeps it, and null where there is none."""
from __future__ import annotations

import base64
import functools
import json
import os
import sys
import threading

from common.host import Die
from interfaces.service.host.agent import AgentService
from interfaces.service.host.client import Error
from interfaces.service.host.credentials import Credentials
from interfaces.service.host.sandbox import Entering

from . import auth, entered

AGAIN = 0.5  # seconds until a service that does not answer is tried again (USR-05: a change is told within 2 s)
KEEPS = {"auth": Credentials, "login": AgentService}  # by the sort of a name; the sandbox service any other
_printing = threading.Lock()


def print_line(value) -> None:
    data = json.dumps(value).encode() + b"\n"
    with _printing:
        while data:
            data = data[os.write(1, data):]


def changes(env: dict, sort: str, token: str, names: list, wait: float | None = None):
    """The stream of changes of these names, all of one sort."""
    service = KEEPS.get(sort, Entering)(token, env, wait)
    return (service.login_changes if sort == "login" else service.changes)(names)


class Following:
    """The names of one service that one caller watches there: its stream of changes, opened again where it goes or with a name more; a difference is told by what the
    stream begins with, so none between two of them goes untold."""

    def __init__(self, env: dict, sort: str, token: str):
        self.changes = functools.partial(changes, env, sort, token, wait=0)
        self.lock, self.more = threading.Lock(), threading.Event()
        self.known: dict = {}  # each name: its version as it was told last
        self.stream = None
        threading.Thread(target=self._follow, daemon=True).start()

    def watch(self, names: dict) -> None:
        """`names`: {name: the version its service has seen}, NOW for one of which it says nothing."""
        with self.lock:
            self.known.update(names)
            self.more.set()
            if self.stream is not None:
                self.stream.close()

    def _told(self, name: str, version) -> None:
        with self.lock:
            before = self.known.get(name, NOW)
            self.known[name] = version
        if before is not NOW and before != version:
            print_line({"changed": name, "version": version})

    def _follow(self) -> None:
        self.more.wait()
        while True:
            self.more.clear()
            try:
                stream = self.changes(list(self.known))
                with self.lock:
                    self.stream = stream
                for name, version in stream.first.items():
                    self._told(name, version)
                for said in stream if not self.more.is_set() else ():
                    if "event" in said:
                        self._told(said["event"]["changed"], said["event"]["version"])
            except (Error, OSError, ValueError):  # it is away: what changes meanwhile the next stream begins with
                pass
            self.more.wait(AGAIN)


NOW = object()


def got(env: dict, asked: dict) -> dict:
    name = asked["get"]
    found = entered.asked(entered.credentials(env).authentication, name, True)
    if asked.get("token"):
        if auth.CREDENTIAL in found["files"]:
            raise Die(f"the authentication '{name}' has a credential file of its own by now")
        return {"token": base64.b64encode(auth.on_the_sandboxs(name, found)["token"].encode()).decode(), "version": found["version"]}
    if found["entry"].get("type") == auth.GOOGLE and auth.CREDENTIAL not in found["files"]:
        auth.on_the_sandboxs(name, found)
    return found


def looked(env: dict, name: str):
    with changes(env, name.partition(":")[0], entered.executors(env), [name]) as stream:
        return stream.first[name]


def worker() -> int:
    env, following = dict(os.environ), {}
    print_line({"ready": True})
    for line in sys.stdin.buffer:
        asked = json.loads(line)
        if "watch" in asked:
            seen, tokens = asked.get("seen"), asked.get("as") or {}
            for name in asked["watch"]:
                sort = name.partition(":")[0]
                sort = sort if sort in KEEPS else ""
                token = tokens.get(name) or entered.executors(env)
                if (sort, token) not in following:
                    following[sort, token] = Following(env, sort, token)
                following[sort, token].watch({name: NOW if seen is None else seen.get(name, UNSEEN)})
        else:
            try:
                print_line({"look": asked["look"], "version": looked(env, asked["look"])} if "look" in asked else {"get": asked["get"], **got(env, asked)})
            except (Die, Error) as e:
                if "get" in asked:
                    print_line({"get": asked["get"], "error": e.message if isinstance(e, Error) else str(e)})
                else:
                    print_line({"look": asked["look"], "error": e.message})
    return 0


UNSEEN = object()  # of a name that `seen` lacks: told of whatever it is
