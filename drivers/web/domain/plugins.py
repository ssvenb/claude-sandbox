"""What a project's plugins do for the web UI: the items they list, the sessions they start, what
they are told and run, the servers they serve. All of it is the project's view, which the polling
service composes (the driver interface's `views`): this server wants every project of its projects
directory from it and subscribes to each (WEB-232), and runs no source of a plugin itself (WEB-233).
"""
import glob
import json
import os
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from api import models as m
from domain import projects, state
from infra import paths
from interfaces.driver.host import failed_command, get_logger, plugin_data, views
from pydantic import TypeAdapter, ValidationError

log = get_logger("web UI server")


OFFERS = ("model", "effort", "commands")  # what an agent offers on `ready`; see agent_offers()
NOT_DESCRIBED = "Not described yet: the polling service has not told this server its view."
WATCH_EVERY = 2  # seconds between looks at the projects directory, and between tries to reach the service

_client, _client_lock = None, threading.Lock()


def client():
    """The polling service of this user, as the driver interface reaches it (started when none
    answers), greeted with this server's projects directory and authentications file."""
    global _client
    with _client_lock:
        if _client is None:
            _client = views.connect()
        return _client


def viewed(project, view):
    """What the polling service said of a project: kept, its items fit for the page (None: its file is gone)."""
    with state.lock:
        if view is None:
            state.described.pop(project, None)
        else:
            state.described[project] = drawable(view)


def watch(projects_file, stop=None):
    """While the server runs: every project of its projects directory wanted from the polling
    service, naming no interval, and subscribed to (WEB-232), its views kept as they are pushed.
    A project added is wanted within WATCH_EVERY seconds; a service lost is reached again, every
    project wanted anew, its views as they last came meanwhile."""
    stop = stop or threading.Event()
    w = state.watch = views.Watch(client(), viewed)
    try:
        while True:
            try:
                w.want(projects.projects(projects_file))
            except Exception as e:  # noqa: BLE001 - whatever it was, it is tried again
                w.error = str(e) or type(e).__name__
            if stop.wait(WATCH_EVERY):
                return
    finally:
        w.close()


def view(project):
    """The project's view as the polling service last pushed it (WEB-233): nothing is run for it.
    Until one came, it says it is not described yet, and why where the service cannot be reached."""
    with state.lock:
        found = state.described.get(project)
    if found is not None:
        return found
    error = getattr(state.watch, "error", None)
    return {"lists": [], "notes": [f"{NOT_DESCRIBED} (the polling service: {error})" if error else NOT_DESCRIBED]}


def refresh(project):
    """The project's view once its sources were called again (POLL-17), fit for the page: the
    refresh's own answer, which a push composed before it cannot hide (the watch's pushes bring it to
    state.described); the last view where the polling service could not be asked."""
    try:
        return drawable(client().refresh(project))
    except (views.Failed, views.Refused, ValueError) as e:
        log.warning(f"project {project}: the polling service could not refresh its view: {e}; the last view is shown")
    return view(project)


ITEM = TypeAdapter(m.Item)
BRANCH = TypeAdapter(m.Branch)


def fits(item, shape=ITEM):
    """Whether the page can draw an item (models.Item, or another shape): plugins make theirs in shell, with jq."""
    try:
        shape.validate_python(item)
        return True
    except ValidationError:
        return False


def drawable(found):
    """A project's view, its items fit for the page: one it could not draw (no url, say) is
    left out with a note, rather than failing every answer it would be part of."""
    notes = [n for n in found.get("notes") or [] if isinstance(n, str)] if isinstance(found.get("notes"), list) else []

    def keep(items, where):
        kept = [i for i in items if fits(i)] if isinstance(items, list) else []
        if left := (len(items) if isinstance(items, list) else 1 if items else 0) - len(kept):
            notes.append(f"{left} item{'s' * (left > 1)} of {where} left out: not an item the page can draw (a url and a title)")
        return kept
    lists = [{**it, "items": keep(it.get("items"), repr(it["title"]))} for it in found.get("lists") or []
             if isinstance(it, dict) and isinstance(it.get("title"), str)]
    if isinstance(found.get("lists"), list) and (left := len(found["lists"]) - len(lists)):
        notes.append(f"{left} list{'s' * (left > 1)} of the project left out: not a list the page can draw (a title and items)")
    branches = found.get("branches")
    if isinstance(branches, list):  # listed: newest commit first, those the page cannot draw left out
        branches = sorted((b for b in branches if fits(b, BRANCH)), key=lambda b: b.get("date") or "", reverse=True)
    found = {k: v for k, v in found.items() if k not in ("branches", "branches_error")} | (
        {"branches": branches} if isinstance(branches, list) else {}) | (
        {"branches_error": found["branches_error"]} if isinstance(found.get("branches_error"), str) else {})
    return {**found, "lists": lists, "run_items": keep(found.get("run_items"), "the run items"),
            "session_items": keep(found.get("session_items"), "the session items"), "notes": notes}


