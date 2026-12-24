"""REQUIREMENTS.md › Services › The client half (SVC-08, SVC-71, SVC-72, SVC-80, SVC-81) and SECURITY.md › Services (SEC-98,
SEC-100, SEC-101): what the service client does where a service is not there, is not the user's, goes before it answers
or does not answer, and where the driver's token is not sound.

The client runs in a process of its own, in a HOME as install.sh leaves it, as the driver interface uses it
(`interfaces.service.host.client.Client(service, token, env)`: `call`, `stream`; no token: the driver); what answers at the
service's address is a stand-in of the test's (acceptance/services.py's StandIn), which keeps every request it is sent."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance.services import (ADDRESSES, DATA, KEY, TOKENS, Daemon, StandIn, address_of, data_folder, manifest, prepare, shown,
                                 token)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

OPS = {"note": {"args": {"text": {"type": "string", "required": True}}, "stream": False, "callers": ["driver", "plugin"]},
       "watch": {"args": {}, "stream": True, "callers": ["driver"]}}
CLIENT = """
import json, sys, time
sys.path.insert(0, sys.argv[1])
from interfaces.service.host.client import Client, Error
asked = json.loads(sys.argv[2])
began = time.monotonic()
try:
    client = Client(asked["service"], sys.stdin.readline().strip() or None, **asked.get("how", {}))
    if asked.get("stream"):
        got = []
        for said in client.stream(asked["op"], **asked["args"]):
            got.append(said)
            if len(got) == asked["stream"]:
                break
        out = {"ok": got}
    else:
        out = {"ok": client.call(asked["op"], **asked["args"])}
except Error as e:
    out = {"kind": e.kind, "message": e.message}
print(json.dumps({**out, "took": time.monotonic() - began}))
"""


@pytest.fixture
def home():
    path = Path(tempfile.mkdtemp(prefix="sbf-", dir="/tmp"))
    prepare(path, {"PATH": os.environ["PATH"]})
    yield path
    shutil.rmtree(path, ignore_errors=True)


def ask(home, service="poll", op="note", args=None, tok: str = "", env: dict | None = None, **more) -> dict:
    """The client's call in a process of its own: {"ok"} or {"kind", "message"}, and the seconds it `took`."""
    asked = {"service": service, "op": op, "args": {"text": "what-the-caller-says"} if args is None else args, **more}
    done = subprocess.run([sys.executable, "-c", CLIENT, str(REPO / "src"), json.dumps(asked)], input=tok + "\n",
                          env={**os.environ, "HOME": str(home), **(env or {})}, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-3000:]
    return json.loads(done.stdout)


def failed(said: dict, kind: str, *named) -> str:
    assert said.get("kind") == kind, f"not the kind {kind}: {said}"
    for n in named:
        assert n in said["message"], f"the message does not name {n}: {said['message']}"
    return said["message"]


# --- SVC-08 -------------------------------------------------------------------------------------------------

def test_SVC_08_SVC_71_a_service_nobody_answers_for_fails_within_10_s_naming_it_its_address_and_its_unit(home):
    """SVC-08: nothing listens at the service's address: tried for 10 s, then an error message naming the service, its
    address and `systemctl --user status <unit>`; no daemon is started."""
    where = address_of(home, DATA)
    said = ask(home, DATA)
    unit = manifest(data_folder())["name"]
    failed(said, "failed", "plugin-data", shown(where), f"systemctl --user status {unit}")
    assert 9 <= said["took"] < 40, f"SVC-08: it gave up after {said['took']:.1f} s"


def test_SVC_71_without_the_variable_a_client_looks_at_127_0_0_1_and_the_manifests_port(home):
    """SVC-71: CLAUDE_SANDBOX_SERVICES names no plugin data service: the client looks for it at 127.0.0.1:17813, which its
    error names, whether nothing answers there or, on a machine with services of its own, one that is not this HOME's
    (SEC-98)."""
    failed(ask(home, DATA, env={ADDRESSES: "poll=127.0.0.1:1"}), "failed", "plugin-data", "127.0.0.1:17813")


