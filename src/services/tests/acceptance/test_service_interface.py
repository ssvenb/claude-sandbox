"""Acceptance tests of REQUIREMENTS.md › Services (Service daemons, The service interface's wire,
Callers, The client half) and SECURITY.md › Services, through the credentials service's daemon: started
as its unit starts it (service.json's command), and spoken to on its socket as any client would
(acceptance/services.py)."""
import json
import os
import shutil
import signal
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.services import KEY, STATE, Daemon, command, manifest, manifest_file, prepare, token, until

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
RUN = "0a1b2c"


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

def test_SVC_02_the_credentials_service_declares_its_user_unit_in_its_own_service_json():
    """SVC-02: src/services/credentials/service.json gives the unit's name, description and command."""
    found = manifest()
    assert found is not None, f"SVC-02: {manifest_file()} is missing"
    assert isinstance(found.get("name"), str) and found["name"].endswith(".service"), found
    assert isinstance(found.get("description"), str) and found["description"].strip(), found
    assert isinstance(found.get("command"), str) and found["command"].strip(), found
    program = Path(command()[0]) if Path(command()[0]).is_absolute() else None
    assert program is None or program.exists(), f"its command is not in the checkout: {command()}"


# --- SVC-10, SVC-12 --------------------------------------------------------------------------------

def test_SVC_10_SVC_12_the_daemon_listens_on_daemon_sock_0600_in_its_0700_directory_under_HOME(home):
    """SVC-10, SVC-12: $HOME/.local/state/claude-sandbox/credentials/daemon.sock, whatever
    XDG_STATE_HOME says; the socket 0600, its directory 0700."""
    d = Daemon(home, {**os.environ, "HOME": str(home), "XDG_STATE_HOME": str(home / "elsewhere")})
    try:
        d.start()
        sock = home / STATE / "credentials/daemon.sock"
        assert stat.S_ISSOCK(sock.lstat().st_mode), f"no socket at {sock}"
        assert stat.S_IMODE(sock.lstat().st_mode) == 0o600
        assert stat.S_IMODE(sock.parent.stat().st_mode) == 0o700
        assert not (home / "elsewhere").exists() or not list((home / "elsewhere").rglob("*.sock"))
    finally:
        d.stop()


# --- SVC-11, SVC-30, SVC-07 (INST-91, INST-94) ------------------------------------------------------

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
        shutil.move(str(state / "service.key"), str(elsewhere / "service.key"))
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
        assert not list(home.rglob("daemon.sock")), "SVC-11: it listens there"
        assert not (home / "elsewhere").exists() or not list((home / "elsewhere").rglob("*.sock"))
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


@pytest.mark.parametrize("how", ["missing", "a link", "group-writable", "world-writable"])
def test_SVC_07_INST_91_INST_94_an_unsafe_or_missing_environment_file_stops_the_daemon_naming_it(home, how):
    """SVC-07, INST-91 (missing: naming the file and ./install.sh), INST-94 (SECURITY.md: a link, or
    writable by its group or others: naming the file)."""
    file = home / ".config/claude-sandbox/environment"
    if how == "missing":
        file.unlink()
    elif how == "a link":
        (real := home / "real-environment").write_text(file.read_text())
        real.chmod(0o600)
        file.unlink()
        file.symlink_to(real)
    else:
        file.chmod(0o620 if how == "group-writable" else 0o602)
    got = started(home)
    try:
        assert "status" in got, f"the daemon started with its environment file {how}"
        assert str(file) in got["said"], got["said"]
        if how == "missing":
            assert "./install.sh" in got["said"], got["said"]
    finally:
        got["daemon"].stop()