def status_commands(project):
    """The status commands (api.on_status) for a session of `project`: its view's. A role assigns
    only authentication methods, so every role's are the project's."""
    commands = state.described.get(project, {}).get("on_status")
    return commands if isinstance(commands, dict) else {}


def on_status(last):
    """Runs the status commands of each session's plugins, as its project has them, for every session whose status, as the page shows it, changed since `last` (id → status,
    updated here); not for one first seen."""
    changes = []
    with state.lock:
        for s in state.sessions.values():
            status, before = s.shown(), last.get(s.id, "unseen")
            last[s.id] = status
            if before in ("unseen", status):
                continue
            page = f"{state.page_origin}/chat#{s.id}" if state.page_origin else ""
            changes.append((s.project, json.dumps({"project": s.project, "run_id": s.run_id, "session": s.id,
                                                           "url": page, "status": status, "before": before})))
        for gone in last.keys() - state.sessions.keys():
            del last[gone]
    runs = []
    for project, event in changes:
        commands = status_commands(project)
        runs += [(plugin, command, event) for plugin, command in commands.items() if isinstance(command, list)]
    for run in runs:
        threading.Thread(target=run_on_status, args=run, daemon=True).start()


def run_on_status(plugin, command, event):
    try:
        done = subprocess.run(command, input=event, capture_output=True, text=True, timeout=60, cwd=Path.home())
        if done.returncode:
            log.warning(f"plugin {plugin}: its status command {failed_command(command, done.returncode, done.stderr)}")
    except (OSError, subprocess.TimeoutExpired) as e:
        log.warning(f"plugin {plugin}: its status command failed: {e}")


def status_watcher():
    last = {}
    while True:
        on_status(last)
        time.sleep(1)


def agent_offers(offer=None, project=None):
    """What each project's agent last offered on `ready` (its model, effort, commands), kept in a file
    so a new chat shows it while its sandbox still starts, after a restart too. With `offer`, this
    is now the project's. shortcut: per project, so a run whose settings pick another agent shows
    the project's usual agent's offer until its own `ready`."""
    file = paths.STATE.parent / "offers.json"
    try:
        known = json.loads(file.read_text())
        known = known if isinstance(known, dict) else {}
    except (OSError, ValueError):
        known = {}
    if offer is not None and known.get(project) != offer:
        known[project] = offer
        try:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(known))
        except OSError:
            pass  # not kept: the next chat waits for its agent's `ready`
    return known


def run_items(said, run_id, branch):
    """What the project's plugins list of a run: the run items and section items on `branch`, the
    branch the run works on as its record keeps it (GH-16, SET-82), and the session items they name
    the run in. No plugin ties an item to a run (PLG-67). Each once."""
    own = [i for i in said.get("session_items", []) if isinstance(i, dict) and run_id and i.get("run_id") == run_id]
    on = [i for i in [*said.get("run_items", []), *(i for lst in said.get("lists", []) for i in lst.get("items", []))]
          if isinstance(i, dict) and branch and i.get("branch") == branch]
    found = []
    for i in on + own:
        if not any(i is o or (i.get("url") and i.get("url") == o.get("url")) for o in found):
            found.append(i)
    return found


def offers(s, said=None):
    """What deleting session s offers to tidy up: the items of its run carrying an `on_delete`
    (its open pull request), as the project's view `said` has them (else as it was last kept).
    Nothing while another session of the run is listed: the run is not over. Caller holds `lock`."""
    if any(o is not s and (o.project, o.run_id) == (s.project, s.run_id) for o in state.sessions.values()):
        return []
    said = state.described.get(s.project, {}) if said is None else said
    return [i for i in run_items(said, s.run_id, s.worked_on()) if isinstance(i.get("on_delete"), dict)]


def tidy(s, urls, offered):
    """For a deleted session: the `on_delete` of each item of its run whose url the page names
    (its user said yes to each), as the polling service's action. Only what a plugin offered for
    this very run, never what the request spells out. Returns what failed, one line each."""
    failed = []
    for item in offered:
        act = item["on_delete"]
        if item.get("url") not in urls:
            continue
        what = item.get("ref") or item.get("title")
        try:
            said = client().action(s.project, str(act["plugin"]), str(act["action"]), str(act.get("arg", "")))
            if not said.get("done"):
                failed.append(f"{what}: {said.get('message') or 'its action failed'}")
        except (views.Failed, views.Refused, ValueError, KeyError) as e:
            failed.append(f"{what}: {e}")
    return failed


