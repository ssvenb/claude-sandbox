"""Acceptance tests of REQUIREMENTS.md › Services › The agent service (AGS-01, AGS-02, AGS-04..AGS-06, AGS-08, AGS-13), SECURITY.md's
AGS-10, and the service-wide requirements as they hold of the agent service (SVC-02, SVC-10, SVC-15,
SVC-27, SVC-31, SVC-36, SVC-37).

Its daemon started as its container starts it (src/services/agent/service.json's command, its directory
`agent`) and spoken to on its socket as any client would (acceptance/services.py); and a run end to
end (conftest.py's `cred`) whose agent (`mine`, conftest.py's) asks for the run's home copy through the
agent interface's helpers (`run.agent_home()`, `agent_home_put`,
`agent_home_remove`, `agent_home_prune`) and logs what each answered; the copy is then looked at where
AGS-02 puts it, `$HOME/.local/state/claude-sandbox/agent/homes/mine/<RUN_ID>`.

An agent's login is laid through the storage port before the service starts, as a sign-in left it, and looked at there (acceptance/entered.py). The lock of a refreshed login is
the stream op `login_lock`, its write `agent_login_put`, as acceptance/sign_ins.py pins them."""
import json
import os
import stat
import threading
import time
from pathlib import Path

import pytest

from acceptance import entered, real_docker, services
from acceptance.services import AGENT, SANDBOX, STATE, Processes, UsersExecutor, ask, close_run, holds, manifest_file, open_run
from acceptance.sign_ins import Lock, put_login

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

def test_SVC_15_AGS_01_hello_names_the_agent_service_whose_ops_answer_a_plugin_or_the_agent_of_a_run(agent_service):
    """SVC-15: hello names the service (agent) and the wire's version; AGS-01: each of its ops but the driver's (its
    runs, and what it asks of the agents themselves, AGS-11) and the job executors' is for a plugin or the agent of a run, or (an agent's login, AGS-08) an agent's code without one,
    never a run's container's."""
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
        assert set(op["callers"]) <= {"plugin", "agent", "poll"}, f"AGS-01: {name} callable by {op['callers']}"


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


def logged(done, what="home"):
    found = [e for e in done.log if e.get("what") == what]
    assert found, f"the agent's hook never ran:\n{done.said}"
    return found[-1]


def answered(got, what):
    assert "ok" in got[what], f"AGS-02..AGS-04: the agent service's helper ({what}) failed: {got[what]}"
    return got[what]["ok"]


def service_run(sb):
    return services.service_run(sb.env["RUN_ID"])


def test_AGS_02_AGS_04_the_agents_home_copy_is_made_put_into_removed_from_and_pruned(cred, mine):
    """AGS-02: run.agent_home() makes the run's copy, a volume of the runtime port, `home/mine/<RUN_ID>` (the same again), at
    agent/homes/mine/<RUN_ID> (0700, RTM-13), which the agent mounts with pass_volume (PLG-71); AGS-04: agent_home_put puts a file,
    agent_home_remove removes one (one never put: nothing changes), agent_home_prune keeps only the
    names it lists."""
    mine(HOME_OPS)
    done = cred.ok(cred(config=mine.config))
    got = logged(done)
    copy = home_copy(cred.sb)
    volume = f"home/mine/{cred.sb.env['RUN_ID']}"
    assert answered(got, "home") == volume, f"AGS-02: the home copy is {got['home']}, not the volume {volume}"
    assert answered(got, "again") == volume
    assert copy.is_dir() and stat.S_IMODE(copy.stat().st_mode) == 0o700, f"AGS-02: {copy}"
    assert f"{copy}:/home/node/.mine" in " ".join(done.seen.get("binds", [])), done.seen.get("binds")
    for what in ("put_old", "put", "put_drop", "put_b", "remove", "remove_none", "prune"):
        answered(got, what)
    assert (copy / "cfg/old.txt").read_text() == "old" and (copy / "notes/a.txt").read_text() == "note a", "AGS-04: agent_home_put"
    assert not (copy / "notes/b.txt").exists(), "AGS-04: agent_home_remove"
    assert not (copy / "drop.txt").exists(), "AGS-04: agent_home_prune kept a name it was not given"
    assert sorted(p.name for p in copy.iterdir()) == ["cfg", "notes"], sorted(p.name for p in copy.iterdir())