# --- SVC-72 -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("entry", ["poll", "poll=127.0.0.1", "poll=127.0.0.1:x", "polling=127.0.0.1:2000", "again"])
def test_SVC_72_a_malformed_unknown_or_repeated_entry_fails_the_call_connecting_to_nothing(home, entry):
    """SVC-72: the client that looks up a service's address fails, naming the variable and the entry, and connects to
    nothing, though the entry for the service it wants is sound."""
    good = f"poll={shown(address_of(home, 'poll'))}"
    value = f"{good},{good}" if entry == "again" else f"{good},{entry}"
    with StandIn(home, "poll", OPS) as service:
        said = ask(home, env={ADDRESSES: value})
        assert "kind" in said, f"SVC-72: {value!r} was taken: {said}"
        assert ADDRESSES in said["message"] and (good if entry == "again" else entry) in said["message"], said
        assert service.heard == [], f"SVC-72: it connected: {service.heard}"


# --- SEC-97, SEC-98 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("tok", ["driver", "plugin:p@0a1b2c"])
def test_SEC_97_SEC_98_a_client_asks_for_the_proof_first_and_sends_its_token_only_then(home, tok):
    """SEC-97, SEC-98, SVC-14: the client's hello names its token's identity (not its token) and a nonce of 64 lowercase
    hexadecimal digits, another on each connection; the service having proved itself, the request goes with the token."""
    mine = token(home, tok)
    with StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"}) as service:
        for _ in range(2):
            said = ask(home, tok="" if tok == "driver" else mine)
            assert said.get("ok") == "noted", said
        hellos = [h for h in service.asked("hello") if "nonce" in h["args"]]
        assert len(hellos) >= 2, f"SEC-97: no proof asked for: {service.heard}"
        assert {h["args"].get("identity") for h in hellos} == {tok}, hellos
        nonces = [h["args"]["nonce"] for h in hellos]
        assert all(re.fullmatch(r"[0-9a-f]{64}", n) for n in nonces) and len(set(nonces)) == len(nonces), nonces
        assert all("token" not in h for h in service.asked("hello")), "SVC-14: hello carries a token"
        assert [n["token"] for n in service.asked("note")] == [mine] * 2, service.asked("note")


@pytest.mark.parametrize("proof", ["none", "wrong", "replayed"])
def test_SEC_98_what_gives_no_proof_or_a_wrong_one_is_sent_nothing_and_named_after_10_s(home, proof):
    """SEC-98: no proof, a wrong one, or one of another nonce: the client ends the connection having sent `hello` alone,
    tries again for the 10 s of SVC-08, then fails, naming the service and its address and saying that what answers there is not the
    user's service."""
    with StandIn(home, "poll", OPS, proof=proof) as service:
        said = ask(home)
        heard = list(service.heard)
        message = failed(said, "failed", "poll", shown(service.address))
    assert re.search(r"not (the user's|your)", message), f"SEC-98: {message}"
    assert len(heard) >= 2, f"SEC-98: it did not try again: {heard}"
    assert said["took"] >= 9, f"SEC-98: it gave up after {said['took']:.1f} s"
    secret = token(home, "driver").rpartition(".")[2]
    for request in heard:
        assert request["op"] == "hello" and secret not in json.dumps(request) and "what-the-caller-says" not in json.dumps(request), \
            f"SEC-98: sent {request}"


def test_SEC_98_SVC_08_once_the_users_service_answers_there_within_10_s_the_call_goes_through(home):
    """SEC-98, SVC-08: another's program holds the address as the client first tries, and the user's service a few seconds
    later: the call is answered."""
    theirs = StandIn(home, "poll", OPS, proof="none").__enter__()
    mine = StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"})

    def change():
        while not theirs.heard:
            time.sleep(0.05)
        theirs.__exit__()
        mine.__enter__()
    changing = threading.Thread(target=change, daemon=True)
    changing.start()
    try:
        said = ask(home)
        changing.join(10)
        assert said.get("ok") == "noted", said
        assert not theirs.asked("note") and len(mine.asked("note")) == 1
    finally:
        changing.join(10)
        mine.__exit__()


# --- SEC-100, SEC-101 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["missing", "a link", "open to its group", "open to others"])
def test_SEC_100_a_drivers_token_file_that_is_not_sound_fails_the_call_connecting_to_nothing(home, how):
    """SEC-100: driver.token missing, a link, or open to its group or others: the driver's call fails with an error
    message naming the file and ./install.sh, connecting to no service."""
    file = home / TOKENS["driver"]
    if how == "missing":
        file.unlink()
    elif how == "a link":
        shutil.move(file, home / "real.token")
        file.symlink_to(home / "real.token")
    else:
        file.chmod(0o640 if how == "open to its group" else 0o604)
    with StandIn(home, "poll", OPS) as service:
        said = ask(home)
        assert "kind" in said and str(file) in said["message"] and "./install.sh" in said["message"], f"SEC-100: {said}"
        assert service.heard == [], f"SEC-100: it connected: {service.heard}"


