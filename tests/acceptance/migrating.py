"""The migration script (REQUIREMENTS.md › Installation and running › The migration script: MIG-01 to MIG-19; SECURITY.md: SEC-134, SEC-135; ARCHITECTURE.md › Migrations), for the files that test it and for no other: test_migration.py, test_migration_cases.py, test_migration_settings.py, test_migration_code.py, test_migration_install.py,
test_migration_install_host.py and test_stack_update.py. They go with it, and this file too (MIG-16).

It moves an installation of the version before to what the integration branch has: it ends its sessions, copies what is kept of it in the three directories of the home into the stack's volume (MIG-06, MIG-07, MIG-11, MIG-12), and with it what NAME had entered in the settings directory (MIG-17 to MIG-19), and removes its Docker broker, all of its units, the web UI's launcher, the environment file, the service key and the tokens beside it; ./install.sh registers anew what is a unit still, a driver's alone: the sweep is a container of the stack. The three
directories stay, less that key and those tokens, and it names them with the command that removes them (MIG-15); and it says that lingering, where it is on, is needed no longer.

    migrate(host, …)            the command that migrates, on a host of the test's own (stack_host.py), as root: what it said. Named here alone
    engine(host, why)           meanwhile Docker Engine is another version, or does not say which (ENGINES)
    names_the_script(…)         whether a refusal names that command (MIG-02, MIG-03)
    installed(host, …)          the version before, installed on `Host(of=BEFORE)` by its own two installers, this checkout then put in the place of its own (unless `update=False`), as `git pull` does; with `stand_in` its sandbox service is SERVICE, which has the sessions the test says, and whose unit and the others' say
                                when they are stopped: events(host)
    container(host, …)          one of root's making, as a run or a demo of before has them, or somebody else
    left(host)                  what of the version before there is still, of what the script is to have ended and removed (MIG-10, MIG-13); [] for none
    snapshot(host)              all that the script could change, for a run that is to change nothing

The copy (test_migration_copy.py, test_migration_copy_cases.py, test_stack_update.py):

    plant(host, bulk)           files in the three directories of NAME's home, as such a version leaves them: NAME's own, and what containers wrote there as root and as another uid, with modes, times, names and links of every kind (HELD), and what is not to be copied (WORKSPACES, STAYS); `bulk` MB of a run's home copy, beside 4000 small files
    at_home(host), in_volume(host, top)   {path in the home: its kind and mode, owner, time, and content or where it leads} of what there is of HELD in the home, and in the volume, whose place is `top`; without sockets and pipes, which are no files to keep
    differs(home, volume)       what of the one is not in the other as it was; [] where all is
    hold(host, top)             from now on: the processes that copy are stopped (SIGSTOP) in the middle of it; held(host) once they are, let(host, signal) sends the script one, if any, and has them go on
    small_disk(host)            Docker's data on a file system of 64 MB from now on: where its volumes lie then
    about(size, text)           whether a text names that size, in whichever unit"""
from __future__ import annotations

import json
import re
import shlex
from contextlib import contextmanager

from acceptance.stack_host import BEFORE, GID, HOME, HOME_DATA as DATA, HOME_STATE as STATE, HOME_WORKSPACES as WORKSPACES, KEPT, NAME, PARTS as OF_THE_VOLUME, UID, VOLUME, Done, Host, at_home  # noqa: F401  (BEFORE: for the files that use this one)

SCRIPT = "migrate-to-stack.py"
SANDBOX_UNIT = "claude-sandbox-sandbox.service"
SERVICES = (*(f"claude-sandbox-{name}.service" for name in ("agent", "credentials", "credproxy", "plugin-data", "poll")), SANDBOX_UNIT)
WEB, ORCHESTRATOR = "claude-sandbox-web.service", "claude-sandbox-orchestrator.service"
SWEEP = ("claude-sandbox-sweep-runs.timer", "claude-sandbox-sweep-runs.service")
OLD_UNITS = (*SERVICES, WEB, ORCHESTRATOR, *SWEEP)
UNITS = f"{HOME}/.config/systemd/user"
BROKER = "/usr/local/lib/claude-sandbox"  # root's copy of the Docker broker
KEY, ENVIRONMENT = f"{STATE}/service.key", f"{HOME}/.config/claude-sandbox/environment"
TOKENS = (f"{STATE}/driver.token", f"{STATE}/executor.token")  # what a later version laid beside the key, until root's program had them (MIG-13)
LAUNCHER = f"{HOME}/.local/bin/claude-sandbox-web"
PARTS = {at_home(place): part for place, part in OF_THE_VOLUME.items()}
DIRECTORIES = (STATE, WORKSPACES, DATA)  # what the sandbox keeps in the home
PLACE = "/opt/of-before"  # the stand-in's: SERVICE, NOTE and what they tell


