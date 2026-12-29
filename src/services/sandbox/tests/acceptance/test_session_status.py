"""Acceptance tests of a chat session's status while a question of its agent's is open (REQUIREMENTS.md, SBX-61): `question` until it is answered or dismissed or the agent waits on it no more, whoever sends a prompt meanwhile and whatever the
agent's bridge reports. The test is in the place of the session's holder and of the bridge behind it (test_prompts.py's `hand`), and says what chat-wire.mjs's `questions()` says: `ask` with the question's id as it is asked, `asked` with that id
once it is settled, a `status` after each. The status is read where a driver reads it: `get`, `list`, `snapshot`, and what `attach` and `watch` tell."""
import contextlib
import itertools
import json

import pytest

from support.harness import load
from acceptance.services import SANDBOX, address_of, greeted, token, until

prompts = load("src/services/sandbox/tests/acceptance/test_prompts.py")
hand = prompts.hand  # the fixture

QUESTIONS = [{"question": "Which database?", "header": "Storage", "multi": False, "options": [{"label": "SQLite", "description": "One file."}, {"label": "Postgres", "description": "A server."}]}]
MARKS = itertools.count(1)

# How a prompt comes from each sender: a person's from the page, with a nonce; another agent's and a trigger's as the driver passes them on, without.
SENDERS = {"a person": {"text": "one more thing", "nonce": "n-1"}, "another agent": {"text": "a word from the orchestrator"}, "an event's trigger": {"text": "CI has finished on your branch: success"}}


def says(one, it, *events) -> str:
    """The bridge says these events, and the service has taken them all, in their order: a notice said after them is in the conversation. Its text."""
    mark = f"mark {next(MARKS)}"
    for event in (*events, {"type": "notice", "level": "info", "text": mark}):
        it.emit(**event)
    assert until(lambda: any(e.get("text") == mark for e in one.snapshot()["events"]), 10, 0.02), f"the check itself: the service has not taken {events}"
    return mark


def status(state: str) -> dict:
    return {"type": "status", "state": state}


def asks(one, it, *ids) -> None:
    """The agent works, and asks these questions."""
    says(one, it, status("working"), *(e for i in ids for e in ({"type": "ask", "id": i, "questions": QUESTIONS}, status("question"))))
    assert statuses(one) == {"question"}, "the check itself: a question was asked"


def statuses(one) -> set:
    """The session's status in each answer that gives it: one alone, where they agree."""
    [listed] = [s for s in one.ask("list")["ok"] if s["id"] == one.id]
    whole = one.snapshot()
    return {one.ask("get", id=one.id)["ok"]["status"], listed["status"], whole["status"], whole["session"]["status"]}


def answer(one, question: str, **how) -> None:
    said = one.ask("tell", id=one.id, command={"type": "answer", "id": question, **how})
    assert "ok" in said, said


