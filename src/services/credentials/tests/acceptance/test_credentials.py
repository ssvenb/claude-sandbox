"""Acceptance tests of REQUIREMENTS.md › Services › The credentials service (CRED-01..CRED-13), the
service interface's runs and jobs seen through it (SVC-34..SVC-46), PLG-21 and PLG-52, and SECURITY.md's
SVC-32, SVC-43 and CRED-15's run side: a run end to end (as a session starts it) of a checkout of the
test's own, whose plugins put, remove and declare credentials and provide and ask for tokens; the
container stood in for reads /run/credentials as a container would (conftest.py's `cred`)."""
import hashlib
import json
import os
import signal
import time
from pathlib import Path

import pytest

from acceptance.checkout import BASE
from acceptance.services import STATE, Daemon, alive, ask, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

# What every plugin of these tests has: log(what) appends a JSON line to $LOG, with its process's
# pid, parent, session and the time; failed(e) is a client error's kind and message (SVC-48).
COMMON = '''
import json, os, sys, time

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps({"pid": os.getpid(), "ppid": os.getppid(), "sid": os.getsid(0), "time": time.time(),
                            **what}) + "\\n")

def failed(e):
    return {"kind": getattr(e, "kind", None), "message": getattr(e, "message", None), "text": str(e),
            "type": type(e).__name__}

def job_identity():
    """The job's token as it was handed (SVC-32, SVC-45): its identity, and whether its command line holds it."""
    tok = os.environ.get("SANDBOX_SERVICE_TOKEN", "")
    cmdline = open("/proc/self/cmdline", "rb").read().decode(errors="replace")
    return {"token": tok, "identity": tok.rsplit(".", 1)[0] if tok else None,
            "token_on_command_line": bool(tok) and tok.rsplit(".", 1)[-1] in cmdline}
'''


def entries(done, what):
    return [e for e in done.log if e.get("what") == what]


def credentials_dir(home) -> Path:
    return Path(home) / STATE / "credentials"


# --- CRED-01, CRED-02, CRED-03, CRED-10, SVC-40, SVC-35 -----------------------------------------------

KEEPER = COMMON + '''
import glob

def register(api):
    api.on_start(start)

def start(run):
    run.put_credential("alpha", "a-1")
    run.put_credential("beta", "b-1")
    run.remove_credential("beta")
    run.put_credential("gamma", "g-1")
    run.put_credential("gamma", "g-2")
    found = glob.glob(os.path.join(os.environ["HOME"], ".local/state/claude-sandbox/credentials/**/gamma"), recursive=True)
    log(what="after put", found=[open(f).read() for f in found])
    try:
        run.remove_credential("never-put")
        log(what="removed none", ok=True)
    except Exception as e:
        log(what="removed none", ok=False, **failed(e))
'''


def test_CRED_01_CRED_02_CRED_03_SVC_40_SVC_13_a_runs_put_credentials_are_its_files_in_run_credentials(cred):
    """CRED-01, SVC-40 (SVC-13: and no more of the service's than that): the run's own directory in the credentials service's (0700), mounted read-only at
    /run/credentials; CRED-02: each put credential a file of its name holding its data (0600), a second
    put replacing the first, in place once put answers; CRED-03: a removed one gone, removing one never
    put no failure."""
    cred.plugin("keeper", KEEPER)
    done = cred.ok(cred("keeper"))
    seen = done.seen
    assert seen.get("source"), f"no /run/credentials in the container: {seen}"
    source = Path(seen["source"])
    own = credentials_dir(cred.sb.home)
    assert own in source.parents, f"CRED-01: /run/credentials is {source}, not a directory of the run's in {own}"
    assert seen["ro"], "SVC-40: /run/credentials is not mounted read-only"
    for b in seen["binds"]:  # SVC-13: never the service's directory, nor what holds it (its key, the tokens)
        bound = Path(b.split(":")[0])
        assert bound != own and bound not in own.parents, f"SVC-13: {b} is mounted"
    assert seen["mode"] == oct(0o700) and seen["owner"] == os.getuid(), seen
    assert {n: f["text"] for n, f in seen["files"].items()} == {"alpha": "a-1", "gamma": "g-2"}, seen["files"]
    assert {f["mode"] for f in seen["files"].values()} == {oct(0o600)}, f"CRED-02: not mode 0600: {seen['files']}"
    [after] = entries(done, "after put")
    assert after["found"] == ["g-2"], f"CRED-02: put answered before its file was in place: {after}"
    [none] = entries(done, "removed none")
    assert none["ok"], f"CRED-03: removing a credential never put failed: {none}"