def migrate(host, *args, user: str = NAME, by: str = "root", script: str = "", shown: str = "", timeout: int = 400) -> Done:
    """The script run with `--user` `user`, with nothing on its input; `script` another copy of it, whose directory is then where it is run in; `shown` a file that has what it says as it says it, on a terminal."""
    of = script or f"{host.checkout}/{SCRIPT}"
    assert host.run(f"test -f {shlex.quote(of)}").status == 0, f"MIG-01: there is no {SCRIPT} at the repository's root"
    where = script.rpartition("/")[0] if script else "/"
    command = f"cd {shlex.quote(where)} && {shlex.quote(of)} --user {shlex.quote(user)} {shlex.join(args)}"
    return host.run(f"script -qefc {shlex.quote(command)} {shlex.quote(shown)}" if shown else command, user=by, timeout=timeout)


# What Docker answers where the script asks it for a version (MIG-20), {why: (a command that says it, what the script's message then names)}.
ENGINES = {"an older one": ("""/usr/bin/docker "$@" | sed "s/$(/usr/bin/docker version --format '{{.Server.Version}}' | sed 's/[.]/[.]/g')/27.5.1/g" """, ("27.5.1", "28.0")), "it fails": ("echo 'no answer' >&2; exit 1", ("28.0",)), "it says nothing": ("exit 0", ("28.0",))}


@contextmanager
def engine(host, why: str):
    """Meanwhile Docker answers as ENGINES has it: a `docker` before the host's own on root's PATH, which hands every other command on."""
    at = "/usr/local/sbin/docker"
    host.sh(f"cat >{at} && chmod 755 {at}", input=f"""#!/bin/sh
case " $* " in *" version "*|*" info "*|*" --version "*|*" -v "*) {ENGINES[why][0]} ;; *) exec /usr/bin/docker "$@" ;; esac
""")
    try:
        yield
    finally:
        host.sh(f"rm {at}")


def names_the_script(said: str, root, user: str) -> bool:
    return f"sudo {root}/{SCRIPT} --user {user}" in said


# --- the version before -------------------------------------------------------------------------------------------------------------

SESSIONS = [{"id": f"0000000{n}", "run_id": f"00000{n}", "title": f"the title of {n}", "project": f"widget-{n}", "live": n > 0} for n in range(3)]  # the first has ended

