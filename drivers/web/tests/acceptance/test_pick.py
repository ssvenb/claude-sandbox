"""Acceptance: REQUIREMENTS.md › Web UI › Session chat, WEB-218: which model or effort picks the web UI server takes: those the session's agent lists as the sandbox service has the session when the pick
comes, not as the server last heard of it.

The server is this process's (tests/support's `chat`), its chats on the stand-in run.sh; it hears of what becomes of a session where it follows the session daemon (`sessions.sync()`, as a running server does
all the time), which nothing here has it do: so what the service has and what the server has heard are apart, as they are for a moment on every machine, and for longer on a slow one."""
import json
import threading
import urllib.error
import urllib.request

import pytest
from acceptance import entered
from acceptance.services import SANDBOX, ask, until
from support.web import configured

import main
from domain import state


@pytest.fixture
def base(chat, tmp_path, monkeypatch, executing):
    configured(tmp_path, monkeypatch)
    entered.lay(chat.daemon.home, tmp_path)
    monkeypatch.setenv("HOME", str(chat.daemon.home))
    executing()
    server = main.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    state.sessions.clear()


def asked(base, path, body, method="PUT"):
    """(the answer's status, its body)."""
    req = urllib.request.Request(base + path, json.dumps(body).encode(), method=method, headers={"Origin": base, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as said:
            return said.status, json.load(said)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def ready(chat, base) -> tuple[str, dict]:
    """A chat whose agent is ready, as the service has it: its id, and what the service has of what its agent offers."""
    status, s = asked(base, "/api/sessions", {"project": "proj", "kind": "run"}, "POST")
    assert status < 300, f"no chat is started: {status} {s}"
    has = {}

    def there():
        said = ask(chat.daemon.home, "get", {"id": s["id"]}, name=SANDBOX[1])
        has.update((said.get("ok") or {}).get("info") or {})
        return "models" in has
    assert until(there, 20, 0.02), f"its agent never was ready: {has}"
    return s["id"], has


@pytest.mark.parametrize("what", ["model", "effort"])
def test_WEB_218_a_pick_right_after_ready_is_taken_though_the_server_has_not_heard_of_it_yet(chat, base, what):
    """WEB-218, WEB-216: the agent has just said that it is ready, on what it lists; the server has not heard yet: a model or an effort it lists is taken, the agent runs on it, and the session has it."""
    sid, _ = ready(chat, base)
    with state.lock:
        assert not state.sessions[sid].info.get("models"), "the check itself: the server has heard of it already"
    status, said = asked(base, f"/api/sessions/{sid}/{what}", {"id": "opus"} if what == "model" else {"level": "high"})
    assert status == 200, f"WEB-218: refused with {status}: {said}"
    wanted = {"model": "opus", "effort": "high"}[what]
    assert until(lambda: ask(chat.daemon.home, "get", {"id": sid}, name=SANDBOX[1])["ok"]["info"].get(what) == wanted, 10), f"WEB-216: the agent was not told of the {what}"


@pytest.mark.parametrize("what", ["model", "effort"])
def test_WEB_218_a_pick_of_what_the_agent_does_not_list_is_refused_whatever_the_server_has_heard(chat, base, what):
    """WEB-218: one the agent does not list is refused with 400, and leaves the session's model and effort as they were, also where the server goes by what it heard before: an agent that listed it once and lists it no more."""
    sid, has = ready(chat, base)
    with state.lock:  # as heard from an agent of before
        state.sessions[sid].info = {**has, "models": [{"id": "gpt-5"}], "efforts": ["ultra"]}
    status, said = asked(base, f"/api/sessions/{sid}/{what}", {"id": "gpt-5"} if what == "model" else {"level": "ultra"})
    assert status == 400, f"WEB-218: answered {status}: {said}"
    now = ask(chat.daemon.home, "get", {"id": sid}, name=SANDBOX[1])["ok"]["info"]
    assert (now.get("model"), now.get("effort")) == (has.get("model"), has.get("effort")), f"WEB-218: changed all the same: {now}"
