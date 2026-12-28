"""What the polling service's tests share: a job command of their own standing for the driver
interface's (the service knows no plugin), and the world it answers from."""
import json
import os
import queue
import sys
import tempfile
import time
from pathlib import Path

from acceptance.services import StandIn

CHANGES = {"changes": {"args": {"names": {"type": "array", "required": True}}, "stream": True, "tunnel": False, "callers": ["stack-executor"]}}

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
said = world.get(kind, {}).get(key, {"error": "nothing for " + key})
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
print(json.dumps(said))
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
        self.data = {"catalog": {}, "source": {}, "action": {}}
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
        catalog = {"agent": "an-agent", "repo": "https://x/r",
                   "plugins": [{"name": n, "declarations": {}, "filters": [], "notes": [], "actions": ["close"]} for n in names],
                   "sources": [{"plugin": pl, "name": nm, "seconds": sec, "timeout": 2} for pl, nm, sec in sources],
                   "files": {f"project:{name}": self.version(f"project:{name}")}, **more}
        self.data["catalog"][name] = {"ok": catalog}
        for pl, nm, _ in sources:
            self.answer(name, pl, nm, {"lists": [{"title": nm, "items": [{"title": f"{pl}/{nm}", "url": "u"}]}]})
        self.save()
        return catalog

    def version(self, name: str):
        """Of `project:<name>`: another once its file was written again, None without one; of anything else always the same."""
        sort, _, own = name.partition(":")
        try:
            return "as it was" if sort != "project" else (self.projects / f"{own}.json").stat().st_mtime_ns
        except OSError:
            return None

    def kept(self, home):
        """The sandbox service of `home`, stood in for: it keeps the projects' files (USR-04, USR-05), a context (acceptance/services.py's StandIn)."""
        def stream(names):
            told = {n: self.version(n) for n in names}
            yield {"ok": dict(told)}
            while not over.closed:
                time.sleep(0.05)
                for n in names:
                    if (now := self.version(n)) != told[n]:
                        told[n] = now
                        yield {"event": {"changed": n, "version": now}}
        over = StandIn(home, "sandbox", CHANGES, answer=lambda request: stream(request["args"]["names"]) if request["op"] == "changes" else {"ok": None})
        over.closed = False
        return over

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
            m = held.pushes.get(timeout=left)
        except queue.Empty:
            return None
        if m is None:
            held.pushes.put(None)
            return None
        if "view" in m and test(m["view"]):
            return m["view"]
    return None


class Served:
    """A world in `tmp` and a polling service of its own process over it, as its unit starts it, beside it an executor that runs
    its jobs with the world's job command (acceptance/polling.py's Stand) and who keeps its projects (World.kept), in a HOME of the test's own, or `env`'s HOME (a
    driver's, whose views.connect() reaches it, and whose own sandbox service keeps the projects): `client()` a client of it, as a driver's views.connect() is one;
    `stop()` and `start()` it."""

    def __init__(self, tmp, monkeypatch, env=None):
        from acceptance.services import POLL, Daemon, prepare
        self.world = World.made(Path(tmp), monkeypatch)
        self.home = Path(env["HOME"]) if env is not None else Path(tempfile.mkdtemp(prefix="ph-", dir="/tmp"))
        self.env = {**os.environ, "HOME": str(self.home), **(env or {})}
        prepare(self.home, self.env)
        self.daemon, self.stand = Daemon(self.home, self.env, name=POLL[1], folder=POLL[0]), None
        self.kept = None if env is not None else self.world.kept(self.home).__enter__()
        self.start()

    def start(self):
        from acceptance.polling import Stand
        self.daemon.start()
        self.stand = Stand(self.home, self.world.job, {**os.environ, **self.env})

    def stop(self):
        """The service leaves; none answers until start()."""
        if self.stand is not None:
            self.stand.close()
            self.stand = None
        self.daemon.stop()

    @property
    def proc(self):
        return self.daemon.proc

    def client(self):
        from interfaces.driver.host import views
        return views.connect(env=self.env)


def leave(env):
    """What a test did before part 4 to have a polling service a server under test started leave:
    now no client starts one (POLL-01), so there is none of a client's to stop; a test's own
    (Served, acceptance.services' service_daemon) is stopped by the test."""