# What a unit of before says as it is told to stop, and SERVICE of what it is asked: a line each in PLACE/events, with the time, and what the script had said by then.
NOTE = r"""
import json, os, subprocess, sys, time
def note(what, of, **more):
    try:
        with open("/run/migration-said", errors="replace") as f:
            said = f.read()
    except OSError:
        said = ""
    line = json.dumps({"what": what, "of": of, "at": time.time_ns(), "said": said, **more}) + "\n"
    with open("/opt/of-before/events", "a") as f:
        f.write(line)
def active():
    listed = subprocess.run(["systemctl", "--user", "list-units", "--no-legend", "--plain", "--state=active", "claude-sandbox-*"], capture_output=True, text=True).stdout
    return sorted(line.split()[0] for line in listed.splitlines() if line.strip())
if __name__ == "__main__":
    note(sys.argv[1], sys.argv[2])
"""
# The sandbox service of the version before, played: version 1 of the wire on `sessions/daemon.sock`, hello first on each connection, `list` and `stop`, NAME's own processes alone answered. A session ends once every other that runs was told to stop too (or 30 s later), and the record of its run goes 2 s after that, as its hooks have run. One that is `stays` never ends.
SERVICE = r"""
import json, os, socket, struct, sys, threading, time
sys.path.insert(0, "/opt/of-before")
from note import active, note
sessions = json.load(open("/opt/of-before/sessions.json"))
folder = os.path.expanduser("~/.local/state/claude-sandbox/sessions")
record = lambda s: f"{folder}/runs/{s['run_id']}-1a2b3c4d"
live, asked, every = {s["id"] for s in sessions if s["live"]}, set(), threading.Event()
for s in sessions:
    if s["live"]:
        os.makedirs(record(s), exist_ok=True)
        with open(record(s) + "/run.json", "w") as f:
            json.dump({"id": s["run_id"] + "-1a2b3c4d", "args": {}}, f)
def summary(s):
    return {"id": s["id"], "ui": "chat", "run_id": s["run_id"], "key": s["project"] + "/" + s["run_id"], "meta": {"project": s["project"], "kind": "run", "role": "", "branch": ""}, "started": 1.0, "exit": None if s["live"] else 0, "status": "idle", "ready": True, "title": s["title"],
            "tool": None, "said": "", "cost": None, "context": None, "waiting": 0, "todos": [], "info": {}, "lost": False, "events": 1}
def ends(s):
    together = every.wait(30)
    s["live"] = False
    time.sleep(2)
    note("over", s["id"], active=active(), together=together)
    os.unlink(record(s) + "/run.json")
def answered(request, uid):
    if uid != os.getuid():
        return {"error": {"kind": "forbidden", "message": "another user"}}
    if request.get("v") != 1 or "token" in request:
        return {"error": {"kind": "bad_request", "message": "of another version"}}
    if request["op"] == "hello":
        return {"ok": {"service": "claude-sandbox-sandbox.service", "v": 1, "ops": {}}}
    if request["op"] == "list":
        return {"ok": [summary(s) for s in sessions]}
    if request["op"] == "stop":
        [s] = [s for s in sessions if s["id"] == request["args"]["id"]]
        note("stop", s["id"], active=active())
        if s["live"] and s["id"] not in asked:
            asked.add(s["id"])
            if not s.get("stays"):
                threading.Thread(target=ends, args=(s,), daemon=True).start()
            if asked >= live:
                every.set()
        return {"ok": None}
    return {"error": {"kind": "unknown_op", "message": request["op"]}}
def serve(conn):
    uid = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1]
    note("connected", str(uid))
    with conn, conn.makefile("rwb") as f:
        for line in f:
            f.write(json.dumps(answered(json.loads(line), uid)).encode() + b"\n")
            f.flush()
at = folder + "/daemon.sock"
if os.path.lexists(at):
    os.unlink(at)
with socket.socket(socket.AF_UNIX) as server:
    server.bind(at)
    server.listen(16)
    note("serves", "")
    while True:
        threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()
"""
# The web UI as the version before registers it with `--bind`, from a checkout of its own whose serve.sh serves nothing: the server needs a build of the pages, which no test here is about.
WEB_AT, BIND = f"{HOME}/web of before", "10.9.8.7"
WEB_START = f'ExecStart="{WEB_AT}/drivers/web/serve.sh"'
WEB_UNIT = f"[Unit]\nDescription=claude-sandbox web UI\nAfter=network-online.target\n\n[Service]\n{WEB_START}\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n"