ESCAPES = COMMON + '''
def register(api):
    api.on_home(home)

def home(run):
    got = {"home": tried(lambda: run.agent_home()), "nothing": tried(lambda: run.agent_home_put("linked/note.txt", "x"))}
    outside = os.environ["OUTSIDE"]
    # as what runs in the container leaves it there: a link out of the copy
    os.symlink(outside, os.path.join(os.environ["HOME"], ".local/state/claude-sandbox/agent/homes/mine", run.env["RUN_ID"], "linked/out"))
    got["absolute"] = tried(lambda: run.agent_home_put(os.path.join(outside, "abs.txt"), "pwned"))
    got["dotdot"] = tried(lambda: run.agent_home_put("a/../../escaped.txt", "pwned"))
    got["through_put"] = tried(lambda: run.agent_home_put("linked/out/through.txt", "pwned"))
    got["through_remove"] = tried(lambda: run.agent_home_remove("linked/out/victim.txt"))
    got["replace_link"] = tried(lambda: run.agent_home_put("linked/out", "now a file"))
    log(what="home", **got)
'''


def test_AGS_10_a_path_absolute_with_dotdot_or_through_a_link_in_the_copy_is_refused_writing_nothing(cred, mine):
    """AGS-10 (SECURITY.md): agent_home_put and agent_home_remove given an absolute
    path, one with `..`, or one through a link inside the copy (a link out of it that the agent left
    there): each refused (bad_request), nothing written or removed outside the copy; the link itself,
    put over, is replaced by a file, never written through."""
    mine(ESCAPES)
    outside = cred.sb.tmp / "outside"
    outside.mkdir()
    (outside / "victim.txt").write_text("untouched")
    got = logged(cred.ok(cred(config=mine.config, OUTSIDE=str(outside))))
    answered(got, "home")
    copy = home_copy(cred.sb)
    for what in ("absolute", "dotdot", "through_put", "through_remove"):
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
    cred.ok(cred(config=mine.config))
    first = home_copy(cred.sb)
    assert (first / "notes/a.txt").is_file(), f"AGS-02, AGS-06: no home copy kept at {first}"
    run = service_run(cred.sb)
    cred.sb.env["RUN_ID"] = "0d1e2f"
    cred.ok(cred(config=mine.config))
    other = home_copy(cred.sb)
    assert (other / "notes/a.txt").is_file()
    ok(ask(cred.sb.home, "forget_run", {"run": run}, name=AGENT[1]), "forget_run")
    assert not first.exists(), f"AGS-05: {first} is still there"
    assert (other / "notes/a.txt").read_text() == "note a", "AGS-05: another run's copy went too"


def test_AGS_06_a_runs_home_copy_outlasts_its_close_and_the_daemons_restart_and_is_there_on_its_resume(cred, mine):
    """AGS-06: the run over and the agent service's daemon started again: the run resumed (its RUN_ID
    again), agent_home() answers the same copy, with what the first start put in it."""
    mine(HOME_OPS)
    cred.ok(cred(config=mine.config))
    assert cred.service is not None and cred.service.agent is not None, \
        f"SVC-02: no agent service's daemon in this checkout ({manifest_file(AGENT[0])})"
    cred.service.agent.kill()
    cred.service.agent.start()
    done = cred.ok(cred(config=mine.config, ONLY_LOOK="1"))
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


# --- AGS-08, AGS-13: an agent's login ---------------------------------------------------------------------------------

MINE, OTHERS = f"agent:an-agent@{OPEN}", "agent:an-agent@0d1e2f-5e6f7a8b"


@pytest.fixture
def opened(agent_service):
    """The agent service with the runs of MINE and of OTHERS open on it, and one of another agent: its home. It keeps the login `the-lapsed-login` of an-agent."""
    d = up(agent_service)
    d.stop()
    entered.keep_login(d.home, "an-agent", json.dumps({"oauth": "the-lapsed-login"}))
    d.start()
    for identity in (MINE, OTHERS, "agent:another@0c0c0c-5e6f7a8b"):
        run = identity.partition("@")[2]
        ok(open_run(d.home, run, {"HOME": str(d.home), "RUN_ID": run[:6]}, AGENT[1]), "open_run")
    return d.home


