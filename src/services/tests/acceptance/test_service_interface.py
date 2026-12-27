"""Acceptance tests of REQUIREMENTS.md › Services (Service daemons, The service interface's wire,
Callers, The client half: SVC-08, SVC-49; SVC-47 and SVC-48 in src/interfaces' test_service_client.py) and SECURITY.md › Services, through the credentials service's daemon: started
as its container starts it (service.json's command), and spoken to at its address as any client would
(acceptance/services.py)."""
import json
import os
import shutil
import signal
import socket
import subprocess
from pathlib import Path

import pytest

from acceptance.services import (ADDRESSES, CALLERS, KEY, PORTS, SANDBOX, STATE, Daemon, StandIn, address_of, command,
                                 greeted, manifest, manifest_file, prepare, service_daemon, shown, until, settings_of, where_to_look)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
RUN = "0a1b2c"
IN_THE_STACK = list(PORTS)  # STK-01


def error(said, kind=None):
    """The error of an answer, checked to be SVC-14's and SVC-18's shape: {"kind", "message"}."""
    assert isinstance(said, dict) and set(said) == {"error"}, f"SVC-14: not an error answer: {said}"
    err = said["error"]
    assert isinstance(err, dict) and err.get("kind") in KINDS and isinstance(err.get("message"), str), \
        f"SVC-18: an error is {{kind, message}} with a kind of {sorted(KINDS)}: {said}"
    if kind is not None:
        assert err["kind"] == kind, f"expected the kind {kind}: {said}"
    return err


def pong(w):
    """The connection still served: a ping answered."""
    assert w.call("ping") == {"ok": "pong"}, "the connection is no longer served"


def started(home, env=None, wait=20):
    """The daemon started in `home`: {"proc", "said"} once it ended, or the Daemon once it answers."""
    d = Daemon(home, env)
    d.start(wait=False)
    if until(lambda: d.proc.poll() is not None or d.answers(), wait, 0.2) and d.proc.poll() is not None:
        return {"status": d.proc.returncode, "said": d.said(), "daemon": d}
    return {"daemon": d}


# --- SVC-02 ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", PORTS)
def test_SVC_02_each_service_declares_its_name_description_port_and_command_in_its_own_service_json(name):
    """SVC-02, SVC-71: src/services/<name>/service.json gives the service's one name (`agent`, `plugin-data`, … as its callers name it), its description, its port and its
    daemon's command, a program in its folder."""
    folder = name.replace("-", "_")
    found = manifest(folder)
    assert found is not None, f"SVC-02: {manifest_file(folder)} is missing"
    assert found.get("name") == name, f"SVC-02, SVC-71: the {name} service's manifest calls it {found.get('name')!r}"
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert found.get("port") == PORTS[name], found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found
    program = Path(command(folder)[0]) if Path(command(folder)[0]).is_absolute() else None
    assert program is None or program.exists(), f"its command is not in the checkout: {command(folder)}"


# --- SVC-11, SVC-30, SVC-07 -------------------------------------------------------------------------

def unsafe_directory(home: Path, how: str) -> Path:
    state = home / STATE
    own = state / "credentials"
    if how == "a link":
        (elsewhere := home / "elsewhere").mkdir(mode=0o700)
        own.symlink_to(elsewhere)
        return own
    if how == "not a directory":
        own.write_text("")
        return own
    if how == "open to its group":
        own.mkdir()
        own.chmod(0o750)
        return own
    if how == "open to others":
        own.mkdir()
        own.chmod(0o705)
        return own
    if how == "the state directory a link":
        (elsewhere := home / "elsewhere").mkdir(mode=0o700)
        for file in list(state.iterdir()):
            shutil.move(str(file), str(elsewhere / file.name))
        state.rmdir()
        state.symlink_to(elsewhere)
        return state
    raise AssertionError(how)


@pytest.mark.parametrize("how", ["a link", "not a directory", "open to its group", "open to others",
                                 "the state directory a link"])
def test_SVC_11_an_unsafe_directory_stops_the_daemon_naming_it_with_status_1_without_listening(home, how):
    """SVC-11 (SECURITY.md)."""
    named = unsafe_directory(home, how)
    got = started(home)
    try:
        assert "status" in got, f"SVC-11: the daemon started with its directory {how}"
        assert got["status"] == 1, got
        assert str(named) in got["said"], got["said"]
        assert not got["daemon"].answers() and "serving" not in got["said"], "SVC-11: it listens"
    finally:
        got["daemon"].stop()


