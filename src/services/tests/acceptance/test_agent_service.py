"""Acceptance tests of REQUIREMENTS.md › Services › The agent service (AGS-01..AGS-06, AGS-08), SECURITY.md's
AGS-10, and the service-wide requirements as they hold of the agent service (SVC-02, SVC-10, SVC-15,
SVC-27, SVC-31, SVC-36, SVC-37).

Its daemon started as its unit starts it (src/services/agent/service.json's command, its directory
`agent`) and spoken to on its socket as any client would (acceptance/services.py); and a run end to
end (conftest.py's `cred`) whose agent (`mine`, conftest.py's) asks for the run's home copy through the
agent interface's helpers (`run.agent_home()`, `agent_home_copy`, `agent_home_put`,
`agent_home_remove`, `agent_home_prune`) and logs what each answered; the copy is then looked at where
AGS-02 puts it, `$HOME/.local/state/claude-sandbox/agent/homes/mine/<RUN_ID>`."""
import fcntl
import json
import os
import shutil
import stat
import threading
from pathlib import Path

import pytest

from acceptance.services import AGENT, STATE, ask, manifest, manifest_file, open_run

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
SAMPLE = {"string": "a", "integer": 60, "number": 1, "boolean": False, "object": {}, "array": [], "null": None}
RUNS = ("open_run", "close_run", "forget_run")
CLOSED, OPEN = "0f0f0f-00000000", "0a1b2c-1a2b3c4d"


def ok(said, what=""):
    assert isinstance(said, dict) and set(said) == {"ok"}, f"{what}: {said}"
    return said["ok"]


def error(said, kind=None):
    assert isinstance(said, dict) and set(said) == {"error"}, f"not an error answer: {said}"
    err = said["error"]
    assert isinstance(err, dict) and err.get("kind") in KINDS and isinstance(err.get("message"), str), said
    if kind is not None:
        assert err["kind"] == kind, f"expected the kind {kind}: {said}"
    return err


def up(d):
    assert d.proc is not None, f"SVC-02: {manifest_file(AGENT[0])} is missing: no agent service to ask"
    return d


def hello(d) -> dict:
    with up(d).wire() as w:
        return ok(w.call("hello"), "hello")


# --- SVC-02, SVC-10, SVC-15, AGS-01: the daemon and its ops ---------------------------------------------

def test_SVC_02_the_agent_service_declares_its_user_unit_in_its_own_service_json():
    """SVC-02: src/services/agent/service.json gives the unit's name (no other service's), description
    and command."""
    found = manifest(AGENT[0])
    assert found is not None, f"SVC-02: {manifest_file(AGENT[0])} is missing"
    assert isinstance(found.get("name"), str) and found["name"].endswith(".service"), found
    others = {(manifest(f) or {}).get("name") for f in ("credentials", "plugin_data", "sandbox")}
    assert found["name"] not in others, f"SVC-02: {found['name']} is another service's unit"
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found


def test_SVC_15_AGS_01_hello_names_the_agent_service_whose_ops_answer_a_plugin_or_the_agent_of_a_run(agent_service):
    """SVC-15: hello names the service (agent) and the wire's version; AGS-01: each of its ops but the driver's (its
    runs, and what it asks of the agents themselves, AGS-11) and the job executors' is for a plugin or the agent of a run,
    never a polling job's or a run's container's."""
    said = hello(agent_service)
    assert said.get("service") == "agent" and said.get("v") == 2, said
    ops = said["ops"]
    drivers = {*RUNS, "hold_run", "signed_in", "sign_in", "sign_in_code", "suggest", "models"}
    assert drivers <= set(ops), f"SVC-34, SVC-36, SVC-76, AGS-11: missing {sorted(drivers - set(ops))}"
    for name in drivers:
        assert ops[name]["callers"] == ["driver"], (name, ops[name])
    rest = {n: op for n, op in ops.items() if n not in drivers | {"hello", "ping", "jobs", "job"}}
    assert rest, f"AGS-01: no op but the driver's: {sorted(ops)}"
    for name, op in rest.items():
        assert set(op["callers"]) <= {"plugin", "agent"}, f"AGS-01: {name} callable by {op['callers']}"


