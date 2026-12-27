"""The migration script (REQUIREMENTS.md › Installation and running › The migration script: MIG-01 to MIG-16; SECURITY.md: SEC-134, SEC-135; ARCHITECTURE.md › Migrations), for the files that test it and for no other: test_migration.py, test_migration_cases.py, test_migration_code.py, test_migration_install.py,
test_migration_install_host.py and test_stack_update.py. They go with it, and this file too (MIG-16).

Today it moves an installation of the version before to what the integration branch has: it ends its sessions and removes its Docker broker, all of its units, the web UI's launcher and the environment file; ./install.sh registers anew what is a unit still, a driver's alone: the sweep is a container of the stack. The three directories of the home that the sandbox keeps things in are the stack's too until step 5.1 of stage 5, and
the service key in one of them until step 5.11: until then the script leaves them alone and says nothing of them. With step 5.1 come the copy into the stack's volume (MIG-06, MIG-07, MIG-11, MIG-12) and the line of MIG-15 that names the directories, with their tests beside these.

    migrate(host, …)            the command that migrates, on a host of the test's own (stack_host.py), as root: what it said. Named here alone
    names_the_script(…)         whether a refusal names that command (MIG-02, MIG-03)
    installed(host, …)          the version before, installed on `Host(of=BEFORE)` by its own two installers, this checkout then put in the place of its own (unless `update=False`), as `git pull` does; with `stand_in` its sandbox service is SERVICE, which has the sessions the test says, and whose unit and the others' say
                                when they are stopped: events(host)
    container(host, …)          one of root's making, as a run or a demo of before has them, or somebody else
    left(host)                  what of the version before there is still, of what the script is to have ended and removed (MIG-10, MIG-13); [] for none
    snapshot(host)              all that the script could change, for a run that is to change nothing"""
from __future__ import annotations

import json
import shlex

from acceptance.stack_host import BEFORE, HOME, NAME, STATE, UID, Done, Host  # noqa: F401  (BEFORE: for the files that use this one)

SCRIPT = "migrate-to-stack.py"
SANDBOX_UNIT = "claude-sandbox-sandbox.service"
SERVICES = (*(f"claude-sandbox-{name}.service" for name in ("agent", "credentials", "credproxy", "plugin-data", "poll")), SANDBOX_UNIT)
WEB, ORCHESTRATOR = "claude-sandbox-web.service", "claude-sandbox-orchestrator.service"
SWEEP = ("claude-sandbox-sweep-runs.timer", "claude-sandbox-sweep-runs.service")
OLD_UNITS = (*SERVICES, WEB, ORCHESTRATOR, *SWEEP)
UNITS = f"{HOME}/.config/systemd/user"
BROKER = "/usr/local/lib/claude-sandbox"  # root's copy of the Docker broker
KEY, ENVIRONMENT = f"{STATE}/service.key", f"{HOME}/.config/claude-sandbox/environment"
LAUNCHER = f"{HOME}/.local/bin/claude-sandbox-web"
DIRECTORIES = (STATE, f"{HOME}/.agent-workspaces", f"{HOME}/.local/share/claude-sandbox")  # what the sandbox keeps in the home
PLACE = "/opt/of-before"  # the stand-in's: SERVICE, NOTE and what they tell


def migrate(host, *args, user: str = NAME, by: str = "root", script: str = "", shown: str = "", timeout: int = 400) -> Done:
    """The script run with `--user` `user`, with nothing on its input; `script` another copy of it, whose directory is then where it is run in; `shown` a file that has what it says as it says it, on a terminal."""
    of = script or f"{host.checkout}/{SCRIPT}"
    assert host.run(f"test -f {shlex.quote(of)}").status == 0, f"MIG-01: there is no {SCRIPT} at the repository's root"
    where = script.rpartition("/")[0] if script else "/"
    command = f"cd {shlex.quote(where)} && {shlex.quote(of)} --user {shlex.quote(user)} {shlex.join(args)}"
    return host.run(f"script -qefc {shlex.quote(command)} {shlex.quote(shown)}" if shown else command, user=by, timeout=timeout)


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
    there += host.sh(f"find {UNITS} /etc/systemd/system -name 'claude-sandbox-*' 2>/dev/null; ls -d {BROKER} {ENVIRONMENT} /run/claude-sandbox/broker.sock 2>/dev/null; true").splitlines()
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
    pids = host.sh("systemctl --user show --property=Id,MainPID,ActiveState 'claude-sandbox-*'", user=NAME)
    roots = host.sh("systemctl show --property=Id,MainPID,ActiveState 'claude-sandbox-*'")
    return {**listing(host, "/etc/systemd/system", "/etc/claude-sandbox", BROKER, f"{HOME}/.config", f"{HOME}/.local/bin", f"{HOME}/.local/share", f"{HOME}/.agent-workspaces"), "units": sorted(pids.splitlines()), "root's units": sorted(roots.splitlines()),
            "containers": sorted(host.docker("ps", "--all", "--no-trunc", "--format", "{{.ID}} {{.Names}} {{.State}}").splitlines()), "key": host.run(f"sha256sum {KEY}").said}


def differ(before: dict, after: dict) -> list[str]:
    return [f"{name}: {before.get(name)} and then {after.get(name)}" for name in sorted({*before, *after}) if before.get(name) != after.get(name)]
