"""What the polling service's tests share: a job command of their own standing for the driver
interface's (the service knows no plugin), and the world it answers from."""
import json
import queue
import sys
import time
from pathlib import Path

from services.poll.host import daemon

# The job command: what it answers is the world file's, each call logged as "kind args… start|end".
FAKE_JOB = r'''
import json, os, sys, time
world = json.load(open(os.environ["FAKE_WORLD"]))
kind, args = sys.argv[1], sys.argv[2:]
log = open(os.environ["FAKE_LOG"], "a")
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


class Served:
    """A world in `tmp` and a polling service of its own process over it, in `folder` (started by
    the first client's first ask): `client()` a client of it, as a driver's views.connect() is one."""

    def __init__(self, tmp, monkeypatch, folder=None, env=None):
        """With `env`, a service of that environment's projects directory and authentications file
        (a driver's), in its HOME's polling service folder: the one a driver under test reaches."""
        from interfaces.driver.host import views
        from services.poll.host import client as poll_client
        self.world = World.made(tmp, monkeypatch)
        if env is not None:
            from interfaces.driver.host import config as host_config
            self.world.projects, self.world.keep_files = host_config.projects_dir(env), True
            self.world.data["paths"] = views.identity(env)
            self.world.save()
            folder = folder or daemon.state_dir(env)
        self.folder = Path(folder or tmp / "poll")
        self.clients = []
        self._client = poll_client
        monkeypatch.setenv("SANDBOX_POLL_IDLE", "30")

    def client(self):
        c = self._client.Client(self.folder, job=self.world.job, hello=self.world.data["paths"])
        self.clients.append(c)
        return c

    def stop(self):
        """The service leaves (as one replaced, or killed, would); the next ask starts another."""
        c = self._client.Client(self.folder, spawn=False, hello=self.world.data["paths"])
        try:
            c.shutdown()
        except self._client.Failed:
            pass


def leave(env):
    """Has the polling service of `env`'s HOME leave, as a client of `env`'s projects directory and
    authentications file asks it (POLL-22): one a server under test started outlives it otherwise."""
    from interfaces.driver.host import views
    from services.poll.host import client as poll_client
    c = poll_client.Client(daemon.state_dir(env), spawn=False, hello=views.identity(env))
    try:
        c.shutdown()
    except (poll_client.Failed, daemon.Refused, OSError):
        pass