def live_items(project, run_id):
    """What the project's plugins publish for a run while it runs (its demo server): their sources'
    `live` items as the view last had them."""
    return [i for i in state.described.get(project, {}).get("live", []) if run_id
            and isinstance(i, dict) and i.get("run_id") == run_id]


UP_EVERY = 3  # seconds a server's answer (or its silence) is taken for: the page asks as often
_up, _up_lock = {}, threading.Lock()  # (host, port) → (when it was asked, it answered), and asked now


def _ask(where):
    """Whether a server answers HTTP at all, its status whatever: Docker publishes the port (and
    takes the connection) before the demo in the container listens, which then closes it unanswered."""
    try:
        with socket.create_connection(where, timeout=1) as c:
            c.settimeout(2)
            c.sendall(b"HEAD / HTTP/1.0\r\nHost: localhost\r\n\r\n")
            up = c.recv(5) == b"HTTP/"
    except OSError:
        up = False
    with _up_lock:
        _up[where] = (time.monotonic(), up)


def answering(item):
    """A live item with the upstream it is relayed to (dev-server's demo), told whether that answers
    yet (`up`): as last asked, and asked again in the background once that is old."""
    if not isinstance(item.get("upstream"), list) or len(item["upstream"]) != 2:
        return item
    where = tuple(item["upstream"])
    with _up_lock:
        when, up = _up.get(where, (None, False))
        if when is None or (when != -1 and time.monotonic() - when > UP_EVERY):
            _up[where] = (-1, up)  # being asked: one question at a time
            threading.Thread(target=_ask, args=(where,), daemon=True).start()
    return {**item, "up": up}


def published(run_id, port):
    """Where a run's port is published on this machine (a live item's `upstream`: dev-server's demo)."""
    for project in list(state.described):
        for item in live_items(project, run_id):
            if item.get("port") == port and isinstance(item.get("upstream"), list):
                host, host_port = item["upstream"]
                return host, host_port
    raise ValueError(f"port {port} of {run_id} is not published")


def checkout(project, run_id):
    """A run's /workspace on this machine, where a plugin of the project says it keeps one."""
    pattern = state.described.get(project, {}).get("checkout")
    if not pattern or not run_id:
        return None
    return next(iter(sorted(glob.glob(pattern.replace("{run_id}", run_id)))), None)