def test_SVC_07_the_daemon_takes_PATH_and_the_settings_directory_from_the_environment_file(home):
    """SVC-07 (as INST-90): the file's PATH and SANDBOX_SETTINGS_DIR over those it inherited."""
    (theirs := home / "theirs").mkdir()
    path = f"{home}/file-bin:{os.environ['PATH']}"
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={path}\nSANDBOX_SETTINGS_DIR={theirs}\n")
    d = Daemon(home, {**os.environ, "HOME": str(home), "SANDBOX_SETTINGS_DIR": str(home / "inherited")})
    try:
        d.start()
        env = dict(e.split("=", 1) for e in Path(f"/proc/{d.proc.pid}/environ").read_text().split("\0") if "=" in e)
        # The daemon's own process, or the one its command execs: what it runs with is the file's.
        pids = [d.proc.pid] + [int(p) for p in Path(f"/proc/{d.proc.pid}/task/{d.proc.pid}/children").read_text().split()]
        envs = [dict(e.split("=", 1) for e in Path(f"/proc/{p}/environ").read_text().split("\0") if "=" in e) for p in pids]
        assert any(e.get("PATH") == path and e.get("SANDBOX_SETTINGS_DIR") == str(theirs) for e in envs) or \
            (env.get("PATH") == path and env.get("SANDBOX_SETTINGS_DIR") == str(theirs)), envs
    finally:
        d.stop()


# --- INST-99 ---------------------------------------------------------------------------------------

def test_INST_99_the_daemon_runs_without_bash_on_the_host(home):
    """INST-99: a service daemon needs no bash: with no bash on its PATH it starts and answers."""
    only = home / "only-bin"
    only.mkdir()
    for name in ("python3", "sh", "env", "systemd-run", "systemctl"):
        found = shutil.which(name)
        if found:
            os.symlink(found, only / name)
    (home / ".config/claude-sandbox/environment").write_text(f"PATH={only}\n")
    d = Daemon(home, {**os.environ, "HOME": str(home), "PATH": str(only)})
    try:
        d.start()
        with d.wire() as w:
            assert w.call("hello").get("ok") is not None
    finally:
        d.stop()


# --- SVC-14, SVC-15, SVC-16, SVC-23 -----------------------------------------------------------------

def test_SVC_15_hello_names_the_service_the_wire_version_and_each_op_with_its_args_stream_and_callers(daemon, ops):
    """SVC-15: hello first; each op's args (name: JSON type, required), whether it streams, its callers."""
    with daemon.wire() as w:
        said = w.call("hello")["ok"]
    assert said.get("service") == "credentials" and said.get("v") == 1, said
    for name, op in ops.items():
        assert isinstance(op.get("stream"), bool), (name, op)
        assert set(op.get("callers") or []) <= {"driver", "plugin", "agent", "poll", "container"} and op["callers"], (name, op)
        for arg, a in (op.get("args") or {}).items():
            assert a.get("type") in {"string", "integer", "number", "boolean", "object", "array", "null"}, (name, arg, a)
            assert isinstance(a.get("required"), bool), (name, arg, a)
    # Every service has the driver's runs (SVC-34, SVC-36): the driver's alone (SVC-27).
    for op in ("open_run", "close_run", "forget_run"):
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
    (json.dumps({"v": 2, "op": "ping", "args": {}}).encode() + b"\n", "v 2"),
    (json.dumps({"op": "ping", "args": {}}).encode() + b"\n", "no v"),
    (json.dumps({"v": 1, "args": {}}).encode() + b"\n", "no op"),
    (json.dumps({"v": 1, "op": "ping", "args": []}).encode() + b"\n", "args not an object"),
    (b'{"v": 1, "op": "ping", "args": {}, "token": "\xff\xfe"}\n', "not UTF-8"),
], ids=["not-json", "array", "string", "v2", "no-v", "no-op", "args-array", "not-utf8"])
def test_SVC_19_SVC_23_a_request_not_of_the_wires_form_is_a_bad_request_and_the_connection_goes_on(daemon, line, why):
    """SVC-19, SVC-23: not one JSON object of SVC-14's form (in UTF-8), or a `v` other than 1."""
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
        big = json.dumps({"v": 1, "op": "ping", "args": {"pad": "x" * (1024 * 1024 + 10)}}).encode() + b"\n"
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