@pytest.mark.parametrize("how", ["missing", "a link", "open to its group", "open to others"])
def test_SVC_30_an_unsafe_service_key_stops_the_daemon_naming_it_and_install_sh(home, how):
    """SVC-30 (SECURITY.md): missing, a link, or open to its group or others; exit status 1."""
    key = home / KEY
    if how == "missing":
        key.unlink()
    elif how == "a link":
        (real := home / "real.key").write_bytes(key.read_bytes())
        real.chmod(0o600)
        key.unlink()
        key.symlink_to(real)
    else:
        key.chmod(0o640 if how == "open to its group" else 0o604)
    got = started(home)
    try:
        assert "status" in got, f"SVC-30: the daemon started with its key {how}"
        assert got["status"] == 1, got
        assert str(key) in got["said"] and "./install.sh" in got["said"], got["said"]
    finally:
        got["daemon"].stop()


def environ(d) -> dict:
    """The environment the daemon runs with: its process's own, or that of the one its command execs."""
    pids = [d.proc.pid, *(int(p) for p in Path(f"/proc/{d.proc.pid}/task/{d.proc.pid}/children").read_text().split())]
    return dict(e.split("=", 1) for e in Path(f"/proc/{pids[-1]}/environ").read_text().split("\0") if "=" in e)


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SVC_07_a_daemon_takes_its_environment_from_its_container_and_none_of_it_from_the_users_file(home, name):
    """SVC-07: a service's environment is its container's: the PATH, the settings directory and the services' addresses of the user's environment file, which name
    places of the host, are none of its business: it runs with what it was started with."""
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={home}/file-bin\nSANDBOX_SETTINGS_DIR={home}/theirs\n{ADDRESSES}={os.environ[ADDRESSES]}\n")
    given = {"PATH": os.environ["PATH"], ADDRESSES: "poll=poll:17816"}
    d = Daemon(home, given, name=name, folder=name.replace("-", "_"))
    try:
        d.start()
        env = environ(d)
        assert env.get("PATH") == given["PATH"], f"SVC-07: it took PATH from the user's file: {env.get('PATH')}"
        assert "SANDBOX_SETTINGS_DIR" not in env, f"SVC-07: it took SANDBOX_SETTINGS_DIR from the user's file: {env}"
        assert env.get(ADDRESSES) == given[ADDRESSES], f"SVC-07: {env.get(ADDRESSES)}"
    finally:
        d.stop()


@pytest.mark.parametrize("given, file, debug", [("debug", None, True), (None, "debug", False), ("info", None, False), ("debug", "info", True)],
                         ids=["the-containers", "the-files-alone", "another-value", "over-the-files"])
def test_SVC_07_LOG_12_debug_lines_are_on_where_its_container_says_so(home, given, file, debug):
    """SVC-07, LOG-12: whether a daemon writes debug lines is its container's environment's to say, where the stack puts it as it makes the container: CLAUDE_SANDBOX_LOG=debug there has it write debug
    lines (of a caller whose key is not valid, SVC-28); nothing there, or another value, and it writes none, whatever a user's environment file at its place in the home says, which it does not read."""
    path = home / ".config/claude-sandbox/environment"
    path.write_text(path.read_text() + (f"CLAUDE_SANDBOX_LOG={file}\n" if file else ""))
    d = Daemon(home, {"PATH": os.environ["PATH"], **({"CLAUDE_SANDBOX_LOG": given} if given else {})})
    try:
        d.start()
        with pytest.raises(OSError):
            d.wire("driver." + "0" * 64)
        said = until(lambda: " DEBUG " in d.said(), 5 if debug else 1.5)
        assert bool(said) is debug, f"SVC-07, LOG-12: {d.said()}"
    finally:
        d.stop()


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_SVC_07_a_daemon_starts_without_the_users_environment_file(home, name):
    """SVC-07: the file is not there (it gives a service nothing but debug lines): the daemon starts, and answers."""
    (home / ".config/claude-sandbox/environment").rename(home / "moved")
    d = Daemon(home, name=name, folder=name.replace("-", "_"))
    d.env[ADDRESSES] = os.environ[ADDRESSES]
    try:
        d.start(wait=False)
        assert until(lambda: d.proc.poll() is not None or d.answers(), 20, 0.2) and d.proc.poll() is None, f"SVC-07: it does not start:\n{d.said()}"
    finally:
        d.stop()