def installed(host, stand_in: list | None = None, lay_out=lambda: None, update: bool = True) -> None:
    """`stand_in`: SESSIONS or others like them; `lay_out`: what a test puts into the checkout of the version before; `update` False: that checkout stays, for the test to start sessions from, until it calls `host.updated()`."""
    done = host.install_host()
    assert done.status == 0, f"the check itself: the install-host.sh of the version before: {done.said[-2500:]}"
    lay_out()
    done = host.install()
    assert done.status == 0, f"the check itself: the install.sh of the version before: {done.said[-2500:]}"
    serve = shlex.quote(f"{WEB_AT}/drivers/web/serve.sh")
    host.sh(f"mkdir -p {shlex.quote(WEB_AT + '/drivers/web')} {UNITS}/{WEB}.d {HOME}/.local/bin && printf '#!/bin/sh\\nexec sleep infinity\\n' >{serve} && chmod 755 {serve} && ln -s {serve} {LAUNCHER}", user=NAME)
    host.sh(f"cat >{UNITS}/{WEB}", user=NAME, input=WEB_UNIT)
    host.sh(f"cat >{UNITS}/{WEB}.d/bind.conf", user=NAME, input=f'[Service]\nExecStart=\n{WEB_START} "--bind" "{BIND}" "--insecure-no-login"\n')
    for file in TOKENS:
        host.sh(f"umask 077; [ -e {file} ] || echo of-a-token >{file}", user=NAME)
    if stand_in is not None:
        host.sh(f"mkdir {PLACE} && chown {NAME}: {PLACE}")
        for name, text in {"note.py": NOTE, "service.py": SERVICE, "sessions.json": json.dumps(stand_in), "events": ""}.items():
            host.sh(f"cat >{PLACE}/{name}", user=NAME, input=text)
        for unit in OLD_UNITS:
            if unit in SWEEP:
                continue
            its = f"ExecStart=\nExecStart=/usr/bin/python3 {PLACE}/service.py\n" if unit == SANDBOX_UNIT else ""
            host.sh(f"mkdir -p {UNITS}/{unit}.d && cat >{UNITS}/{unit}.d/noted.conf", user=NAME, input=f"[Service]\n{its}ExecStop=/usr/bin/python3 {PLACE}/note.py stopping %n\n")
    host.sh(f"systemctl --user daemon-reload && systemctl --user enable --now {WEB} 2>&1 && systemctl --user restart {' '.join(u for u in OLD_UNITS if u not in SWEEP)}", user=NAME)
    if stand_in is not None:
        assert host.until(lambda: "serves" in [e["what"] for e in events(host)], 30, 0.2), "the check itself: the stand-in for the sandbox service does not serve"
        # What the units said as they were restarted is none of the test's.
        host.sh(f"python3 -I -c \"import json; at='{PLACE}/events'; kept=[l for l in open(at) if json.loads(l)['what'] == 'serves']; open(at, 'w').writelines(kept[-1:])\"", user=NAME)
    if update:
        host.updated()
    assert set(active(host)) >= {u for u in OLD_UNITS if u != SWEEP[1]}, f"the check itself: of the version before there run only {active(host)}"


def container(host, how: str, name: str, *labels: str) -> None:
    """A container of root's making that sleeps (`how` "run") or was only made ("create"), of an image made here of the host's own `sleep`: the host's Docker has none yet, and what it would pull is one address's for all of the hosts at once."""
    if not host.docker("images", "--quiet", "of-the-test").strip():
        host.sh("set -o pipefail; tar --create --dereference --file=- $(ldd /usr/bin/sleep | grep -o '/[^ ]*') /usr/bin/sleep 2>/dev/null | docker import - of-the-test >/dev/null")
    host.docker(how, *(["--detach"] if how == "run" else []), "--name", name, "--stop-timeout", "1", *[x for label in labels for x in ("--label", label)], "of-the-test", "/usr/bin/sleep", "3600")


def events(host) -> list[dict]:
    return [json.loads(line) for line in host.sh(f"cat {PLACE}/events").splitlines()]


def active(host) -> list[str]:
    """The units of the version before that run."""
    listed = host.sh("systemctl --user list-units --no-legend --plain --state=active,activating 'claude-sandbox-*'; true", user=NAME)
    return [unit for unit in OLD_UNITS if unit in [line.split()[0] for line in listed.splitlines() if line.strip()]]


def owned(host) -> list[str]:
    """The containers with NAME's label, running or not."""
    return host.docker("ps", "--all", "--filter", f"label=claude-sandbox.owner={UID}", "--format", "{{.Names}}").split()


def left(host) -> list[str]:
    there = [f"{unit} runs" for unit in active(host)]
    there += [f"the container {name}" for name in owned(host)]
    there += host.sh(f"find {UNITS} /etc/systemd/system -name 'claude-sandbox-*' 2>/dev/null; ls -d {BROKER} {ENVIRONMENT} {KEY} {' '.join(TOKENS)} /run/claude-sandbox/broker.sock 2>/dev/null; true").splitlines()
    if host.run(f"readlink {LAUNCHER}").said.strip().endswith("/drivers/web/serve.sh"):
        there.append(LAUNCHER)
    if host.run("systemctl is-active claude-sandbox-broker.service claude-sandbox-broker.socket").said.split().count("active"):
        there.append("the Docker broker runs")
    return there


LIST = r"""
import hashlib, json, os, stat, sys
found = {}
for top in sys.argv[1:]:
    for at, folders, files in os.walk(top):
        for path in [at, *(os.path.join(at, f) for f in files), *(p for d in folders if os.path.islink(p := os.path.join(at, d)))]:
            its = os.lstat(path)
            holds = os.readlink(path) if stat.S_ISLNK(its.st_mode) else hashlib.sha256(open(path, "rb").read()).hexdigest() if stat.S_ISREG(its.st_mode) else ""
            found[os.fsencode(path).decode(errors="replace")] = [stat.filemode(its.st_mode), its.st_uid, its.st_gid, holds]
print(json.dumps(found))
"""