# --- SVC-24, SVC-25, SVC-27, SVC-28, SVC-29, SVC-31 ------------------------------------------------

def test_SVC_24_a_request_without_a_token_on_the_daemons_socket_is_the_drivers(daemon, args_for):
    """SVC-24: forget_run, the driver's alone, is not refused without a token (a run it does not know:
    nothing to remove)."""
    with daemon.wire() as w:
        assert "ok" in w.call("hello")
        said = w.call("forget_run", args_for("forget_run"))
    assert "ok" in said or error(said)["kind"] != "refused", said


@pytest.mark.parametrize("identity", [f"plugin:probe@{RUN}", f"agent:claude@{RUN}", "plugin:probe"])
def test_SVC_25_SVC_27_a_valid_tokens_caller_is_refused_an_op_it_may_not_call_naming_caller_and_op(daemon, args_for, identity):
    """SVC-25, SVC-29: a token of the service key is taken as the caller it names; SVC-27: forget_run,
    the driver's alone, refused to it, naming the caller and the op."""
    with daemon.wire(daemon.token(identity)) as w:
        assert "ok" in w.call("hello")
        err = error(w.call("forget_run", args_for("forget_run")), "refused")
    assert identity in err["message"] and "forget_run" in err["message"], err
    assert "not valid" not in err["message"], err


@pytest.mark.parametrize("how", ["another key", "no hmac", "upper case", "a changed identity", "garbage"])
def test_SVC_28_SVC_29_a_token_that_is_not_valid_is_refused_naming_the_op(daemon, home, args_for, how):
    """SVC-28, SVC-29: only identity "." HMAC-SHA256(identity) under the user's service key, in
    lowercase hexadecimal, is valid."""
    import hashlib
    import hmac
    identity = f"plugin:probe@{RUN}"
    good = token(home, identity)
    bad = {"another key": identity + "." + hmac.new(b"k" * 32, identity.encode(), hashlib.sha256).hexdigest(),
           "no hmac": identity,
           "upper case": identity + "." + good.rsplit(".", 1)[1].upper(),
           "a changed identity": f"plugin:other@{RUN}." + good.rsplit(".", 1)[1],
           "garbage": "x"}[how]
    with daemon.wire(bad) as w:
        assert "ok" in w.call("hello")
        err = error(w.call("forget_run", args_for("forget_run")), "refused")
    assert "forget_run" in err["message"] and "not valid" in err["message"], err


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

@pytest.fixture
def credentials_service():
    """No credentials daemon of the autouse fixture's in these tests' HOME: they say what a run does
    without it, or bring their own."""
    return None


def test_SVC_08_SVC_09_a_run_whose_service_does_not_answer_stops_naming_it_and_its_unit_before_its_container(sb, short_tmp):
    """SVC-08: the client half fails within 10 s of its first try (here: a socket nobody answers at
    gets none), naming the service and `systemctl --user status <unit>`, starting no daemon itself;
    SVC-09: the run stops with that, exit status 1, before its container starts."""
    from acceptance.checkout import checkout
    unit = (manifest() or {}).get("name", "claude-sandbox-credentials.service")
    copy = checkout(sb.tmp / "checkout")
    sb.docker(on_start="echo container started\n")
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_SETTINGS_DIR=str(sb.tmp))
    (sb.tmp / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    (sb.tmp / "auth.json").chmod(0o600)
    sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}})
    prepare(sb.home, sb._env({}))
    import time
    began = time.monotonic()
    done = subprocess.run(copy.command, cwd=sb.cwd, env=sb._env({}), capture_output=True, text=True, timeout=120)
    took = time.monotonic() - began
    said = done.stdout + done.stderr
    assert done.returncode == 1, f"SVC-09: exit {done.returncode}\n{said}"
    assert "container started" not in said and not [c for c in (sb.tmp / "fake-docker").glob("containers.json")
                                                     if json.loads(c.read_text())], said
    assert f"systemctl --user status {unit}" in said and "credentials" in said, said
    assert took < 60, f"the run took {took:.0f} s to give up"
    assert not (sb.home / STATE / "credentials/daemon.sock").exists(), "SVC-08: a daemon was started"