@pytest.mark.parametrize("sender", SENDERS)
def test_SBX_61_a_prompt_sent_while_a_question_is_open_leaves_the_status_at_question(hand, sender):
    """SBX-61: a question is open and a prompt is sent: the status is `question` before the agent has the prompt, and once its bridge has it and reports `working`; the prompt goes to the agent all the same (SBX-44)."""
    one, _, it = hand()
    asks(one, it, "q1")
    one.prompt(**SENDERS[sender])
    assert statuses(one) == {"question"}, f"SBX-61: {sender} sent a prompt while the question is open: {statuses(one)}"
    [line] = it.given(1)
    assert line["text"] == SENDERS[sender]["text"], line
    says(one, it, {"type": "got", "n": line["n"]}, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: the agent has the prompt of {sender}, and the question is open: {statuses(one)}"


def test_SBX_61_who_follows_the_session_is_told_no_other_status_while_the_question_is_open(hand):
    """SBX-61: a page that is attached and a list that is watched are told `question` alone while a prompt is sent and the bridge reports `working` and `idle`."""
    one, _, it = hand()
    asks(one, it, "q1")
    with contextlib.closing(greeted(address_of(one.home, SANDBOX[1]), token(one.home, "driver"))) as page, \
            contextlib.closing(greeted(address_of(one.home, SANDBOX[1]), token(one.home, "driver"))) as watching:
        assert "ok" in page.call("attach", {"id": one.id}) and "ok" in watching.call("watch", {})
        one.prompt("one more thing")
        mark = says(one, it, status("working"), status("idle"))
        one.ask("tell", id=one.id, command={"type": "model", "id": "last"})  # a change of the summary, by which the watched list has all of before
        page.sock.settimeout(10)
        watching.sock.settimeout(10)
        told = []
        while not told or told[-1].get("text") != mark:
            told.append(prompts.event_of(page.recv()))
        listed = []
        while not listed or listed[-1].get("info", {}).get("model") != "last":
            said = watching.recv()
            assert said, f"the stream ended: {listed}"
            said = said.get("event", said)
            if said.get("session", {}).get("id") == one.id:
                listed.append(said["session"])
    assert {e["state"] for e in told if e.get("type") == "status"} <= {"question"}, f"SBX-61: an attached page is told {told}"
    assert {s["status"] for s in listed} == {"question"}, f"SBX-61: a watched list is told {[s['status'] for s in listed]}"


@pytest.mark.parametrize("reported", ["working", "idle"])
def test_SBX_61_whatever_status_the_bridge_reports_it_is_question_while_the_question_is_open(hand, reported):
    """SBX-61: no prompt is sent; the bridge reports another status after its question, or never reported `question` at all."""
    one, _, it = hand()
    says(one, it, status(reported), {"type": "ask", "id": "q1", "questions": QUESTIONS})
    assert statuses(one) == {"question"}, f"SBX-61: a question is open, last reported {reported} before it: {statuses(one)}"
    says(one, it, status("question"), status(reported))
    assert statuses(one) == {"question"}, f"SBX-61: a question is open, {reported} reported after it: {statuses(one)}"


@pytest.mark.parametrize("how", ["answered", "dismissed", "no longer waited on"])
def test_SBX_61_once_the_question_is_settled_the_status_is_what_the_bridge_reports(hand, how):
    """SBX-61: `question` only while it is open. A prompt was sent meanwhile; then the question is answered or dismissed, or the agent stops waiting on it (interrupted) with no answer given: the status goes on as the bridge reports it, and is `question` again with the next question."""
    one, _, it = hand()
    asks(one, it, "q1")
    one.prompt("one more thing")
    says(one, it, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: not settled yet: {statuses(one)}"
    if how == "answered":
        answer(one, "q1", answers={"Which database?": "SQLite"})
    elif how == "dismissed":
        answer(one, "q1", cancel=True)
    else:
        one.ask("tell", id=one.id, command={"type": "interrupt"})
    says(one, it, {"type": "asked", "id": "q1"}, status("working"))
    assert statuses(one) == {"working"}, f"SBX-61: {how}, and the agent works: {statuses(one)}"
    one.prompt("and another")
    assert statuses(one) == {"working"}, f"SBX-61: {how}, and a prompt sent: {statuses(one)}"
    says(one, it, status("idle"))
    assert statuses(one) == {"idle"}, f"SBX-61: {how}, and the turn is over: {statuses(one)}"
    asks(one, it, "q2")
    one.prompt("a third")
    assert statuses(one) == {"question"}, f"SBX-61: the next question is open: {statuses(one)}"


def test_SBX_61_of_two_open_questions_the_one_left_keeps_the_status_at_question(hand):
    """SBX-61: two questions are open; the first is answered, whereupon the bridge reports `working`: the second is still open. Then that one is answered too."""
    one, _, it = hand()
    asks(one, it, "q1", "q2")
    answer(one, "q1", answers={"Which database?": "SQLite"})
    says(one, it, {"type": "asked", "id": "q1"}, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: the second question is open: {statuses(one)}"
    one.prompt("one more thing")
    assert statuses(one) == {"question"}, f"SBX-61: the second question is open, and a prompt sent: {statuses(one)}"
    answer(one, "q2", answers={"Which database?": "Postgres"})
    says(one, it, {"type": "asked", "id": "q2"}, status("working"))
    assert statuses(one) == {"working"}, f"SBX-61: both are answered: {statuses(one)}"


@pytest.mark.parametrize("how", ["killed", "stopped"])
def test_SBX_61_a_question_stays_open_through_a_restart_of_the_service(hand, sandbox, how):
    """SBX-61: the service is killed or stopped while the question is open and a prompt was sent, and started again: the status is `question`, also after the next prompt and the bridge's `working`; once answered, what the bridge reports."""
    one, connect, it = hand()
    asks(one, it, "q1")
    one.prompt("before")
    says(one, it, status("working"))
    it.have(it.sent)
    sandbox.kill() if how == "killed" else sandbox.stop()
    it.wire.close()
    sandbox.start()
    it = connect()
    assert statuses(one) == {"question"}, f"SBX-61: the service was {how} while the question is open: {statuses(one)}"
    one.prompt("after")
    says(one, it, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: the service was {how}, then a prompt sent: {statuses(one)}"
    answer(one, "q1", answers={"Which database?": "SQLite"})
    says(one, it, {"type": "asked", "id": "q1"}, status("working"))
    assert statuses(one) == {"working"}, f"SBX-61: answered after the service was {how}: {statuses(one)}"


def test_SBX_61_a_question_stays_open_through_a_restart_after_more_events_than_a_conversation_keeps(hand, sandbox):
    """SBX-61: 20,500 more events come while the question is open, more than the 20,000 that the service keeps of a conversation, and then it is stopped, whereupon it saves what it has of the session, and started again: the status is `question`, also after a prompt and the bridge's `working`; once the question is settled, what the bridge reports."""
    one, connect, it = hand()
    asks(one, it, "q1")
    notices = (prompts.bridge.RS + json.dumps({"type": "notice", "level": "info", "text": "more"}) + "\n").encode() * 500
    for _ in range(41):
        it.sent += len(notices)
        it.prints(notices)
    it.have(it.sent, within=60)
    says(one, it, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: 20,500 events later the question is open: {statuses(one)}"
    it.have(it.sent)
    sandbox.stop()
    it.wire.close()
    sandbox.start()
    it = connect()
    assert statuses(one) == {"question"}, f"SBX-61: 20,500 events later the service was stopped while the question is open: {statuses(one)}"
    one.prompt("one more thing")
    says(one, it, status("working"))
    assert statuses(one) == {"question"}, f"SBX-61: then a prompt was sent: {statuses(one)}"
    answer(one, "q1", answers={"Which database?": "SQLite"})
    says(one, it, {"type": "asked", "id": "q1"}, status("working"))
    assert statuses(one) == {"working"}, f"SBX-61: then the question was answered: {statuses(one)}"