def plugin_command(project, run_id, plugin, name, arg=None):
    """What a plugin's page code asks of a run (api.command): the plugin's command run in the run's
    checkout, the run named in WEB_RUN_ID, the page's `arg` in place of its last argument where that
    is `{arg}`, and the JSON it prints. None when the project's plugin has no such command, the run
    has no checkout here, the command failed, or it takes an arg it was not given or was given one
    it does not take. The checkout is the agent's:
    a command must not run git (or anything that reads its files as config) in it on this machine."""
    command = state.described.get(project, {}).get("commands", {}).get(plugin, {}).get(name)
    root = checkout(project, run_id)
    takes = command[-1:] == ["{arg}"] if command else False
    if not command or not root or takes != (arg is not None):
        return None
    try:
        return json.loads(subprocess.run(command[:-1] + [arg] if takes else command, cwd=root,
                                         env=run_env(plugin, run_id),
                                         capture_output=True, text=True, timeout=20).stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def run_env(plugin, run_id):
    """The environment of a plugin's page command or server for a run: this server's, the run named, and the
    token it reaches the services with as that plugin of that run (SVC-67)."""
    return {**os.environ, "WEB_RUN_ID": run_id, **plugin_data.handed(os.environ, plugin, run_id)}


servers_lock = threading.Lock()
servers = {}  # (plugin, run_id) → (process, path of the unix socket it listens on): its server (api.server), running


def server_command(project, plugin):
    """How the project's plugin says to start its server (api.server), or None."""
    said = state.described.get(project, {}).get("servers")
    return said.get(plugin) if isinstance(said, dict) else None


SERVER_WAIT = 20  # seconds a request waits for a plugin's server to be declared in its project's view


class NotReady(Exception):
    """A plugin's server is not declared yet: its part of the project's view has not come (try again)."""


def declared_server(project, plugin, wait=None):
    """How the project's plugin says to start its server (api.server). While the plugin is one of
    the project's but its part of the view has not come yet (its source has not answered since the
    server or the polling service started), waited for, `wait` seconds at most (SERVER_WAIT), then
    NotReady; ValueError for a plugin of the project with no server, or not of it."""
    end = None
    while True:
        command = server_command(project, plugin)
        if command:
            return command
        end = end or time.monotonic() + (SERVER_WAIT if wait is None else wait)
        with state.lock:
            said = state.described.get(project)
        known = isinstance(said, dict) and said.get("described") is not False and isinstance(said.get("plugins"), list)
        if known and plugin not in said["plugins"]:
            raise ValueError(f"the plugin {plugin} is not enabled for project {project}")
        if time.monotonic() >= end:
            raise NotReady(f"{plugin}'s part of project {project}'s view has not come yet: try again in a moment")
        time.sleep(0.2)


def plugin_server(plugin, run_id):
    """The socket of a plugin's own HTTP server for a run (api.server), started on first use: one
    for each run, as the project of the run's session says to start it, with the run in WEB_RUN_ID
    and its paths under /plugins/<plugin>/<run_id>. One running is the run's, whatever the view
    says meanwhile; one to start waits for the view to declare it (declared_server). ValueError for a
    run none of whose sessions runs (WEB-252): what a server starts goes with the session (SBX-14)."""
    with state.lock:
        of_run = [s for s in state.sessions.values() if s.run_id == run_id]
        project = next((s.project for s in of_run if s.exit is None), None)
    if not project:
        raise ValueError(f"the session of run {run_id} has ended" if of_run
                         else f"no session of run {run_id} here has a server of the plugin {plugin}")
    with servers_lock:
        proc, _ = servers.get((plugin, run_id), (None, None))
        running = proc is not None and proc.poll() is None
    command = None if running else declared_server(project, plugin)
    with servers_lock:
        proc, path = servers.get((plugin, run_id), (None, None))
        if proc is None or proc.poll() is not None:
            if proc:  # it died: its socket and log go with it
                shutil.rmtree(os.path.dirname(os.path.dirname(path)), ignore_errors=True)
            command = command or server_command(project, plugin)  # (it died since it was looked at)
            if not command:
                raise NotReady(f"{plugin}'s part of project {project}'s view has not come yet: try again in a moment")
            # What a plugin serves may be a shell on your account (VS Code is). A socket in a 0700
            # directory keeps other local users out, and the only way in for a browser is
            # front.py's relay, behind the same guard as the chats: it needs no login of its own.
            run_dir = tempfile.mkdtemp(prefix=f"sandbox-{plugin}-{run_id}-")
            # The socket in a directory of its own, which the server may hand a container (VS Code's
            # is one): what it plants there must not reach the log, nor be followed (connect()).
            os.mkdir(run_dir + "/socket")
            path = run_dir + "/socket/socket"
            with open(run_dir + "/log", "wb") as log:
                proc = subprocess.Popen(
                    command, env={**run_env(plugin, run_id), "WEB_SOCKET": path, "WEB_BASE": f"/plugins/{plugin}/{run_id}"},
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                    start_new_session=True)  # a group of its own, to stop its children with it
            servers[(plugin, run_id)] = (proc, path)
        for _ in range(1800):  # the first request would otherwise come before it listens; a first
            # start may build an image first (VS Code's), hence the minutes
            if proc.poll() is not None:
                said = Path(os.path.dirname(os.path.dirname(path)), "log").read_text(errors="replace").strip()
                raise ValueError(f"{plugin}'s server exited with {proc.returncode}"
                                 + (f": {said.splitlines()[-1]}" if said else ""))
            if os.path.exists(path):
                return path
            time.sleep(0.1)
        raise ValueError(f"{plugin}'s server did not start listening")


def end_servers(project, run_id):
    """A run whose last session was deleted: its plugins' servers stopped (their process groups),
    and each server's command run once more with WEB_DELETE=1, to remove what it kept for the run
    (VS Code's data directory), started this time or not. Returns what failed."""
    with servers_lock:
        running = [(key, servers.pop(key)) for key in [k for k in servers if k[1] == run_id]]
    for (plugin, _), (proc, path) in running:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        except ProcessLookupError:
            pass
        shutil.rmtree(os.path.dirname(os.path.dirname(path)), ignore_errors=True)
    failed = []
    said = state.described.get(project, {}).get("servers")
    for plugin, command in (said.items() if isinstance(said, dict) else ()):
        try:
            done = subprocess.run(command, env={**os.environ, "WEB_RUN_ID": run_id, "WEB_DELETE": "1"},
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
            if done.returncode:
                failed.append(f"{plugin}: " + (done.stderr.strip().splitlines() or ["could not remove its server"])[-1])
        except (OSError, subprocess.TimeoutExpired) as e:
            failed.append(f"{plugin}: {e}")
    return failed
