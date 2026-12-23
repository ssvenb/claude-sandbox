"""What the polling service's tests share: a job command of their own standing for the driver
interface's (the service knows no plugin), and the world it answers from."""
import json
import os
import queue
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from interfaces.service.host import poll as poll_client
from services.poll.host import daemon

# The job command: what it answers is the world file's, each call logged as "kind args… start|end".
FAKE_JOB = r'''
import json, os, sys, time
kind, args = sys.argv[1], sys.argv[2:]
log = open(os.environ["FAKE_LOG"], "a")
if kind == "worker":  # a source's job worker (POLL-10): ready, then a call a line, each as a source job answers it
    log.write(" ".join(["worker", *args[:3], os.environ.get("SANDBOX_SERVICE_TOKEN", "").split(".")[0], str(os.getpid())]) + "\n"); log.flush()
    out = os.fdopen(os.dup(1), "w")
    os.dup2(2, 1)
    out.write(json.dumps({"ready": True}) + "\n"); out.flush()
    for line in sys.stdin:
        import subprocess
        world = json.load(open(os.environ["FAKE_WORLD"]))
        request = json.loads(line)
        if "events" in request:  # its source's events function (POLL-40): world's "events" answer, its sleep first
            log.write(" ".join(["events", *args[:3], str(os.getpid()), json.dumps(request["events"], sort_keys=True)]) + "\n"); log.flush()
            said = dict(world.get("events", {}).get("/".join(args[:3]), {"ok": []}))
            time.sleep(said.pop("sleep", 0))
            out.write(json.dumps(said) + "\n"); out.flush()
            continue
        log.write(" ".join(["source", *args[:3], "start"]) + "\n"); log.flush()
        said = world.get("source", {}).get("/".join(args[:3]), {"error": "nothing for " + "/".join(args[:3])})
        if "escape" in said:
            open(said.pop("escape"), "w").write(str(subprocess.Popen(["sleep", "60"], start_new_session=True).pid))
        if "raw" in said:
            out.write("x" * said["raw"]); out.flush(); time.sleep(30)
        time.sleep(said.pop("sleep", 0))
        if "crash" in said:  # the worker ends on its own, failing, saying why on its stderr
            sys.stderr.write(said["crash"] + "\n"); sys.stderr.flush(); sys.exit(4)
        if said.pop("vary", False):
            said["ok"] = {**said["ok"], "notes": [str(time.time())]}
        log.write(" ".join(["source", *args[:3], "end"]) + "\n"); log.flush()
        if request.get("raw") and "ok" in said:  # what it returned, too: as its part, here
            said = {"ok": {"part": said["ok"], "raw": said["ok"] or {}}}
        out.write(json.dumps(said) + "\n"); out.flush()
    sys.exit(0)
world = json.load(open(os.environ["FAKE_WORLD"]))
log.write(" ".join([kind, *args[:3], "start"]) + "\n"); log.flush()
key = "/".join(args[:3]) if kind in ("source", "action") else (args[0] if args else "")
said = world.get(kind, {}) if kind == "paths" else world.get(kind, {}).get(key, {"error": "nothing for " + key})
if isinstance(said, dict) and "escape" in said:  # leaves a process of a session of its own behind
    import subprocess
    open(said.pop("escape"), "w").write(str(subprocess.Popen(["sleep", "60"], start_new_session=True).pid))
if isinstance(said, dict) and "raw" in said:  # an answer without end
    sys.stdout.write("x" * said["raw"]); sys.stdout.flush(); time.sleep(30)
time.sleep(said.pop("sleep", 0) if isinstance(said, dict) else 0)
if isinstance(said, dict) and said.pop("vary", False):  # an answer of its own each time
    said["ok"] = {**said["ok"], "notes": [str(time.time())]}
if kind == "action" and "ok" in said:
    log.write(f"arg {args[3]}\n")
log.write(" ".join([kind, *args[:3], "end"]) + "\n"); log.flush()
print(json.dumps(said if kind != "paths" else {"ok": said}))
'''


def write_whole(path, text):
    """`text` into the file `path` in one step: written beside it, then put in its place. A job that
    reads it meanwhile (as the polling service runs one whenever it polls) reads it as it was or
    as it is, never part of it."""
    path = Path(path)
    new = path.with_name(f".{path.name}.new")
    try:
        new.write_text(text)
        new.replace(path)
    except BaseException:  # the file as it was, and nothing of the attempt beside it
        new.unlink(missing_ok=True)
        raise