def login(home, agent="an-agent"):
    found = entered.login_of(home, agent)
    return None if found is None else found.decode()


def test_AGS_08_AGS_13_the_login_is_for_the_agents_own_code_alone(opened, agent_service):
    """AGS-08, AGS-13, SVC-27: `login_lock`, a stream, and `agent_login_put` name no path of the host's and are for an agent's code alone (of a run, or without one: its suggestions); no driver, no plugin, of a run or without one, though it has the agent's name, no container of a run
    and no executor is answered the login by them; and there is no op by which the agent's code has a file of the user's copied (AGS-03 is gone)."""
    ops = hello(agent_service)["ops"]
    for name in ("login_lock", "agent_login_put"):
        assert "agent" in ops[name]["callers"] and set(ops[name]["callers"]) <= {"agent", "poll"}, f"AGS-08: {name}: {ops[name]['callers']}"
    assert ops["login_lock"]["stream"] is True
    for who in ("driver", f"plugin:an-agent@{OPEN}", "plugin:an-agent", f"container@{OPEN}", f"sibling@{OPEN}", "executor", f"executor@{OPEN}"):
        said = ask(agent_service.home, "login_lock", {}, who, AGENT[1])
        error(said, "refused")
        assert not holds(json.dumps(said), "the-lapsed-login"), f"AGS-08: {who} is answered the login"
    assert "path" not in {**ops["login_lock"]["args"], **ops["agent_login_put"]["args"]}, f"AGS-08: {ops['login_lock']}, {ops['agent_login_put']}"
    assert "agent_home_copy" not in ops, "AGS-03 is gone: the agent's code has a path of the user's copied"
    assert "agent_files" not in ops["open_run"]["args"], f"USR-17 is gone: {ops['open_run']['args']}"


def test_AGS_13_one_provider_at_a_time_has_the_lock_and_the_next_the_login_as_it_is_then(opened):
    """AGS-13: the first of two runs' providers is answered with the login; the second waits as long as the first holds its stream, which goes on once it has written the refreshed login (AGS-08); it lets go: the second is
    answered with the refreshed login, and has the lock; it lets go: a third has it at once."""
    first = Lock(opened, MINE).got()
    assert json.loads(first.login) == {"oauth": "the-lapsed-login"}, f"AGS-13: not the login as it is: {first.first}"
    second = Lock(opened, OTHERS)
    time.sleep(1.5)
    assert second.first is None, "AGS-13: two providers have the lock at once"
    ok(put_login(opened, MINE, json.dumps({"oauth": "the-fresh-login"})), "AGS-08: agent_login_put")
    time.sleep(1)
    assert second.first is None, "AGS-13: the lock went with the write, before its stream ended"
    first.let_go()
    assert json.loads(second.got().login) == {"oauth": "the-fresh-login"}, f"AGS-13: not the login as it is now: {second.first}"
    second.let_go()
    Lock(opened, MINE).got(10).let_go()
    assert json.loads(login(opened)) == {"oauth": "the-fresh-login"}


def test_AGS_13_a_provider_that_went_while_it_waited_leaves_no_lock(opened):
    """AGS-13: a provider killed (its connection gone) as it waits took no lock: another that waits behind it has it once the first lets go."""
    first = Lock(opened, MINE).got()
    gone, waits = Lock(opened, OTHERS), Lock(opened, OTHERS)
    time.sleep(1)
    assert gone.first is None and waits.first is None
    gone.let_go()
    first.let_go()
    waits.got(15).let_go()


@pytest.mark.parametrize("ends", ["the-run-closes", "the-service-is-killed"])
def test_AGS_13_however_the_stream_ends_the_lock_goes(opened, agent_service, ends):
    """AGS-13: the run closes, or the agent service is killed, while a provider holds the lock: another run's provider has it within seconds."""
    Lock(opened, MINE).got()
    if ends == "the-run-closes":
        ok(close_run(opened, OPEN, AGENT[1]))
    else:
        agent_service.kill()
        agent_service.start()
    Lock(opened, OTHERS).got(15).let_go()