def test_CRED_10_SVC_35_a_closed_runs_credentials_directory_is_removed(cred):
    """CRED-10, SVC-35: once the run is over, its credentials directory is gone."""
    cred.plugin("keeper", KEEPER)
    done = cred.ok(cred("keeper"))
    assert done.seen.get("source"), done.seen
    assert until(lambda: not Path(done.seen["source"]).exists(), 15), \
        f"CRED-10: {done.seen['source']} is still there after the run"


# --- CRED-04, SVC-48 -------------------------------------------------------------------------------

BAD = [("", "x", "name"), ("a" * 65, "x", "name"), (".hidden", "x", "name"), ("-dash", "x", "name"),
       ("a/b", "x", "name"), ("a b", "x", "name"), ("ümlaut", "x", "name"), ("..", "x", "name"),
       ("fine", "x" * (64 * 1024 + 1), "data")]
GOOD = [("a" * 64, "x"), ("A_b.c-1", "x"), ("big", "x" * (64 * 1024))]

NAMER = COMMON + '''
BAD, GOOD = %s, %s

def register(api):
    api.on_start(start)

def start(run):
    for name, data, which in BAD:
        try:
            run.put_credential(name, data)
            log(what="put", name=name, which=which, ok=True)
        except Exception as e:
            log(what="put", name=name, which=which, ok=False, **failed(e))
        if which == "name":
            try:
                run.remove_credential(name)
                log(what="remove", name=name, which=which, ok=True)
            except Exception as e:
                log(what="remove", name=name, which=which, ok=False, **failed(e))
    for name, data in GOOD:
        run.put_credential(name, data)
''' % (repr(BAD), repr(GOOD))


def test_CRED_04_SVC_48_a_bad_name_or_data_is_refused_as_a_bad_request_naming_which(cred):
    """CRED-04: a name not of 1 to 64 letters, digits, _ . -, or starting with . or -, or data over
    64 KiB: refused bad_request, naming which; SVC-48: the hook's helper raises an error carrying the
    kind and the message. At the limits (64 characters, 64 KiB) they are taken."""
    cred.plugin("namer", NAMER)
    done = cred.ok(cred("namer"))
    tried = entries(done, "put") + entries(done, "remove")
    assert len(tried) == len(BAD) + sum(1 for b in BAD if b[2] == "name"), tried
    for t in tried:
        assert not t["ok"], f"CRED-04: {t['what']} of {t['name'][:20]!r} was taken"
        assert t["kind"] == "bad_request" and isinstance(t["message"], str), f"SVC-48: {t}"
        assert t["which"] in t["message"].lower(), f"CRED-04: the refusal does not name the {t['which']}: {t}"
    assert {n: len(f["text"]) for n, f in done.seen["files"].items()} == {n: len(d) for n, d in GOOD}


# --- CRED-05 ---------------------------------------------------------------------------------------

FIRST = COMMON + '''
def register(api):
    api.on_start(lambda run: run.put_credential("shared", "first's"))
    api.credential("ticket", 3600, lambda run: "t-1")
'''

SECOND = COMMON + '''
def register(api):
    api.on_start(start)

def start(run):
    for what, call in (("put shared", lambda: run.put_credential("shared", "second's")),
                       ("remove shared", lambda: run.remove_credential("shared")),
                       ("put ticket", lambda: run.put_credential("ticket", "second's")),
                       ("remove ticket", lambda: run.remove_credential("ticket"))):
        try:
            call()
            log(what=what, ok=True)
        except Exception as e:
            log(what=what, ok=False, **failed(e))
'''


def test_CRED_05_a_credential_another_plugin_put_or_declared_is_refused_as_a_conflict_naming_it(cred):
    """CRED-05: plugin `second` puts and removes `first`'s credentials (one put, one declared timed):
    each refused, conflict, naming `first`; `first`'s stay as they were."""
    cred.plugin("first", FIRST, priority=10)
    cred.plugin("second", SECOND, priority=20)
    done = cred.ok(cred("first", "second"))
    for what in ("put shared", "remove shared", "put ticket", "remove ticket"):
        [t] = entries(done, what)
        assert not t["ok"] and t["kind"] == "conflict", f"CRED-05: {what}: {t}"
        assert "first" in t["message"], f"CRED-05: {what}: the refusal does not name its owner: {t}"
    files = {n: f["text"] for n, f in done.seen["files"].items()}
    assert files.get("shared") == "first's" and files.get("ticket") == "t-1", files