class World:
    """What the fake job answers, and what it was asked."""

    def __init__(self, tmp):
        self.tmp = tmp
        self.file, self.log = tmp / "world.json", tmp / "calls.log"
        self.projects = tmp / "projects"
        self.projects.mkdir()
        self.keep_files = False  # a project's file a driver's test wrote is left as it is
        self.data = {"paths": {"projects_dir": str(self.projects), "settings_dir": str(tmp / "settings")},
                     "catalog": {}, "source": {}, "action": {}}
        self.save()

    @classmethod
    def made(cls, tmp, monkeypatch):
        """A world in `tmp`, its job command `.job` (FAKE_WORLD, FAKE_LOG set for it)."""
        w = cls(tmp)
        job = tmp / "job.py"
        job.write_text(FAKE_JOB)
        monkeypatch.setenv("FAKE_WORLD", str(w.file))
        monkeypatch.setenv("FAKE_LOG", str(w.log))
        w.job = [sys.executable, str(job)]
        return w

    def save(self):
        write_whole(self.file, json.dumps(self.data))

    def project(self, name="p", sources=(("lister", "pulls", 3600),), plugins=None, **more):
        """Project `name`: its file, a catalog with `sources` ((plugin, name, seconds), each answering
        a list item), the plugins listed in `plugins` (default: those of the sources)."""
        if not (self.keep_files and (self.projects / f"{name}.json").exists()):
            (self.projects / f"{name}.json").write_text("{}")  # (rewritten: a change to it, POLL-05)
        names = plugins or list(dict.fromkeys(s[0] for s in sources))
        catalog = {"agent": "claude", "repo": "https://x/r", "checkout": "/m/*-{run_id}",
                   "plugins": [{"name": n, "declarations": {}, "filters": [], "notes": [], "actions": ["close"]} for n in names],
                   "sources": [{"plugin": pl, "name": nm, "seconds": sec, "timeout": 2} for pl, nm, sec in sources],
                   "files": {str(self.projects / f"{name}.json"): daemon.signature(str(self.projects / f"{name}.json"))}, **more}
        self.data["catalog"][name] = {"ok": catalog}
        for pl, nm, _ in sources:
            self.answer(name, pl, nm, {"lists": [{"title": nm, "items": [{"title": f"{pl}/{nm}", "url": "u"}]}]})
        self.save()
        return catalog

    def answer(self, project, plugin, source, part=None, error=None, sleep=0):
        said = {"ok": part} if error is None else {"error": error}
        self.data["source"][f"{project}/{plugin}/{source}"] = {**said, "sleep": sleep}
        self.save()

    def emits(self, project, plugin, source, events=None, error=None, sleep=0, declared=None):
        """The source's events function: its catalog entry given the event names `declared` (those of
        `events` where not given), and each call of it answering `events`, or failing with `error`."""
        names = declared if declared is not None else sorted({e["name"] for e in events or [] if isinstance(e, dict)})
        for s in self.data["catalog"][project]["ok"]["sources"]:
            if (s["plugin"], s["name"]) == (plugin, source):
                s["events"] = names
        said = {"ok": events if events is not None else []} if error is None else {"error": error}
        self.data.setdefault("events", {})[f"{project}/{plugin}/{source}"] = {**said, "sleep": sleep}
        self.save()

    def events_calls(self, project="p", plugin="lister", source="pulls"):
        """Each call of the events function so far: [previous, current]."""
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [json.loads(line.split(" ", 5)[5]) for line in lines if line.startswith(f"events {project} {plugin} {source} ")]

    def calls(self, kind="source", what="start"):
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [line for line in lines if line.startswith(kind + " ") and line.endswith(" " + what)]