def test_AGS_08_AGS_13_the_login_is_replaced_in_one_step_by_whoever_has_its_lock_alone(opened):
    """AGS-08: under the lock its provider holds, the login is kept in one step: whoever reads what is kept meanwhile finds it whole; AGS-13: of a provider that
    does not hold the lock, while nobody or another run's does, nothing is kept."""
    before = login(opened)
    error(put_login(opened, MINE, json.dumps({"oauth": "without"})), "refused")
    lock = Lock(opened, MINE).got()
    error(put_login(opened, OTHERS, json.dumps({"oauth": "theirs"})), "refused")
    assert login(opened) == before, "AGS-08: written by a provider that does not hold the lock"
    torn, over = [], threading.Event()

    def read():
        while not over.is_set():
            try:
                json.loads(login(opened))
            except (OSError, ValueError, TypeError) as e:
                torn.append(repr(e))
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    for n in range(10):
        ok(put_login(opened, MINE, json.dumps({"oauth": f"new-{n}" * 2000})), "AGS-08: agent_login_put")
    over.set()
    reader.join(10)
    lock.let_go()
    assert not torn, f"AGS-08: a reader found the login torn or gone: {torn[:3]}"
    assert json.loads(login(opened)) == {"oauth": "new-9" * 2000}


def test_AGS_08_SET_52_each_agent_has_a_login_of_its_own_that_is_there_after_a_restart(opened, agent_service):
    """AGS-08, SET-52: one login for each agent, the same for every run: a provider of another agent's run is answered that there is none of its own, which it may keep; both are there once the service was started again; and their locks are apart."""
    mine, another = Lock(opened, MINE).got(), Lock(opened, "agent:another@0c0c0c-5e6f7a8b").got()
    assert another.login is None, f"AGS-08: another agent is answered {another.login!r}"
    ok(put_login(opened, "agent:another@0c0c0c-5e6f7a8b", "of-another"), "AGS-08")
    for lock in (mine, another):
        lock.let_go()
    agent_service.kill()
    agent_service.start()
    for identity, wanted in ((MINE, '{"oauth": "the-lapsed-login"}'), (OTHERS, '{"oauth": "the-lapsed-login"}'), ("agent:another@0c0c0c-5e6f7a8b", "of-another")):
        lock = Lock(opened, identity).got()
        assert lock.login == wanted, f"AGS-08: {identity}: {lock.login!r}"
        lock.let_go()


def test_AGS_08_the_login_is_on_no_command_line_in_no_environment_and_in_no_log_or_error(opened, agent_service):
    """AGS-08, SEC-91: a login read under the lock and one kept, with debug lines on: no process's command line or environment has either, nor what the service says or an error."""
    agent_service.start(CLAUDE_SANDBOX_LOG="debug")
    new = f"secret-{os.urandom(12).hex()}"
    with Processes() as seen:
        refused = json.dumps(put_login(opened, MINE, json.dumps({"oauth": new})))
        lock = Lock(opened, MINE).got()
        ok(put_login(opened, MINE, json.dumps({"oauth": new})))
        lock.let_go()
    everywhere = "\n".join([*seen.lines, *seen.environs, agent_service.said(), refused])
    for secret in ("the-lapsed-login", new):
        assert not holds(everywhere, secret), "AGS-08: a login is on a command line, in an environment, a log or an error"


# --- AGS-05, SBX-47: a run deleted for good, whose home copy another user of a container wrote in ------------------------------------------

@pytest.fixture
def rooted(agent_service, sandbox_on_docker):
    """A run's home copy in which its container's root wrote, on a real Docker: `(home, the copy's directory)`; what is left after the test is removed."""
    real_docker.needed()
    image, home = real_docker.image(), up(agent_service).home
    ok(open_run(home, OPEN, {"HOME": str(home), "RUN_ID": OPEN[:6]}, AGENT[1]), "open_run")
    ok(ask(home, "agent_home", {}, MINE, AGENT[1]), "AGS-02")
    ok(ask(home, "agent_home_put", {"path": "mine.json", "data": "{}"}, MINE, AGENT[1]))
    copy = home / STATE / "agent/homes/an-agent" / OPEN[:6]

    def as_root(script):
        real_docker.docker("run", "--rm", "--user", "0", "--network", "none", "--volume", f"{copy.parent}:/v", "--entrypoint", "sh", image, "-c", script)
    as_root(f"mkdir -p /v/{OPEN[:6]}/of-root/deep && echo x >/v/{OPEN[:6]}/of-root/deep/f && chmod 700 /v/{OPEN[:6]}/of-root")
    ok(close_run(home, OPEN, AGENT[1]))
    yield home, copy
    if copy.exists():
        as_root(f"rm -rf /v/{OPEN[:6]}")