# --- PLG-21 ----------------------------------------------------------------------------------------

HELPERS = ("pass_env", "pass_value", "pass_volume", "pass_files", "pass_feature", "pass_build_arg", "pass_data_dir", "plugin_volume", "start_process", "sibling_pass",
           "plugin_siblings", "plugin_spec", "workspace_mirror", "runtime", "register_container", "put_credential",
           "remove_credential", "credential_proxy_serve", "delegation_serve", "agent_auth_provide",
           "plugin_config", "die")

LOOKER = COMMON + '''
def register(api):
    api.on_start(lambda run: log(what="helpers", has=sorted(n for n in dir(run) if not n.startswith("_"))))
'''


# What there was before the credentials service, the runtime port, and part 4.4 of stage 4.
GONE = {"register_credential", "credentials_dir", "sandbox_docker", "pass_socket", "pass_mount", "pass_port"}


def test_PLG_21_SBX_08_a_hook_has_the_helpers_and_none_for_a_path_a_port_or_a_credential_of_the_hosts(cred):
    """PLG-21, SBX-08: the host stage's helpers, put_credential, remove_credential, runtime and register_container
    among them; no pass_mount and no pass_port, no register_credential and no credentials_dir, and no sandbox_docker (what runtime
    replaces) and no pass_socket (what start_process does)."""
    cred.plugin("looker", LOOKER)
    done = cred.ok(cred("looker"))
    [seen] = entries(done, "helpers")
    assert set(HELPERS) <= set(seen["has"]), f"PLG-21: missing {sorted(set(HELPERS) - set(seen['has']))}"
    assert not GONE & set(seen["has"]), f"PLG-21: still there: {sorted(GONE & set(seen['has']))}"


AGENTS = COMMON + '''
def register(api):
    api.on_home(lambda run: looked(run, "home"))
    api.on_start(lambda run: looked(run, "start"))

def looked(run, hook):
    said = {}
    for name, call in {"plugin_volume": lambda: run.plugin_volume("data"), "agent_auth_provide": lambda: run.agent_auth_provide()}.items():
        try:
            call()
        except Exception as e:
            said[name] = [getattr(e, "kind", type(e).__name__), str(e)]
    log(what="helpers", hook=hook, has=sorted(n for n in dir(run) if not n.startswith("_")), refused=said)
'''


def test_AGT_77_SBX_08_the_agents_hooks_have_a_plugins_helpers_and_are_refused_those_that_are_a_plugins_alone(cred, mine):
    """AGT-77, SBX-08: the agent's home hook and its host hook have the `run` of a plugin's host hooks, each helper of PLG-21's, and agent_auth_provided; no pass_mount and no pass_port; plugin_volume and
    agent_auth_provide, a plugin's alone, are refused them, with the kind `refused` (delegation_serve, whose service runs in no such test: the next one)."""
    mine(AGENTS)
    done = cred.ok(cred(config=mine.config))
    seen = {e["hook"]: e for e in entries(done, "helpers")}
    assert set(seen) == {"home", "start"}, seen
    for hook, its in seen.items():
        assert {*HELPERS, "agent_auth_provided"} <= set(its["has"]), f"AGT-77: {hook}: missing {sorted({*HELPERS, 'agent_auth_provided'} - set(its['has']))}"
        assert not GONE & set(its["has"]), f"AGT-77: {hook}: still there: {sorted(GONE & set(its['has']))}"
        assert {n: kind for n, (kind, _) in its["refused"].items()} == dict.fromkeys(("plugin_volume", "agent_auth_provide"), "refused"), f"AGT-77: {hook}: {its['refused']}"