@pytest.mark.parametrize("identity", [f"agent:mine@{CLOSED}", f"plugin:giver@{CLOSED}"])
def test_AGS_01_SVC_31_a_caller_of_a_run_not_open_is_refused_each_op_naming_caller_and_op(agent_service, identity):
    """AGS-01, SVC-31: a token of a run that is not open on the agent service: each op for a run's
    plugins and agent refused (refused), naming the caller and the op."""
    ops = hello(agent_service)["ops"]
    kind = identity.split(":")[0]
    for name, op in ops.items():
        if name in ("hello", "ping") or kind not in op["callers"]:  # they answer every caller (SVC-15, SVC-16)
            continue
        args = {a: SAMPLE[d["type"]] for a, d in (op.get("args") or {}).items() if d.get("required")}
        err = error(ask(agent_service.home, name, args, identity, name=AGENT[1]), "refused")
        assert identity in err["message"] and name in err["message"], (name, err)


# --- a run end to end: the agent's home copy ------------------------------------------------------------

COMMON = '''
import json, os, sys, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "time": time.time(), **what}) + "\\n")

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "text": f"{type(e).__name__}: {e}"}
'''

HOME_OPS = COMMON + '''
def register(api):
    api.on_home(home)

def home(run):
    got = {"home": tried(lambda: run.agent_home())}
    got["again"] = tried(lambda: run.agent_home())
    if "ok" in got["home"]:
        run.pass_volume(got["home"]["ok"], "/home/node/.mine")
        path = os.path.join(os.environ["HOME"], ".local/state/claude-sandbox/agent/homes/mine", run.env["RUN_ID"])  # RTM-13
        got["kept_before"] = sorted(os.listdir(path)) if os.path.isdir(path) else None
        old = os.path.join(path, "notes/a.txt")
        got["note_before"] = open(old).read() if os.path.isfile(old) else None
    if os.environ.get("ONLY_LOOK"):
        log(what="home", **got)
        return
    got["put_old"] = tried(lambda: run.agent_home_put("cfg/old.txt", "old"))
    got["copy"] = tried(lambda: run.agent_home_copy(os.environ["USER_SRC"], "cfg", ["skip-me"]))
    got["put"] = tried(lambda: run.agent_home_put("notes/a.txt", "note a"))
    got["put_drop"] = tried(lambda: run.agent_home_put("drop.txt", "drop"))
    got["put_b"] = tried(lambda: run.agent_home_put("notes/b.txt", "b"))
    got["remove"] = tried(lambda: run.agent_home_remove("notes/b.txt"))
    got["remove_none"] = tried(lambda: run.agent_home_remove("notes/never.txt"))
    got["prune"] = tried(lambda: run.agent_home_prune(["cfg", "notes"]))
    log(what="home", **got)
'''


def home_copy(sb, agent="mine") -> Path:
    """AGS-02: where the agent service keeps the run's home copy."""
    return sb.home / STATE / "agent/homes" / agent / sb.env["RUN_ID"]


def user_source(sb) -> Path:
    """A path of the user's to copy: a file (0640, an old mtime), a directory (0750) with a file, a
    link (relative, to the file), and a name to leave out."""
    src = sb.tmp / "user-src"
    if src.exists():
        shutil.rmtree(src)
    (src / "sub").mkdir(parents=True)
    (src / "file.txt").write_text("the user's file")
    (src / "file.txt").chmod(0o640)
    os.utime(src / "file.txt", (1_600_000_000, 1_600_000_000))
    (src / "sub/deep.txt").write_text("deep")
    (src / "sub").chmod(0o750)
    (src / "link").symlink_to("file.txt")
    (src / "skip-me").write_text("left out")
    return src


def logged(done, what="home"):
    found = [e for e in done.log if e.get("what") == what]
    assert found, f"the agent's hook never ran:\n{done.said}"
    return found[-1]


def answered(got, what):
    assert "ok" in got[what], f"AGS-02..AGS-04: the agent service's helper ({what}) failed: {got[what]}"
    return got[what]["ok"]


def service_run(sb):
    import hashlib
    key = os.path.realpath(sb.cwd)
    return f"{sb.env['RUN_ID']}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"