def until(check, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if (value := check()):
            return value
        time.sleep(0.05)
    raise AssertionError("never came to be")


def jq_of(pid: int) -> list[int]:
    """The jq processes process `pid` runs (the composers' filters)."""
    found = []
    for st in Path("/proc").glob("[0-9]*/stat"):
        try:
            head, rest = st.read_text().rsplit(")", 1)
        except (OSError, ValueError):
            continue
        fields = rest.split()
        if head.endswith("(jq") and fields[1] == str(pid) and fields[0] != "Z":
            found.append(int(st.parent.name))
    return found


def endless(world, project="p"):
    """Project `project`: plugin a's source, then plugin b's map filter, which never ends."""
    catalog = world.project(project, sources=(("a", "s", 3600),), plugins=["a", "b"])
    catalog["plugins"][1]["filters"] = [["map", "until(false; .)"]]
    world.data["catalog"][project] = {"ok": catalog}
    world.save()
    return catalog


def pushed(held, test, within=5.0):
    """The first view pushed on `held` (a client's held connection) that `test` holds for, within
    `within` seconds; None where none was (never blocking longer)."""
    end = time.monotonic() + within
    while (left := end - time.monotonic()) > 0:
        try:
            line = held.pushes.get(timeout=left)
        except queue.Empty:
            return None
        if line is None:
            held.pushes.put(None)
            return None
        m = json.loads(line)
        if "view" in m and test(m["view"]):
            return m["view"]
    return None


class Daemon:
    """HOME `home`'s polling service as its systemd user unit starts it (src/services/poll/service.json's
    command, POLL-01), with `env` over this process's environment, its environment file and service
    key written as install.sh writes them; its job command `job` (a test's stand-in), else the driver
    interface's of the checkout `root`. `.start()` and `.stop()` (SIGTERM, as systemd stops it)."""

    def __init__(self, home, env: dict | None = None, job: list | None = None, root: Path | None = None):
        from support.harness import REPO
        self.home, self.job, self.root = Path(home), list(job or []), Path(root or REPO)
        self.env = {**os.environ, **(env or {}), "HOME": str(home)}
        self.folder = daemon.state_dir(self.env)
        self.proc = None
        fd, log = tempfile.mkstemp(prefix="poll-", suffix=".log")
        os.close(fd)
        self.log = Path(log)

    def start(self) -> "Daemon":
        from acceptance.services import prepare
        prepare(self.home, self.env)
        with open(self.log, "w") as out:
            from interfaces.driver.host import installer
            # As its unit runs it (SVC-03): its command and the driver interface's job command, which the
            # installer gives it (service.json's `jobs`); a test's stand-in job command in its place.
            command = ([str(self.root / "src/services/poll/host/daemon.py"), *self.job] if self.job
                       else installer.unit_command(self.root, "poll"))
            self.proc = subprocess.Popen([sys.executable, *command],
                                         env=self.env, cwd="/", stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                                         start_new_session=True)
        c = poll_client.Client(self.folder)
        c.wait = 20
        try:
            c.call("ping")
        except (poll_client.Failed, poll_client.Refused, ValueError) as e:
            self.stop()
            raise AssertionError(f"the polling service did not start: {e}\n{self.log.read_text(errors='replace')}") from None
        return self

    def stop(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGTERM)
                self.proc.wait(15)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait(10)
        self.proc = None


class Served:
    """A world in `tmp` and a polling service of its own process over it (Daemon: as its unit starts
    it, with the world's job), in a HOME of the test's own, or `env`'s HOME (a driver's, whose
    views.connect() reaches it): `client()` a client of it, as a driver's views.connect() is one;
    `stop()` and `start()` it."""

    def __init__(self, tmp, monkeypatch, folder=None, env=None):
        from interfaces.driver.host import views
        self.world = World.made(tmp, monkeypatch)
        if env is not None:
            from interfaces.driver.host import config as host_config
            self.world.projects, self.world.keep_files = host_config.projects_dir(env), True
            self.world.data["paths"] = views.identity(env)
            self.world.save()
        home = Path(env["HOME"]) if env is not None else Path(tempfile.mkdtemp(prefix="ph-", dir=tmp))
        self.daemon = Daemon(home, {k: v for k, v in (env or {}).items() if k != "PATH"}, job=self.world.job)
        self.folder = self.daemon.folder
        self.clients = []
        self.start()

    def start(self):
        self.daemon.start()

    def client(self):
        c = poll_client.Client(self.folder, hello=self.world.data["paths"])
        self.clients.append(c)
        return c

    def stop(self):
        """The service leaves (as one stopped, or killed, would); none answers until start()."""
        self.daemon.stop()


def leave(env):
    """What a test did before part 4 to have a polling service a server under test started leave:
    now no client starts one (POLL-01), so there is none of a client's to stop; a test's own
    (Daemon, Served, acceptance.services' service_daemon) is stopped by the test."""