def test_AGT_77_SVC_27_the_delegation_service_refuses_a_runs_agent_delegation_serve(home):
    """AGT-77, SVC-27: `delegation_serve`, which run.delegation_serve() asks for, is a plugin's and the driver's: the delegation service refuses it to a run's agent, naming the caller and the op."""
    who = "agent:mine@0a1b2c-1a2b3c4d"
    d = Daemon(home, name="delegation", folder="delegation").start()
    try:
        with d.wire() as w:
            callers = w.call("hello")["ok"]["ops"]["delegation_serve"]["callers"]
        assert "plugin" in callers and "agent" not in callers, f"AGT-77: {callers}"
        said = ask(home, "delegation_serve", {}, who, "delegation")
    finally:
        d.stop()
    assert said.get("error", {}).get("kind") == "refused" and who in said["error"]["message"] and "delegation_serve" in said["error"]["message"], f"AGT-77: {said}"


# --- PLG-52, CRED-06, SVC-41, SVC-44, SVC-45, SVC-32, TOK-09 -------------------------------------------

MINTER = COMMON + '''
def register(api):
    api.on_start(lambda run: log(what="hook"))
    api.credential("minted", 60, mint)

def mint(run):
    log(what="mint", env_var=os.environ.get("RUN_VAR"), run_env_var=run.env.get("RUN_VAR"),
        daemon_only=os.environ.get("DAEMON_ONLY"), **job_identity())
    return "m-" + run.env["RUN_VAR"]
'''


def test_PLG_52_CRED_06_a_declared_credential_is_minted_by_a_job_of_the_service_after_the_host_stages(cred):
    """PLG-52, CRED-06: api.credential(name, interval, mint) in register(api): mint(run) is run for the
    run, its answer the file `minted` in /run/credentials, first after every host stage and before the
    image is built (TOK-09); SVC-41: as a job, a process of its own (not the run's hooks' process, not
    its child) in a session of its own."""
    cred.plugin("minter", MINTER)
    done = cred.ok(cred("minter", RUN_VAR="xyz"))
    assert done.seen["files"].get("minted", {}).get("text") == "m-xyz", done.seen
    assert done.seen["files"]["minted"]["mode"] == oct(0o600), f"CRED-02: a minted credential not mode 0600: {done.seen['files']}"
    [hook] = entries(done, "hook")
    mints = entries(done, "mint")
    assert mints, "CRED-06: the credential was never minted"
    first = mints[0]
    assert first["pid"] != hook["pid"] and first["ppid"] != hook["pid"], f"SVC-41: the mint ran in the run's process: {first}"
    assert first["sid"] == first["pid"], f"SVC-41: the mint job is not in a session of its own: {first}"
    assert hook["time"] < first["time"] < done.built, "TOK-09: not minted between the host stages and the build"


def service_run(sb):
    """The run's id on the services (SVC-45's `<run>`): its RUN_ID, `-` and the first 8 hex digits of
    the SHA-256 of what else makes it the run (INST-01): here, without --project or --group, the
    directory it was started in."""
    key = os.path.realpath(sb.cwd)
    return f"{sb.env['RUN_ID']}-{hashlib.sha256(key.encode()).hexdigest()[:8]}"

def test_SVC_44_SVC_45_SVC_32_a_mint_job_has_the_runs_environment_and_its_callers_token_in_it(cred):
    """SVC-44: the run's environment (the starter's RUN_VAR), not the daemon's own (DAEMON_ONLY);
    SVC-45: SANDBOX_SERVICE_TOKEN is `plugin:minter@<run>`'s token under the service key; SVC-32: in its
    environment, not on its command line."""
    if cred.service is not None:
        cred.service.extra["DAEMON_ONLY"] = "the daemon's"
    cred.plugin("minter", MINTER)
    done = cred.ok(cred("minter", RUN_VAR="xyz"))
    mints = entries(done, "mint")
    assert mints, "the credential was never minted"
    first = mints[0]
    assert first["env_var"] == "xyz" and first["run_env_var"] == "xyz", first
    assert first["daemon_only"] is None, f"SVC-44: the mint job has the daemon's own environment: {first}"
    assert first["identity"] == f"plugin:minter@{service_run(cred.sb)}", first
    assert first["token"] == token(cred.sb.home, first["identity"]), "SVC-45: the job's token is not valid"
    assert not first["token_on_command_line"], "SVC-32: the token is on the job's command line"


# --- CRED-07 ---------------------------------------------------------------------------------------

DECLARER = '''
def register(api):
    api.credential(%s)
'''


