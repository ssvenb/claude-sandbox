"""Acceptance: DELETE /api/sessions/<id> answers promptly (WEB-104, WEB-296: deleting a session; CI's
board teardown, issue #510): on a session that has already ended, and again on one already deleted,
the server answers within a few seconds, not after a ~40 s wait. Through the HTTP endpoint of the board
of web/tests/e2e/conftest.py (`board`), its run RUN recorded on its machine as run.sh keeps it."""
import json
import time
import urllib.error
import urllib.request

import pytest

from support.browser import RUN

PROMPT = 5  # seconds: a delete is answered well within this


@pytest.fixture(autouse=True)
def recorded_run(board, recorded):
    recorded(RUN, "--project", "proj", "--role", "coder", "--branch", "feat/prompt")


def call(board, method, path):
    req = urllib.request.Request(board.base + path, b"" if method == "POST" else None, method=method)
    try:
        urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e:
        return e.code
    return 200


def timed_delete(board, sid):
    start = time.monotonic()
    status = call(board, "DELETE", f"/api/sessions/{sid}")
    return status, time.monotonic() - start


def ended(board, s):
    call(board, "POST", f"/api/sessions/{s['id']}/stop")
    for _ in range(100):
        st = json.load(urllib.request.urlopen(board.base + "/api/state"))
        if any(x["id"] == s["id"] and x["exit"] is not None for x in st["sessions"]):  # ended, not merely idle
            return
        time.sleep(0.1)
    raise AssertionError(f"session {s['id']} did not end")


def test_WEB_104_deleting_an_ended_session_answers_promptly(board):
    """WEB-104/WEB-296: DELETE of a session that has ended is answered within PROMPT seconds."""
    s = board.resume()
    ended(board, s)
    status, took = timed_delete(board, s["id"])
    assert took < PROMPT, f"DELETE of an ended session took {took:.1f} s (status {status})"


def test_WEB_104_deleting_an_already_deleted_session_answers_promptly(board):
    """WEB-104/WEB-296: a second DELETE of a session already deleted is answered within PROMPT seconds."""
    s = board.resume()
    ended(board, s)
    timed_delete(board, s["id"])
    status, took = timed_delete(board, s["id"])
    assert took < PROMPT, f"DELETE of an already deleted session took {took:.1f} s (status {status})"