def listing(host, *tops: str) -> dict:
    """{path: its kind, mode, owner and content, or where it leads} of all there is below each."""
    return json.loads(host.python(LIST, *tops, user="root"))


def snapshot(host) -> dict:
    """The units and what they run, root's part, the containers, and NAME's home but for what the services there write by themselves."""
    host.until(lambda: "ActiveState=activating" not in host.sh("systemctl --user show --property=ActiveState 'claude-sandbox-*'", user=NAME), 60)  # one that comes up between two looks is no difference
    pids = host.sh("systemctl --user show --property=Id,MainPID,ActiveState 'claude-sandbox-*'", user=NAME)
    roots = host.sh("systemctl show --property=Id,MainPID,ActiveState 'claude-sandbox-*'")
    return {**listing(host, "/etc/systemd/system", "/etc/claude-sandbox", BROKER, f"{HOME}/.config", f"{HOME}/.local/bin", f"{HOME}/.local/share", f"{HOME}/.agent-workspaces"), "units": sorted(pids.splitlines()), "root's units": sorted(roots.splitlines()),
            "containers": sorted(host.docker("ps", "--all", "--no-trunc", "--format", "{{.ID}} {{.Names}} {{.State}}").splitlines()), "key": host.run(f"sha256sum {KEY}").said}


def differ(before: dict, after: dict) -> list[str]:
    return [f"{name}: {before.get(name)} and then {after.get(name)}" for name in sorted({*before, *after}) if before.get(name) != after.get(name)]


# --- the copy (MIG-11) ----------------------------------------------------------------------------------------------------------------

RUN = "0a1b2c"
COPY = f"{STATE}/agent/homes/claude/{RUN}"
# What is copied and no service of before or of the stack changes by itself: in the volume each is as it was, its times too.
HELD = (COPY, f"{STATE}/plugin-data/plugins/of-before", f"{STATE}/agent/runs/{RUN}", f"{DATA}/data/kept")
SECRET = "of-the-secrets-of-before"
# What stays in the home alone (ARCHITECTURE.md, The migration to the stack): each of these files has SECRET in it.
STAYS = (f"{STATE}/credentials/runs/{RUN}-1a2b3c4d/credentials/token", f"{STATE}/credproxy/runs/x/of-before", f"{STATE}/delegation/of-before", f"{STATE}/poll/of-before", f"{STATE}/sessions/runs/{RUN}-1a2b3c4d/of-before",
         f"{WORKSPACES}/the-users-own/file", f"{DATA}/vscode/of-before/file")