@pytest.mark.parametrize("declared", [
    '"wrong", 59, lambda run: "x"', '"wrong", 86401, lambda run: "x"', '"wrong", 60.5, lambda run: "x"',
    '"wrong", "60", lambda run: "x"', '"wrong", 60, lambda run: "x", timeout=0',
    '"wrong", 60, lambda run: "x", timeout=121', '".wrong", 60, lambda run: "x"', '"wr/ong", 60, lambda run: "x"',
], ids=["interval-59", "interval-86401", "interval-fraction", "interval-text", "timeout-0", "timeout-121",
        "name-dot", "name-slash"])
def test_CRED_07_a_timed_credential_out_of_bounds_stops_the_run_naming_the_plugin_and_the_credential(cred, declared):
    """CRED-07, PLG-16: register(api) raises, and the run stops naming the plugin and the credential."""
    cred.plugin("declarer", DECLARER % declared)
    done = cred("declarer")
    assert done.returncode != 0 and not done.created, f"CRED-07: the run went on:\n{done.said}"
    assert "declarer" in done.said and "wr" in done.said and ("wrong" in done.said or "wr/ong" in done.said), done.said


BOUNDS = '''
def register(api):
    api.credential("high", 86400, lambda run: "h", timeout=120)
    api.credential("plain", 600, lambda run: "p")
'''
LOWEST = '''
def register(api):
    api.credential("low", 60, lambda run: "l", timeout=1)
'''


def test_CRED_07_a_timed_credential_at_its_bounds_is_taken(cred):
    """CRED-07: interval 60 and 86400, timeout 1 and 120 (and none: 30) are taken. A slow machine may take longer than 1 s to start
    the lowest one's job at all: it was taken all the same where the run stops for that second (CRED-09), and for nothing else."""
    cred.plugin("declarer", BOUNDS)
    done = cred.ok(cred("declarer"))
    assert {n: f["text"] for n, f in done.seen["files"].items()} == {"high": "h", "plain": "p"}, done.seen
    cred.plugin("lowest", LOWEST)
    done = cred("lowest")
    if "'low': the job ran longer than 1 s, and was killed" not in done.said:
        assert {n: f["text"] for n, f in cred.ok(done).seen["files"].items()} == {"low": "l"}, done.seen


# --- CRED-08 ---------------------------------------------------------------------------------------

TWIN = COMMON + '''
def register(api):
    api.on_start(lambda run: log(what="hook"))
    api.credential("same", 600, lambda run: "x")
'''


def test_CRED_08_two_plugins_declaring_one_credential_stop_the_run_naming_both_before_any_host_stage(cred):
    """CRED-08."""
    cred.plugin("twin-a", TWIN, priority=10)
    cred.plugin("twin-b", TWIN, priority=20)
    done = cred("twin-a", "twin-b")
    assert done.returncode != 0 and not done.created, f"CRED-08: the run went on:\n{done.said}"
    assert "twin-a" in done.said and "twin-b" in done.said and "same" in done.said, done.said
    assert entries(done, "hook") == [], "CRED-08: a host stage ran"


# --- CRED-09, SVC-42, SVC-46, SVC-43 (a first mint that fails: TOK-11) ---------------------------------

SLOW = COMMON + '''
import subprocess

def register(api):
    api.credential("slow", 60, mint, timeout=6)  # time enough for a slow machine to start it

def mint(run):
    child = subprocess.Popen(["sleep", "300"])
    log(what="mint", child=child.pid)
    time.sleep(300)
    return "never"
'''


def test_CRED_09_SVC_42_a_mint_past_its_timeout_is_killed_with_what_it_started_and_the_run_stops(cred):
    """CRED-09, SVC-42: a first mint past its timeout (6 s): killed, and every process it started; the
    run stops before its image is built (TOK-11)."""
    cred.plugin("slow", SLOW)
    began = time.monotonic()
    done = cred("slow")
    took = time.monotonic() - began
    assert done.returncode != 0 and not done.created and done.built is None, f"CRED-09: the run went on:\n{done.said}"
    [mint] = entries(done, "mint") or [None]
    assert mint is not None, f"the mint never ran:\n{done.said}"
    assert until(lambda: not alive(mint["pid"]) and not alive(mint["child"]), 10), \
        f"SVC-42: the mint ({mint['pid']}) or its child ({mint['child']}) still runs"
    assert took < 90, f"the run took {took:.0f} s to stop on a 6 s timeout"


FAILING = COMMON + '''
def register(api):
    api.credential("failing", 60, mint)

def mint(run):
    sys.stderr.write("the vault is sealed\\nsecond line of it\\n")
    sys.stderr.flush()
    os._exit(int(os.environ["MINT_EXIT"]))
'''