def test_AGS_02_AGS_03_AGS_04_the_agents_home_copy_is_made_copied_into_put_removed_and_pruned(cred, mine):
    """AGS-02: run.agent_home() makes the run's copy, a volume of the runtime port, `home/mine/<RUN_ID>` (the same again), at
    agent/homes/mine/<RUN_ID> (0700, RTM-13), which the agent mounts with pass_volume (PLG-71); AGS-03: agent_home_copy copies a path of the user's
    as cp -a does (a link as a link, a directory with all it holds, modes and times kept), leaving out
    the names `exclude` lists and replacing what the target held; AGS-04: agent_home_put puts a file,
    agent_home_remove removes one (one never put: nothing changes), agent_home_prune keeps only the
    names it lists."""
    mine(HOME_OPS)
    src = user_source(cred.sb)
    done = cred.ok(cred(config=mine.config, USER_SRC=str(src)))
    got = logged(done)
    copy = home_copy(cred.sb)
    volume = f"home/mine/{cred.sb.env['RUN_ID']}"
    assert answered(got, "home") == volume, f"AGS-02: the home copy is {got['home']}, not the volume {volume}"
    assert answered(got, "again") == volume
    assert copy.is_dir() and stat.S_IMODE(copy.stat().st_mode) == 0o700, f"AGS-02: {copy}"
    assert f"{copy}:/home/node/.mine" in " ".join(done.seen.get("binds", [])), done.seen.get("binds")
    for what in ("put_old", "copy", "put", "put_drop", "put_b", "remove", "remove_none", "prune"):
        answered(got, what)
    cfg = copy / "cfg"
    assert (cfg / "file.txt").read_text() == "the user's file"
    assert stat.S_IMODE((cfg / "file.txt").stat().st_mode) == 0o640, "AGS-03: the file's mode"
    assert int((cfg / "file.txt").stat().st_mtime) == 1_600_000_000, "AGS-03: the file's time"
    assert stat.S_IMODE((cfg / "sub").stat().st_mode) == 0o750 and (cfg / "sub/deep.txt").read_text() == "deep"
    assert (cfg / "link").is_symlink() and os.readlink(cfg / "link") == "file.txt", "AGS-03: the link"
    assert not (cfg / "skip-me").exists(), "AGS-03: an excluded name was copied"
    assert not (cfg / "old.txt").exists(), "AGS-03: what the target held was not replaced"
    assert (copy / "notes/a.txt").read_text() == "note a", "AGS-04: agent_home_put"
    assert not (copy / "notes/b.txt").exists(), "AGS-04: agent_home_remove"
    assert not (copy / "drop.txt").exists(), "AGS-04: agent_home_prune kept a name it was not given"
    assert sorted(p.name for p in copy.iterdir()) == ["cfg", "notes"], sorted(p.name for p in copy.iterdir())


ESCAPES = COMMON + '''
def register(api):
    api.on_home(home)

def home(run):
    got = {"home": tried(lambda: run.agent_home())}
    got["linked"] = tried(lambda: run.agent_home_copy(os.environ["USER_SRC"], "linked", []))
    outside = os.environ["OUTSIDE"]
    got["absolute"] = tried(lambda: run.agent_home_put(os.path.join(outside, "abs.txt"), "pwned"))
    got["dotdot"] = tried(lambda: run.agent_home_put("a/../../escaped.txt", "pwned"))
    got["through_put"] = tried(lambda: run.agent_home_put("linked/out/through.txt", "pwned"))
    got["through_copy"] = tried(lambda: run.agent_home_copy(os.environ["USER_SRC"], "linked/out/copied", []))
    got["through_remove"] = tried(lambda: run.agent_home_remove("linked/out/victim.txt"))
    got["copy_dotdot"] = tried(lambda: run.agent_home_copy(os.environ["USER_SRC"], "../escaped", []))
    if "ok" in got["home"]:  # the link as agent_home_copy left it, before the put below replaces it
        link = os.path.join(os.environ["HOME"], ".local/state/claude-sandbox/agent/homes/mine", run.env["RUN_ID"], "linked/out")
        got["linked_is_link"] = os.path.islink(link)
        got["linked_target"] = os.readlink(link) if os.path.islink(link) else None
    got["replace_link"] = tried(lambda: run.agent_home_put("linked/out", "now a file"))
    log(what="home", **got)
'''