def test_SVC_49_a_service_whose_hello_lacks_an_op_or_its_args_is_called_nothing(sb, short_tmp):
    """SVC-49: a stand-in credentials service whose hello lists no op: the run's client half fails,
    naming the service and the op, and sends it nothing after hello."""
    import threading
    from acceptance.checkout import checkout
    copy = checkout(sb.tmp / "checkout")
    sb.docker(on_start="echo container started\n")
    sb.env.update(TMPDIR=str(short_tmp), SANDBOX_SETTINGS_DIR=str(sb.tmp))
    (sb.tmp / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    (sb.tmp / "auth.json").chmod(0o600)
    sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}})
    prepare(sb.home, sb._env({}))
    folder = sb.home / STATE / "credentials"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    link = short_tmp / "svc"
    link.symlink_to(folder)
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(link / "daemon.sock"))
    server.listen(16)
    heard: list[dict] = []

    def serve(conn):
        with conn, conn.makefile("rb") as f:
            for line in f:
                request = json.loads(line)
                heard.append(request)
                answer = {"ok": {"service": "credentials", "v": 1, "ops": {}}} if request.get("op") == "hello" \
                    else {"error": {"kind": "unknown_op", "message": request.get("op", "")}}
                conn.sendall(json.dumps(answer).encode() + b"\n")

    def accept():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            threading.Thread(target=serve, args=(conn,), daemon=True).start()
    threading.Thread(target=accept, daemon=True).start()
    try:
        done = subprocess.run(copy.command, cwd=sb.cwd, env=sb._env({}), capture_output=True, text=True, timeout=120)
    finally:
        server.close()
    said = done.stdout + done.stderr
    assert done.returncode != 0 and "container started" not in said, said
    assert heard, "the run never reached the credentials service"
    assert [r.get("op") for r in heard] == ["hello"] * len(heard), f"SVC-49: sent besides hello: {heard}"
    assert "credentials" in said and any(op in said for op in ("open_run", "put", "token")), said


# --- SVC-47 ----------------------------------------------------------------------------------------

def test_SVC_47_the_client_half_uses_pythons_standard_library_alone():
    """SVC-47: src/services/interface/client imported with no site-packages (python -I -S) loads
    nothing but the standard library and the service interface's own modules."""
    client = REPO / "src/services/interface/client"
    assert client.exists() or client.with_suffix(".py").exists(), f"SVC-47: no client half at {client}"
    probe = (
        "import sys, sysconfig, json\n"
        f"sys.path.insert(0, {str(REPO / 'src')!r})\n"
        "import services.interface.client\n"
        "std = sysconfig.get_paths()['stdlib']\n"
        "own = sys.path[0]\n"
        "out = [m.__file__ for m in list(sys.modules.values()) if getattr(m, '__file__', None)\n"
        "       and not m.__file__.startswith(std) and not m.__file__.startswith(own + '/services/interface/')\n"
        "       and m.__file__ not in (own + '/services/__init__.py',)]\n"
        "print(json.dumps(out))\n")
    done = subprocess.run([sys.executable, "-I", "-S", "-c", probe], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == [], f"SVC-47: the client half loads more than the standard library: {done.stdout}"


# --- SVC-37 (the daemon taken down and started again, no run open) ---------------------------------

def test_SVC_37_a_daemon_killed_and_started_again_answers_on_its_socket(home):
    """SVC-37: a crash (SIGKILL) leaves its socket behind; started again, the daemon answers there."""
    d = Daemon(home)
    try:
        d.start()
        d.kill(signal.SIGKILL)
        d.start()
        with d.wire() as w:
            assert "ok" in w.call("hello")
    finally:
        d.stop()