@pytest.mark.parametrize("status", ["3", "0"], ids=["exit-3", "no-answer"])
def test_SVC_46_a_mint_that_exits_non_zero_or_answers_nothing_fails_with_its_first_line_of_stderr(cred, status):
    """SVC-46: a job exiting 3, or 0 having printed no answer: failed, with the first line it wrote to
    its standard error; the first mint's failure stops the run with it (TOK-11)."""
    cred.plugin("failing", FAILING)
    done = cred("failing", MINT_EXIT=status)
    assert done.returncode != 0 and not done.created, f"the run went on:\n{done.said}"
    assert "the vault is sealed" in done.said, done.said


FLOOD = COMMON + '''
def register(api):
    api.credential("flood", 60, mint, timeout=60)

def mint(run):
    log(what="mint")
    chunk = "x" * (1024 * 1024)
    for _ in range(80):
        sys.stderr.write(chunk)
    sys.stderr.flush()
    time.sleep(120)
    return "never"
'''


def test_SVC_43_a_job_writing_more_than_64_MiB_to_its_stderr_is_killed(cred):
    """SVC-43 (SECURITY.md): a mint writing 80 MiB to its standard error: killed (well before its
    60 s timeout), and the call answered too_large: the first mint failed, the run stops."""
    cred.plugin("flood", FLOOD)
    began = time.monotonic()
    done = cred("flood")
    took = time.monotonic() - began
    assert done.returncode != 0 and not done.created, f"SVC-43: the run went on:\n{done.said[-2000:]}"
    [mint] = entries(done, "mint") or [None]
    assert mint is not None and not alive(mint["pid"]), mint
    assert took < 55, f"SVC-43: the flood was not cut short ({took:.0f} s: the timeout's)"
    assert len(done.said) < 8 * 1024 * 1024, "the job's flood reached the run's terminal"


# --- SVC-34, SVC-37: a run whose process ends, a daemon that starts again ------------------------------

HOLDER = COMMON + '''
def register(api):
    api.on_start(lambda run: (run.put_credential("held", "h-1"), log(what="hook")))
'''


def held(cred, **env):
    """A run of HOLDER whose container lasts until `hold` is touched: (proc, hold, source)."""
    hold = cred.sb.tmp / "hold"
    cred.plugin("holder", HOLDER)
    proc = cred("holder", popen=True, HOLD=str(hold), **env)
    up = cred.sb.tmp / "up"
    if not until(up.exists, 90, 0.2):
        proc.kill()
        out, err = proc.communicate(timeout=30)
        raise AssertionError(f"the run never started its container:\n{out}\n{err}")
    seen = json.loads((cred.sb.tmp / "seen.json").read_text())
    assert seen.get("source") and "held" in seen.get("files", {}), seen
    return proc, hold, Path(seen["source"])