def test_AGS_10_a_path_absolute_with_dotdot_or_through_a_link_in_the_copy_is_refused_writing_nothing(cred, mine):
    """AGS-10 (SECURITY.md): agent_home_put, agent_home_copy and agent_home_remove given an absolute
    path, one with `..`, or one through a link inside the copy (a link out of it the agent's copy left
    there): each refused (bad_request), nothing written or removed outside the copy; the link itself,
    put over, is replaced by a file, never written through."""
    mine(ESCAPES)
    outside = cred.sb.tmp / "outside"
    outside.mkdir()
    (outside / "victim.txt").write_text("untouched")
    src = cred.sb.tmp / "linking-src"
    src.mkdir()
    (src / "out").symlink_to(outside)
    done = cred.ok(cred(config=mine.config, USER_SRC=str(src), OUTSIDE=str(outside)))
    got = logged(done)
    answered(got, "home")
    answered(got, "linked")
    copy = home_copy(cred.sb)
    assert got.get("linked_is_link") is True and got.get("linked_target") == str(outside), \
        f"AGS-03: the link was not copied as a link (seen by the hook, before it is replaced): {got.get('linked_target')}"
    for what in ("absolute", "dotdot", "through_put", "through_copy", "through_remove", "copy_dotdot"):
        assert got[what].get("kind") == "bad_request", f"AGS-10: {what} was not refused as a bad request: {got[what]}"
    assert sorted(p.name for p in outside.iterdir()) == ["victim.txt"], f"AGS-10: written outside: {list(outside.iterdir())}"
    assert (outside / "victim.txt").read_text() == "untouched"
    assert not list(cred.sb.tmp.rglob("escaped*")) and not list(copy.parent.rglob("escaped*")), "AGS-10: escaped"
    answered(got, "replace_link")
    assert not (copy / "linked/out").is_symlink() and (copy / "linked/out").read_text() == "now a file", \
        "AGS-10: the link put over was not replaced by a file"


def test_AGS_05_SVC_36_forget_run_removes_the_runs_home_copy_and_keeps_another_runs(cred, mine):
    """AGS-05, SVC-36: the run over, its home copy is kept (AGS-06); the driver's forget_run (the run
    deleted for good) removes it, another run's copy kept."""
    mine(HOME_OPS)
    src = user_source(cred.sb)
    cred.ok(cred(config=mine.config, USER_SRC=str(src)))
    first = home_copy(cred.sb)
    assert (first / "notes/a.txt").is_file(), f"AGS-02, AGS-06: no home copy kept at {first}"
    run = service_run(cred.sb)
    cred.sb.env["RUN_ID"] = "0d1e2f"
    cred.ok(cred(config=mine.config, USER_SRC=str(src)))
    other = home_copy(cred.sb)
    assert (other / "notes/a.txt").is_file()
    ok(ask(cred.sb.home, "forget_run", {"run": run}, name=AGENT[1]), "forget_run")
    assert not first.exists(), f"AGS-05: {first} is still there"
    assert (other / "notes/a.txt").read_text() == "note a", "AGS-05: another run's copy went too"


def test_AGS_06_a_runs_home_copy_outlasts_its_close_and_the_daemons_restart_and_is_there_on_its_resume(cred, mine):
    """AGS-06: the run over and the agent service's daemon started again: the run resumed (its RUN_ID
    again), agent_home() answers the same copy, with what the first start put in it."""
    mine(HOME_OPS)
    src = user_source(cred.sb)
    cred.ok(cred(config=mine.config, USER_SRC=str(src)))
    assert cred.service is not None and cred.service.agent is not None, \
        f"SVC-02: no agent service's daemon in this checkout ({manifest_file(AGENT[0])})"
    cred.service.agent.kill()
    cred.service.agent.start()
    done = cred.ok(cred(config=mine.config, USER_SRC=str(src), ONLY_LOOK="1"))
    got = logged(done)
    assert answered(got, "home") == f"home/mine/{cred.sb.env['RUN_ID']}"
    assert got["note_before"] == "note a", f"AGS-06: the copy's files went: {got.get('kept_before')}"


AUTH_PLUGIN = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    if os.environ.get("GIVE_AUTH"):
        run.agent_auth_provide()
    log(what="plugin", spec=tried(lambda: run.agent_home_spec()))
'''

AUTH_AGENT = COMMON + '''
def register(api):
    api.on_home(home)
    api.on_start(lambda run: log(what="agent", provided=tried(lambda: run.agent_auth_provided())))