PLANT = r"""
import json, os, socket, stat, sys
state, workspaces, data, copy = sys.argv[1:5]
uid, gid, bulk = map(int, sys.argv[5:])
OTHER = (4321, 4322)
os.umask(0)
def folder(path, owner=(uid, gid), mode=0o700):
    way = path.split("/")
    for n in range(2, len(way)):  # what is missing above it, NAME's own
        at = "/".join(way[:n])
        if at and not os.path.isdir(at):
            os.mkdir(at, 0o700), os.chown(at, uid, gid)
    if not os.path.isdir(path):
        os.mkdir(path)
    os.chown(path, *owner), os.chmod(path, mode)
    return path
def file(path, text, owner=(uid, gid), mode=0o600):
    with open(path, "wb") as f:
        f.write(text if isinstance(text, bytes) else text.encode())
    os.chown(path, *owner), os.chmod(path, mode)
for top in (state, workspaces, data):
    folder(top)
folder(copy)
file(copy + "/settings.json", "{}", mode=0o644)
file(copy + "/of root's", "of-roots", (0, 0), 0o600)
file(copy + "/program", "#!/bin/sh\n", (0, 0), 0o4755)
folder(copy + "/locked", (0, 0), 0o000)
file(copy + "/locked/in it", "of-roots", (0, 0), 0o000)
folder(copy + "/of another", OTHER, 0o2750)
file(copy + "/of another/file", "of-another", OTHER, 0o640)
file(os.fsencode(copy) + b"/a line\nbreak, \xff and 'quotes\" $(id)", "odd", mode=0o604)
file(copy + "/.hidden", "", mode=0o400)
file(copy + "/-rf", "no option", mode=0o600)
folder(copy + "/empty", mode=0o755)
os.link(copy + "/settings.json", copy + "/the same file")
for name, to in (("to-nothing", "/nowhere/at/all"), ("to-shadow", "/etc/shadow"), ("to-the-host", "/root"), ("beside", "settings.json"), ("round", "round")):
    os.symlink(to, f"{copy}/{name}")
    os.lchown(f"{copy}/{name}", *((0, 0) if name == "to-shadow" else (uid, gid)))
os.mkfifo(copy + "/pipe", 0o600)
os.chdir(copy)
with socket.socket(socket.AF_UNIX) as s:
    s.bind("socket")
os.chdir("/")
if bulk:
    many = folder(copy + "/many")
    for n in range(4000):
        file(f"{many}/{n}", f"{n}\n")
    with open(copy + "/bulk", "wb") as f:
        for _ in range(bulk):
            f.write(os.urandom(1 << 20))
file(folder(state + "/plugin-data/plugins/of-before") + "/entry", "an entry of a plugin's")
file(folder(data + "/data/kept") + "/by-hand", "put there by hand before the update")
file(folder(data + "/data/kept/sub", mode=0o755) + "/of-a-container", "of-roots", (0, 0), 0o644)
file(folder(state + "/agent/runs/0a1b2c") + "/home.json", "{}")
# Each with a time of its own, the directories last.
n = 0
for top in (copy, state + "/plugin-data/plugins/of-before", state + "/agent/runs/0a1b2c", data + "/data/kept"):
    for at, folders, files in os.walk(os.fsencode(top), topdown=False):
        for path in [*(os.path.join(at, f) for f in (*files, *(d for d in folders if os.path.islink(os.path.join(at, d))))), at]:
            n += 1
            when = 1_600_000_000_000_000_000 + n * 86_400_000_000_123
            os.utime(path, ns=(when, when), follow_symlinks=False)
"""

HOLDS = r"""
import hashlib, json, os, stat, sys
found = {}
for named, at in json.loads(sys.argv[1]).items():
    if not os.path.isdir(at) or os.path.islink(at):
        continue
    top = os.fsencode(at)
    for folder, folders, files in os.walk(top):
        for path in [folder, *(os.path.join(folder, f) for f in files), *(p for d in folders if os.path.islink(p := os.path.join(folder, d)))]:
            its = os.lstat(path)
            holds = os.fsdecode(os.readlink(path)) if stat.S_ISLNK(its.st_mode) else ""
            if stat.S_ISSOCK(its.st_mode) or stat.S_ISFIFO(its.st_mode):
                continue
            if stat.S_ISREG(its.st_mode):
                with open(path, "rb") as f:
                    holds = hashlib.file_digest(f, "sha256").hexdigest()
            found[named + os.fsdecode(path[len(top):])] = [stat.filemode(its.st_mode), its.st_uid, its.st_gid, its.st_mtime_ns, holds]
print(json.dumps({name: its for name, its in found.items() if name not in sys.argv[2:]}))
"""


def plant(host, bulk: int = 0) -> None:
    host.python(PLANT, STATE, WORKSPACES, DATA, COPY, UID, GID, bulk, user="root", timeout=600)
    for file in STAYS:
        host.sh(f"umask 077; mkdir -p {file.rpartition('/')[0]} && echo {SECRET} >{file}", user=NAME)


def at_home(host) -> dict:
    return json.loads(host.python(HOLDS, json.dumps({at: at for at in HELD}), user="root", timeout=600))


def there(path: str, top: str = KEPT) -> str:
    """Where what lies in the home at `path` lies in the volume whose place is `top`."""
    [(of, part)] = [(of, part) for of, part in PARTS.items() if path == of or path.startswith(of + "/")]
    return f"{top}/{part}{path[len(of):]}"


def in_volume(host, top: str = KEPT) -> dict:
    return json.loads(host.python(HOLDS, json.dumps({at: there(at, top) for at in HELD}), user="root", timeout=600))


def differs(home: dict, volume: dict) -> list[str]:
    return [*(f"{path!r} is not there" for path in home if path not in volume), *(f"{path!r}: {volume[path]} and was {its}" for path, its in home.items() if path in volume and volume[path] != its),
            *(f"{path!r} was not there" for path in volume if path not in home)]