def test_SEC_101_the_driver_reads_its_own_token_and_never_the_service_key(home):
    """SEC-101: with no service key in HOME, and a driver.token there, the driver's call goes through with that token."""
    mine = token(home, "driver")
    with StandIn(home, "poll", OPS, answer=lambda r: {"ok": "noted"}) as service:
        key = (home / KEY).read_bytes()
        (home / KEY).unlink()
        service.proof = "none"
        assert "kind" in ask(home, how={"wait": 0}), "SEC-98: no proof, and yet an answer"
        service._hello = lambda args, own=service._hello: with_key(home, key, lambda: own(args))
        service.proof = "right"
        said = ask(home)
        assert said.get("ok") == "noted", f"SEC-101: {said}"
        assert service.asked("note")[-1]["token"] == mine


LOCK = threading.Lock()


def with_key(home, key: bytes, fn):
    """`fn()` with the service key `key` in a HOME of the stand-in's own, never in the client's."""
    from acceptance import services
    with LOCK, tempfile.TemporaryDirectory() as other:
        (Path(other) / KEY).parent.mkdir(parents=True)
        (Path(other) / KEY).write_bytes(key)
        sign = services.token
        services.token = lambda _home, identity: sign(other, identity)
        try:
            return fn()
        finally:
            services.token = sign


# --- SVC-80, SVC-81 -----------------------------------------------------------------------------------------

def test_SVC_80_a_connection_that_ends_before_the_answer_fails_saying_so_and_is_not_asked_again(home):
    """SVC-80: the service goes once it has the request: the kind `failed`, naming the service and the op and saying that
    the op may have been carried out; the request was sent once."""
    with StandIn(home, "poll", OPS, answer=lambda r: None) as service:
        message = failed(ask(home), "failed", "poll", "note")
        assert re.search(r"may (already )?have been (carried out|done)", message), f"SVC-80: {message}"
        assert len(service.asked("note")) == 1, f"SVC-80: sent {len(service.asked('note'))} times"


def test_SVC_81_a_request_not_answered_in_time_ends_the_connection_and_fails_with_the_kind_timeout(home):
    """SVC-81: not answered within the time given (here 1 s, as an op's typed wrapper gives one): the kind `timeout`,
    naming the service and the op, and the connection ended; and 600 s where none is given."""
    with StandIn(home, "poll", OPS, answer=lambda r: []) as service:
        said = ask(home, how={"timeout": 1})
        failed(said, "timeout", "poll", "note")
        assert 1 <= said["took"] < 20, said
        assert len(service.asked("note")) == 1
    given = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1])\n"
                            "from interfaces.service.host.client import Client\nprint(Client('poll').timeout)", str(REPO / "src")],
                           env={**os.environ, "HOME": str(home)}, capture_output=True, text=True, timeout=60)
    assert given.returncode == 0 and float(given.stdout) == 600, f"SVC-81: {given.stdout}{given.stderr[-1000:]}"


def test_SVC_81_a_stream_has_no_limit_after_its_first_answer(home):
    """SVC-81: with 1 s for an answer, a stream's event that comes 3 s after its first answer is read all the same; a
    stream whose first answer does not come is a `timeout`."""
    def late():
        yield {"ok": "first"}
        time.sleep(3)
        yield {"event": "late"}

    class Late(list):  # what the stand-in sends, one after another, each as it comes
        def __iter__(self):
            return late()
    with StandIn(home, "poll", OPS, answer=lambda r: Late()) as service:
        said = ask(home, op="watch", args={}, stream=2, how={"timeout": 1})
        assert said.get("ok") == [{"ok": "first"}, {"event": "late"}], f"SVC-81: {said}"
        service.reply = lambda r: []
        failed(ask(home, op="watch", args={}, stream=1, how={"timeout": 1}), "timeout", "poll", "watch")


# --- the real thing -------------------------------------------------------------------------------------------

def test_SVC_08_SEC_97_the_driver_reaches_a_service_started_after_its_first_try(home):
    """SVC-08, SEC-97: the plugin data service started some seconds after the client's first try (its unit still coming
    up): the driver's call is answered by it."""
    d = Daemon(home, name=DATA, folder=data_folder())
    starting = threading.Timer(2, lambda: d.start(wait=False))
    starting.start()
    try:
        said = ask(home, DATA, "forget_run", {"run": "0a1b2c"})
        assert "ok" in said, f"SVC-08: {said}\n{d.said()}"
    finally:
        starting.join()
        d.stop()