def end(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.communicate(timeout=30)


def test_SVC_34_a_runs_state_goes_within_10_s_of_its_process_ending(cred):
    """SVC-34, CRED-10: the run's process killed (SIGKILL: no close_run): its credentials directory is
    gone within 10 s (and what a slow machine takes to look)."""
    proc, hold, source = held(cred)
    try:
        end(proc)
        assert until(lambda: not source.exists(), 25), f"SVC-34: {source} still there 25 s after its run ended"
    finally:
        hold.touch()


def test_SVC_37_a_daemon_started_again_takes_back_a_run_whose_process_runs(cred):
    """SVC-37: the daemon killed and started again while the run lasts: the run's credentials are as
    they were; once the run is over, the restarted daemon closes it (its directory gone)."""
    assert cred.service is not None and cred.service.daemon is not None, \
        "SVC-02: no credentials service's daemon in this checkout (src/services/credentials/service.json)"
    proc, hold, source = held(cred)
    try:
        daemon = cred.service.daemon
        daemon.kill()
        daemon.start()
        time.sleep(12)  # past SVC-34's 10 s: a run taken hold of again is not closed as lost
        assert (source / "held").read_text() == "h-1", f"SVC-37: the run's credentials went with the daemon: {source}"
        hold.touch()
        proc.communicate(timeout=60)
        assert proc.returncode == 0
        assert until(lambda: not source.exists(), 15), f"SVC-37: {source} is still there after its run"
    finally:
        hold.touch()
        end(proc)


def test_SVC_37_a_daemon_started_again_closes_a_run_whose_process_ended_meanwhile(cred):
    """SVC-37, SVC-35: the daemon down while the run's process ends: started again, it closes the run once nothing has
    held it for 90 s, and no sooner: the run may reach it only once the sandbox service has connected it (NET-06)."""
    assert cred.service is not None and cred.service.daemon is not None, \
        "SVC-02: no credentials service's daemon in this checkout (src/services/credentials/service.json)"
    proc, hold, source = held(cred)
    try:
        daemon = cred.service.daemon
        daemon.kill()
        end(proc)
        before = time.monotonic()
        daemon.start()
        assert until(lambda: not source.exists(), 150, 0.5), f"SVC-37: {source} is still there"
        assert time.monotonic() - before >= 89.9, f"SVC-37: closed {time.monotonic() - before:.1f} s after the start"
    finally:
        hold.touch()


# --- CRED-11: token providers as jobs ----------------------------------------------------------------

VAULT = COMMON + '''
def register(api):
    api.provide_token("widget-key", mint)

def mint(request):
    log(what="provider", **job_identity())
    if os.environ.get("VAULT_SLEEPS"):
        time.sleep(int(os.environ["VAULT_SLEEPS"]))
    return "wk-1"
'''

ASKER = COMMON + '''
def register(api):
    api.on_start(start)
    api.source("asked", 60, asked)

def start(run):
    began = time.time()
    try:
        log(what="asked", token=run.token("widget-key"), took=time.time() - began)
    except Exception as e:
        log(what="asked", token=None, took=time.time() - began, **failed(e))

def asked(view):
    try:
        got = view.token("widget-key")
    except Exception as e:
        got = "failed: " + str(e)
    return {"notes": ["asked " + json.dumps(got)]}
'''


def test_CRED_11_SVC_41_a_runs_token_is_minted_by_the_provider_as_a_job_of_its_own(cred):
    """CRED-11: a run's plugin asks for a token another provides: the provider's mint runs as a job
    (a process of its own, in a session of its own) as `plugin:vault@<run>`, and its token is the answer."""
    cred.plugin("vault", VAULT, priority=10)
    cred.plugin("asker", ASKER, priority=20)
    done = cred.ok(cred("vault", "asker"))
    [asked] = entries(done, "asked")
    assert asked["token"] == "wk-1", asked
    providers = entries(done, "provider")
    assert providers, "the provider never minted"
    p = providers[0]
    assert p["pid"] != asked["pid"] and p["ppid"] != asked["pid"] and p["sid"] == p["pid"], \
        f"CRED-11: the provider's mint is no job of its own: {p} (the asking hook's: {asked['pid']})"
    assert p["identity"] == f"plugin:vault@{service_run(cred.sb)}", p
    assert p["token"] == token(cred.sb.home, p["identity"]) and not p["token_on_command_line"], p


def test_CRED_11_a_views_token_is_minted_by_the_provider_as_plugin_vault(cred, monkeypatch):
    """CRED-11: in a project's configuration without a role (the view's polling job asks), the
    provider's mint is a job as `plugin:vault`."""
    from support.plugins import view_env, view_of
    cred.plugin("vault", VAULT, priority=10)
    cred.plugin("asker", ASKER, priority=20)
    cred.sb.config({**BASE, "plugins": {"vault": {"enabled": True}, "asker": {"enabled": True}}})
    said = view_of(view_env(cred.sb, {}))
    assert any(n.startswith('asked "wk-1"') for n in said["notes"]), said["notes"]
    providers = [e for e in cred.log() if e.get("what") == "provider"]
    assert providers and providers[-1]["identity"] == "plugin:vault", providers


def test_CRED_11_a_provider_mint_is_killed_after_30_s(cred):
    """CRED-11: a provider's mint that takes 60 s is killed after 30 s; the asking hook gets no token."""
    cred.plugin("vault", VAULT, priority=10)
    cred.plugin("asker", ASKER, priority=20)
    done = cred("vault", "asker", VAULT_SLEEPS="60")
    [asked] = entries(done, "asked") or [None]
    assert asked is not None, done.said
    assert asked["token"] is None and 25 <= asked["took"] <= 45, f"CRED-11: {asked}"
    [p] = entries(done, "provider")
    assert until(lambda: not alive(p["pid"]), 10), "CRED-11: the provider's mint still runs"