# --- INST-99 ---------------------------------------------------------------------------------------

def test_INST_99_the_daemon_runs_without_bash_on_the_host(home):
    """INST-99: a service daemon needs no bash: with no bash on its PATH it starts and answers."""
    only = home / "only-bin"
    only.mkdir()
    for name in ("python3", "sh", "env"):
        found = shutil.which(name)
        if found:
            os.symlink(found, only / name)
    d = Daemon(home, {**os.environ, "HOME": str(home), "PATH": str(only)})
    try:
        d.start()
        with d.wire() as w:
            assert w.call("hello").get("ok") is not None
    finally:
        d.stop()


# --- SVC-14, SVC-15, SVC-16, SVC-23 -----------------------------------------------------------------

def test_SVC_15_hello_names_the_service_the_wire_version_and_each_op_with_its_args_stream_and_callers(daemon, ops):
    """SVC-15: hello first; each op's args (name: JSON type, required), whether it streams, whether it is a tunnel, its callers."""
    with daemon.wire() as w:
        said = w.call("hello")["ok"]
    assert said.get("service") == "credentials" and said.get("v") == 2, said
    for name, op in ops.items():
        assert isinstance(op.get("stream"), bool) and isinstance(op.get("tunnel"), bool), (name, op)
        assert set(op.get("callers") or []) <= CALLERS and op["callers"], (name, op)
        for arg, a in (op.get("args") or {}).items():
            assert a.get("type") in {"string", "integer", "number", "boolean", "object", "array", "null"}, (name, arg, a)
            assert isinstance(a.get("required"), bool), (name, arg, a)
    # Every service has the driver's runs (SVC-34, SVC-36): the driver's alone (SVC-27).
    for op in ("open_run", "hold_run", "close_run", "forget_run"):
        assert op in ops, f"SVC-34: no {op} among {sorted(ops)}"
        assert ops[op]["callers"] == ["driver"], (op, ops[op])


def test_SVC_15_a_first_request_other_than_hello_is_refused_as_a_bad_request(daemon):
    """SVC-15."""
    with daemon.wire() as w:
        error(w.call("ping"), "bad_request")


def test_SVC_14_SVC_16_requests_are_answered_one_line_each_in_the_order_they_came(daemon):
    """SVC-14: three requests in one write, three answers in that order, each one line holding
    {"ok"} or {"error"}; SVC-16: ping is answered "pong"."""
    with daemon.wire() as w:
        w.send(b"".join(json.dumps(r).encode() + b"\n" for r in
                        (w.request("hello"), w.request("ping"), w.request("no_such_op"), w.request("ping"))))
        hello, ping, unknown, ping2 = (w.recv() for _ in range(4))
    assert set(hello) == {"ok"} and hello["ok"]["service"] == "credentials"
    assert ping == {"ok": "pong"} and ping2 == {"ok": "pong"}
    error(unknown, "unknown_op")


@pytest.mark.parametrize("line, why", [
    (b"this is not JSON\n", "not JSON"),
    (b"[1, 2]\n", "not an object"),
    (b'"ping"\n', "a string"),
    (json.dumps({"v": 1, "op": "ping", "args": {}}).encode() + b"\n", "v 1"),
    (json.dumps({"op": "ping", "args": {}}).encode() + b"\n", "no v"),
    (json.dumps({"v": 2, "args": {}}).encode() + b"\n", "no op"),
    (json.dumps({"v": 2, "op": "ping", "args": []}).encode() + b"\n", "args not an object"),
    (json.dumps({"v": 2, "op": "ping", "args": {}, "token": "driver.00"}).encode() + b"\n", "a token"),
    (b'{"v": 2, "op": "ping", "args": {"\xff\xfe": 1}}\n', "not UTF-8"),
], ids=["not-json", "array", "string", "v1", "no-v", "no-op", "args-array", "a-token", "not-utf8"])
def test_SVC_19_SVC_23_a_request_not_of_the_wires_form_is_a_bad_request_and_the_connection_goes_on(daemon, line, why):
    """SVC-19, SVC-23: not one JSON object of SVC-14's form (in UTF-8; a request carries
    no token, SVC-14), or a `v` other than 2."""
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        w.send(line)
        error(w.recv(), "bad_request")
        pong(w)