def test_AGS_05_SBX_47_what_a_containers_root_wrote_is_left_to_the_sandbox_service_which_removes_it(rooted, agent_service, tmp_path):
    """AGS-05, SBX-47: the driver tells the agent service that the run is deleted for good: it removes what of the home copy is its own to remove, starts no container for the rest (it has no broker in its container, SEC-111), and says nothing of it as a failure of
    its own; told next, the sandbox service removes what is left, whoever wrote it, and the copy is gone."""
    home, copy = rooted
    own = tmp_path / "bin"
    own.mkdir()
    (own / "docker").write_text(f"#!/bin/sh\necho \"$*\" >>{tmp_path}/asked\nexit 1\n")
    (own / "docker").chmod(0o755)
    agent_service.stop()
    agent_service.start(PATH=f"{own}:{os.environ['PATH']}")
    with UsersExecutorOf(home):
        said = ask(home, "forget_run", {"run": OPEN}, name=AGENT[1])
    assert "ok" in said, f"AGS-05: what it leaves to the sandbox service is told as its failure: {said}"
    assert not (copy / "mine.json").exists(), "AGS-05: what the service wrote itself is left"
    assert not (tmp_path / "asked").exists(), f"AGS-05: the agent service asked Docker: {(tmp_path / 'asked').read_text()}"
    assert (copy / "of-root").exists(), "AGS-05: the agent service had what another user wrote removed itself"
    ok(ask(home, "forget_run", {"run": OPEN}, name=SANDBOX[1]), "SBX-47")
    assert not copy.exists(), f"SBX-47: left: {sorted(copy.iterdir())}"
    ok(ask(home, "forget_run", {"run": OPEN}, name=SANDBOX[1]), "SBX-47: a second time")


def test_SBX_47_what_cannot_be_removed_is_failed_naming_the_directory_and_removed_another_time(rooted, sandbox_on_docker, tmp_path):
    """SBX-47: something of the home copy stays (Docker does not answer): the sandbox service answers `failed`, naming the directory; asked again once it can, it removes it.
    Which `docker` it finds is its own process's PATH's, as its container gives it one (SVC-07)."""
    home, copy = rooted
    own = tmp_path / "bin"
    own.mkdir()
    (own / "docker").write_text("#!/bin/sh\necho 'Cannot connect to the Docker daemon' >&2\nexit 1\n")
    (own / "docker").chmod(0o755)
    path = sandbox_on_docker.env["PATH"]

    def again_with(path: str, answers: bool) -> None:
        sandbox_on_docker.stop()
        sandbox_on_docker.start(PATH=path)
        assert ok(ask(home, "runtime_ready", {}, name=SANDBOX[1]), "the check itself") is answers, f"the check itself: whether Docker answers the service is not {answers}"
    again_with(f"{own}:{path}", False)
    err = error(ask(home, "forget_run", {"run": OPEN}, name=SANDBOX[1]), "failed")
    assert str(copy) in err["message"], f"SBX-47: {err}"
    assert (copy / "of-root").exists()
    again_with(path, True)
    ok(ask(home, "forget_run", {"run": OPEN}, name=SANDBOX[1]), "SBX-47")
    assert not copy.exists()


def test_SBX_47_another_runs_home_copy_stays(rooted):
    """SBX-47: a run deleted for good takes its own home copy along and no other's, whatever id is named."""
    home, copy = rooted
    for run in ("0d1e2f-5e6f7a8b", f"{OPEN[:5]}0-{OPEN[7:]}"):
        ok(ask(home, "forget_run", {"run": run}, name=SANDBOX[1]), "SBX-47")
    assert (copy / "of-root").exists(), "SBX-47: another run's home copy was removed"


class UsersExecutorOf:
    """The stack's executor, the real one, for as long as this lasts: the agents' forget-run hooks are its jobs (AGS-12)."""

    def __init__(self, home):
        self.ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)})

    def __enter__(self):
        return self.ex.start()

    def __exit__(self, *_):
        self.ex.stop()