def home(run):
    got = tried(lambda: run.agent_home())
    if "ok" in got:
        run.pass_volume(got["ok"], "/home/node/.mine")
    log(what="home", home=got)
'''


def test_AGS_01_what_a_plugin_says_for_the_agent_and_the_agents_home_are_answered_within_the_run(cred, mine):
    """AGS-01: a plugin's agent_auth_provide is what the agent's agent_auth_provided answers in that
    run, and not in the next one; the agent's home as handed (its home copy, mounted) is what a plugin's
    agent_home_spec answers."""
    mine(AUTH_AGENT)
    cred.plugin("giver", AUTH_PLUGIN, priority=10)
    done = cred.ok(cred("giver", config=mine.config, GIVE_AUTH="1"))
    home = answered(logged(done, "home"), "home")
    assert logged(done, "agent")["provided"] == {"ok": True}, logged(done, "agent")
    spec = logged(done, "plugin")["spec"]
    assert "ok" in spec and any(home in e and "/home/node/.mine" in e for e in spec["ok"]), \
        f"AGS-01: the agent's home as handed is not what agent_home_spec answers: {spec}"
    cred.sb.env["RUN_ID"] = "0d1e2f"
    done = cred.ok(cred("giver", config=mine.config))
    assert logged(done, "agent")["provided"] == {"ok": False}, "AGS-01: another run's word was answered"


# --- AGS-08: the user's login file -------------------------------------------------------------------------

def login_file(agent_service, **keys) -> Path:
    """The user's login file with `keys`, in a run open on the service (as whose agent it is written)."""
    ok(open_run(up(agent_service).home, OPEN, {"HOME": str(agent_service.home), "RUN_ID": OPEN[:6]}, AGENT[1]), "open_run")
    file = agent_service.home / ".claude/.credentials.json"
    file.parent.mkdir()
    file.write_text(json.dumps(keys))
    file.chmod(0o600)
    return file


class Put(threading.Thread):
    """`agent_login_put` as the run's agent: `.said` its answer, None while there is none."""

    def __init__(self, home, **args):
        super().__init__(daemon=True)
        self.home, self.args, self.said = home, args, None
        self.start()

    def run(self):
        try:
            self.said = ask(self.home, "agent_login_put", self.args, f"agent:claude@{OPEN}", AGENT[1])
        except OSError as e:
            self.said = f"no answer: {e}"


def test_AGS_08_the_login_is_written_at_once_while_the_provider_holds_its_directorys_lock(agent_service):
    """AGS-08: the login file's directory locked (flock), as the provider that asks for the write holds it (AGS-13): the
    agent service writes all the same, waiting for no lock: the file replaced, its other keys kept."""
    file = login_file(agent_service, claudeAiOauth={"accessToken": "old"}, other={"a": 1})
    before = file.stat().st_ino
    fd = os.open(file.parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        put = Put(agent_service.home, path=str(file), key="claudeAiOauth", value={"accessToken": "new"})
        put.join(20)
        assert put.said is not None, "AGS-08: the agent service waits for the lock its caller holds"
        ok(put.said, "agent_login_put")
        assert json.loads(file.read_text()) == {"claudeAiOauth": {"accessToken": "new"}, "other": {"a": 1}}, file.read_text()
        assert file.stat().st_ino != before and stat.S_IMODE(file.stat().st_mode) == 0o600, "AGS-08: not replaced atomically"
        with pytest.raises(BlockingIOError):  # still its caller's: the service let go of nothing
            other = os.open(file.parent, os.O_RDONLY)
            try:
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(other)
    finally:
        os.close(fd)


def test_AGS_08_writes_at_the_same_moment_are_made_one_at_a_time_and_none_is_lost(agent_service):
    """AGS-08: twelve entries of the login file written at once, each keeping what the others wrote: all are there."""
    file = login_file(agent_service, claudeAiOauth={"accessToken": "kept"})
    puts = [Put(agent_service.home, path=str(file), key="mcpOAuth", entry=f"docs|{n}", value={"accessToken": f"t-{n}"}) for n in range(12)]
    for put in puts:
        put.join(40)
        ok(put.said, "agent_login_put")
    assert json.loads(file.read_text()) == {"claudeAiOauth": {"accessToken": "kept"},
                                            "mcpOAuth": {f"docs|{n}": {"accessToken": f"t-{n}"} for n in range(12)}}, file.read_text()