def test_SVC_19_an_op_without_an_arg_it_requires_is_a_bad_request_naming_the_arg(daemon, ops, args_for):
    """SVC-19: each op that requires an arg, called without it (as the driver)."""
    checked = 0
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        for name, op in ops.items():
            if "driver" not in op["callers"]:
                continue
            for arg, a in (op.get("args") or {}).items():
                if not a.get("required"):
                    continue
                args = args_for(name)
                del args[arg]
                err = error(w.call(name, args), "bad_request")
                assert arg in err["message"], (name, arg, err)
                checked += 1
        pong(w)
    assert checked, "no op of the driver's requires an arg"


def test_SVC_19_an_arg_of_another_json_type_than_declared_is_a_bad_request_naming_the_arg(daemon, ops, args_for):
    """SVC-19."""
    other = {"string": 7, "integer": "seven", "number": "seven", "boolean": "no", "object": [], "array": {}, "null": 1}
    checked = 0
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        for name, op in ops.items():
            if "driver" not in op["callers"]:
                continue
            for arg, a in (op.get("args") or {}).items():
                err = error(w.call(name, {**args_for(name), arg: other[a["type"]]}), "bad_request")
                assert arg in err["message"], (name, arg, err)
                checked += 1
        pong(w)
    assert checked


def test_SVC_19_an_arg_the_op_does_not_take_is_a_bad_request_naming_it(daemon, ops, args_for):
    """SVC-19."""
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        err = error(w.call("forget_run", {**args_for("forget_run"), "no_such_arg": 1}), "bad_request")
        assert "no_such_arg" in err["message"], err
        pong(w)


def test_SVC_20_an_unknown_op_is_answered_unknown_op_naming_it_and_the_connection_goes_on(daemon):
    """SVC-20."""
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        err = error(w.call("no_such_op"), "unknown_op")
        assert "no_such_op" in err["message"], err
        pong(w)


def test_SVC_22_a_request_longer_than_1_MiB_is_refused_too_large_and_the_connection_ended(daemon):
    """SVC-22 (SECURITY.md)."""
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        big = json.dumps({"v": 2, "op": "ping", "args": {"pad": "x" * (1024 * 1024 + 10)}}).encode() + b"\n"
        try:
            w.send(big)
        except (BrokenPipeError, ConnectionResetError):
            pass
        error(w.recv(), "too_large")
        try:
            w.send(json.dumps(w.request("ping")).encode() + b"\n")
            assert w.recv() is None, "SVC-22: the connection was not ended"
        except (BrokenPipeError, ConnectionResetError):
            pass
    with daemon.wire() as w:  # the daemon itself still serves
        assert "ok" in w.call("hello")


# --- SVC-24, SVC-25, SVC-27, SVC-29, SVC-31 (SVC-28: test_sealed_connections.py) ------------------------------------------------

@pytest.mark.parametrize("identity", [f"plugin:probe@{RUN}", f"agent:claude@{RUN}", "plugin:probe"])
def test_SVC_25_SVC_27_a_valid_tokens_caller_is_refused_an_op_it_may_not_call_naming_caller_and_op(daemon, args_for, identity):
    """SVC-25, SVC-29: a connection made with the key of a caller's token is that caller's; SVC-27: forget_run,
    the driver's alone, refused to it, naming the caller and the op."""
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        err = error(w.call("forget_run", args_for("forget_run")), "refused")
    assert identity in err["message"] and "forget_run" in err["message"], err
    assert "not valid" not in err["message"], err


def test_SVC_31_a_run_callers_request_while_its_run_is_not_open_is_refused_naming_caller_and_op(daemon, ops, args_for):
    """SVC-31 (SECURITY.md): each op a run's plugin may call, called by a plugin of a run that is not
    open on the service: refused, naming the caller and the op."""
    identity = f"plugin:probe@{RUN}"
    called = [name for name, op in ops.items() if "plugin" in op["callers"] and name not in ("hello", "ping")]
    assert called, f"no op a run's plugin may call: {sorted(ops)}"
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        for name in called:
            err = error(w.call(name, args_for(name)), "refused")
            assert identity in err["message"] and name in err["message"], (name, err)