# Stops every process that has something of the volume open once part of what is to be copied is there and part is not, and says in /root/held which these are and which is the script's first; where all was there already, lets them go on and says that.
HOLD = r"""
import json, os, signal, time
top, wanted, end = *json.load(open("/root/hold.json")), time.monotonic() + 600
def words(pid):
    with open(f"/proc/{pid}/cmdline", "rb") as f:
        return f.read().split(b"\0")
def parent(pid):
    with open(f"/proc/{pid}/stat") as f:
        return f.read().rpartition(")")[2].split()[1]
def every():
    return [pid for pid in os.listdir("/proc") if pid.isdigit() and int(pid) != os.getpid()]
def copying():
    for pid in every():
        try:
            if any(os.readlink(f"/proc/{pid}/fd/{fd}").startswith(top + "/") for fd in os.listdir(f"/proc/{pid}/fd")):
                yield int(pid)
        except OSError:
            pass
def ours():
    its = {}
    for pid in every():
        try:
            if any(w.endswith(b"/migrate-to-stack.py") for w in words(pid)[1:3]) and words(pid)[0].rpartition(b"/")[2].startswith(b"python"):
                its[pid] = parent(pid)
        except OSError:
            pass
    return [int(pid) for pid, of in its.items() if of not in its]
said = None
while said is None and time.monotonic() < end:
    if (pids := list(copying())) and any(map(os.path.lexists, wanted)):
        for pid in pids:
            os.kill(pid, signal.SIGSTOP)
        missing = [path for path in wanted if not os.path.lexists(path)]
        if not missing:
            for pid in pids:
                os.kill(pid, signal.SIGCONT)
        said = {"pids": pids, "script": ours(), "missing": missing}
    else:
        time.sleep(0.002)
with open("/root/held.new", "w") as f:
    json.dump(said, f)
os.rename("/root/held.new", "/root/held")
"""


def hold(host, top: str = KEPT) -> None:
    host.sh("rm -f /root/held; cat >/root/hold.json", input=json.dumps([top, [there(path, top) for path, its in at_home(host).items() if its[0][0] != "d"]]))
    host.sh("cat >/root/hold.py", input=HOLD)
    host.sh("systemd-run --quiet --collect --unit cs-test-hold python3 -I /root/hold.py")


def held(host, running) -> dict:
    """`running`: the script's run, a future: the test fails with what it said where it ended and nothing was ever copied."""
    assert host.until(lambda: host.run("test -e /root/held").status == 0 or running.done(), 300, 0.2) and host.until(lambda: host.run("test -e /root/held").status == 0, 3), \
        f"MIG-11: the script ended, and copied nothing: {running.result().said[-2500:]}"
    said = json.loads(host.sh("cat /root/held"))
    assert said and said["missing"], "the check itself: the copy was not caught in the middle"
    assert len(said["script"]) == 1, f"the check itself: {said['script']} are the script's"
    return said


def let(host, its: dict, signal: str = "") -> None:
    if signal:
        host.sh(f"kill -{signal} {its['script'][0]}")
    host.run(f"kill -CONT {' '.join(map(str, its['pids']))}")


def small_disk(host) -> str:
    config = json.loads(host.sh("cat /etc/docker/daemon.json"))
    host.sh("cat >/etc/docker/daemon.json", input=json.dumps({**config, "data-root": "/dev/shm/docker"}))
    host.sh("systemctl restart docker.service")
    assert int(host.sh("df --output=size -B1 /dev/shm").split()[-1]) <= 1 << 26, "the check itself: /dev/shm holds more than 64 MB"
    return f"/dev/shm/docker/volumes/{VOLUME}/_data"


SIZES = {"": 1, "b": 1, "bytes": 1, "byte": 1, **{f"{p}{b}": of ** n for n, p in enumerate("kmgt", 1) for b, of in (("", 1024), ("b", 1000), ("ib", 1024))}}


def sizes(text: str) -> list[float]:
    """The sizes a text names, in bytes: a number with a unit."""
    return [float(n.replace(",", "")) * SIZES[unit.lower()] for n, unit in re.findall(r"(?<![\w./-])(\d[\d,]*(?:\.\d+)?)\s?(bytes?|[KMGTkmgt]i?B?|B)\b", text)]


def about(size: float, text: str) -> bool:
    """Whether the text names that size: rounded, by whichever unit."""
    return any(abs(one - size) <= size * 0.12 for one in sizes(text))