# --- SVC-08, SVC-09 --------------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def credentials_service(own_block, request):
    """No daemon of the autouse fixture's in these tests' HOME: they say what a run does without the
    credentials service, or bring their own; ports of their own all the same."""
    if "sb" in request.fixturenames:
        request.getfixturevalue("sb").env[ADDRESSES] = own_block.value
    return None


@pytest.fixture
def records_kept(sb):
    """The sandbox service in the test's HOME, called once the test has made its environment: it keeps the
    run's record (SBX-17), without which a run is not created (SVC-69)."""
    started = []

    def go():
        started.append(service_daemon(sb.home, SANDBOX, sb._env({})))
    yield go
    for d in filter(None, started):
        d.stop()


def test_SVC_08_SVC_09_a_run_whose_service_does_not_answer_stops_naming_it_and_where_to_look_before_its_container(sb, short_tmp, records_kept):
    """SVC-08: the client half fails within 10 s of its first try (here: nothing listens at its address), naming the
    service, its address and the two commands that say more, starting no daemon itself;
    SVC-09: the run stops with that, exit status 1, before its container starts."""
    from acceptance.checkout import checkout
    copy = checkout(sb.tmp / "checkout")
    sb.docker(on_start="echo container started\n")
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_SETTINGS_DIR=str(settings_of(sb)))
    (settings_of(sb) / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    (settings_of(sb) / "auth.json").chmod(0o600)
    sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}})
    prepare(sb.home, sb._env({}))
    records_kept()
    import time
    began = time.monotonic()
    done = subprocess.run(copy.command, cwd=sb.cwd, env=sb._env({}), capture_output=True, text=True, timeout=120)
    took = time.monotonic() - began
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"SVC-09: exit {done.returncode}\n{said}"
    assert "container started" not in said and not [c for c in (sb.tmp / "fake-docker").glob("containers.json")
                                                     if [one for one in json.loads(c.read_text()) if one["Name"].startswith("/sandbox-")]], said
    assert all(command in said for command in where_to_look("credentials")) and "systemctl --user" not in said, f"SVC-08: {said}"
    where = address_of(sb.home, "credentials")
    assert shown(where) in said, f"SVC-08: the address is not named: {said}"
    assert took < 60, f"the run took {took:.0f} s to give up"
    with pytest.raises(OSError):
        socket.create_connection(where, timeout=2).close()  # SVC-08: no daemon was started


def test_SVC_49_a_service_whose_hello_lacks_an_op_or_its_args_is_called_nothing(sb, short_tmp, records_kept):
    """SVC-49: a stand-in credentials service that proves itself (SEC-97) and whose hello lists no op: the run's client half fails,
    naming the service and the op, and sends it nothing after hello."""
    from acceptance.checkout import checkout
    copy = checkout(sb.tmp / "checkout")
    sb.docker(on_start="echo container started\n")
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_SETTINGS_DIR=str(settings_of(sb)))
    (settings_of(sb) / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    (settings_of(sb) / "auth.json").chmod(0o600)
    sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}})
    prepare(sb.home, sb._env({}))
    records_kept()
    with StandIn(sb.home, "credentials") as service:
        done = subprocess.run(copy.command, cwd=sb.cwd, env=sb._env({}), capture_output=True, text=True, timeout=120)
        heard = service.heard
    said = done.stdout + done.stderr
    assert done.returncode != 0 and "container started" not in said, said
    assert heard, "the run never reached the credentials service"
    assert [r.get("op") for r in heard] == ["hello"] * len(heard), f"SVC-49: sent besides hello: {heard}"
    assert "credentials" in said and any(op in said for op in ("open_run", "put", "token")), said


# --- SVC-37 (the daemon taken down and started again, no run open) ---------------------------------

def test_SVC_37_a_daemon_killed_and_started_again_answers_at_its_address(home):
    """SVC-37: a crash (SIGKILL), a connection open and all; started again at once, the daemon answers at its address."""
    d = Daemon(home)
    try:
        d.start()
        with greeted(d.address, d.token("driver")):
            d.kill(signal.SIGKILL)
            d.start()
        with d.wire() as w:
            assert "ok" in w.call("hello")
    finally:
        d.stop()
