"""ORC-274, ORC-275, ORC-97, ORC-111: an ended session's event dropped, malformed triggers skipped, and
wait_sessions beside the triggers (REQUIREMENTS.md › Plugins › orchestrator › Event triggers;
SECURITY.md). The whole way, as triggering.py's fixtures (`hub`, `lead`) set it up."""
import re
import threading

from support.harness import load

T = load("drivers/orchestrator/tests/acceptance/triggering.py")  # its helpers; its fixtures through conftest.py
LEAD = T.LEAD
ORCHESTRATING = T.ORCHESTRATING
PASSED = T.PASSED
event = T.event
has = T.has
trig = T.trig


def test_ORC_274_an_ended_sessions_event_is_dropped_and_logged_without_its_message(hub):
    """ORC-274: an ended session on the event's branch with a trigger for it is sent nothing, not
    resumed, its run's record not changed by it; the orchestrator driver's log names the session's
    id, the event's name and its branch, not the message's text. A live session on that branch gets
    the event meanwhile."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Zebrafinch {number}")]},
               "reviewer": {"triggers": [trig(PASSED, "Cormorant {number}")]}})
    gone = hub.start("c2c2c2", role="coder")
    live = hub.start("c3c3c3", role="reviewer")
    hub.until(lambda: "Zebrafinch" in hub.record_file("c2c2c2").read_text(), 10)  # its triggers taken (ORC-270)
    hub.end(gone["id"])
    before = hub.record_file("c2c2c2").read_text()
    assert hub.fire([event()], lambda: has(hub.sent(live["id"]), "Cormorant")), hub.sent(live["id"])
    hub.fire([event()])
    assert hub.sent(gone["id"]) == [], f"ORC-274: the ended session was sent {hub.sent(gone['id'])}"
    assert not [x for x in hub.held.list() if x["run_id"] == "c2c2c2" and x["exit"] is None], \
        "ORC-274: the ended session was resumed"
    assert hub.record_file("c2c2c2").read_text() == before, "ORC-274: the ended session's record changed"
    lines = [line for line in hub.err().splitlines() if gone["id"] in line]
    assert [line for line in lines if PASSED in line and "fix/x" in line], \
        f"ORC-274: no log line names the session {gone['id']}, {PASSED} and fix/x: {lines}"
    assert "Zebrafinch" not in hub.err(), "ORC-274: the log has the message's text"


def test_ORC_275_malformed_entries_are_skipped_with_a_warning_naming_the_role_and_each_index(hub):
    """ORC-275: an entry that is not an object of exactly a non-empty string `event` and `message` is
    no trigger, and the log warns of it by the role's name and the entry's index; the role's other
    entries are taken."""
    hub.roles({"coder": {"triggers": [
        trig(PASSED, "Gannet first"),                                # 0: taken
        {"event": PASSED},                                           # 1: no message
        PASSED,                                                      # 2: not an object
        {"event": PASSED, "message": ""},                            # 3: an empty message
        {"event": PASSED, "message": "Gannet bad", "extra": True},   # 4: not exactly the two
        {"event": PASSED, "message": 5},                             # 5: a message that is no string
        trig(PASSED, "Gannet last"),                                 # 6: taken
    ]}}, lays=True)
    s = hub.start("c4c4c4")
    assert hub.fire([event()], lambda: len(has(hub.sent(s["id"]), "Gannet")) >= 2), hub.sent(s["id"])
    hub.fire([event(head="4444dd")], lambda: len(has(hub.sent(s["id"]), "Gannet")) >= 4, within=20)
    got = has(hub.sent(s["id"]), "Gannet")
    assert "Gannet bad" not in got and got[:2] == ["Gannet first", "Gannet last"], f"ORC-275: {got}"
    warned = [line for line in hub.err().splitlines() if "coder" in line and "trigger" in line.lower()]
    assert warned, "ORC-275: no warning names the role coder and its triggers"
    for index in (1, 2, 3, 4, 5):
        assert any(re.search(rf"\b{index}\b", line) for line in warned), f"ORC-275: index {index} not named: {warned}"
    assert not any(re.search(r"\b[06]\b", line) for line in warned), f"ORC-275: a valid entry named as malformed: {warned}"


def test_ORC_275_triggers_that_are_not_a_list_give_none_and_a_warning(hub):
    """ORC-275: a role's `triggers` that is not a list gives no trigger, and the log warns that the
    role's `triggers` is not a list."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Grebe")]}, "reviewer": {"triggers": trig(PASSED, "Puffin")}}, lays=True)
    s = hub.start("c5c5c5")
    r = hub.start("c6c6c6", role="reviewer")
    assert hub.fire([event()], lambda: has(hub.sent(s["id"]), "Grebe")), hub.sent(s["id"])
    hub.fire([event()])
    assert hub.sent(r["id"]) == [], f"ORC-275: {hub.sent(r['id'])}"
    warned = [line for line in hub.err().splitlines() if "reviewer" in line and "not a list" in line]
    assert warned, "ORC-275: no warning that the role reviewer's triggers is not a list"


def test_ORC_97_a_triggered_message_to_a_session_mid_turn_is_no_change_for_wait_sessions(hub, lead):
    """ORC-97: a triggered message (ORC-272) is a new event alone: a wait on a session mid-turn that is
    sent one, its status staying `working`, runs to its timeout and answers []."""
    hub.roles({"lead": ORCHESTRATING, "coder": {"triggers": [trig(PASSED, "Skua mid-turn")]}})
    s = hub.start("e2e2e2", parent=LEAD)
    hub.held.prompt(s["id"], "long work")
    assert hub.until(lambda: hub.held.get(s["id"])["status"] == "working", 10)
    lead.settle()
    asked = lead.send("wait_sessions", timeout=15)
    fired = []
    t = threading.Thread(target=lambda: fired.append(hub.fire([event()], lambda: has(hub.sent(s["id"]), "Skua"), within=12)))
    t.start()
    changed, failed = lead.receive(asked)
    t.join()
    assert fired == [True], f"ORC-272: the session was sent nothing during the wait: {hub.sent(s['id'])}"
    assert hub.held.get(s["id"])["status"] == "working", "the turn ended: nothing tested"
    assert (changed, failed) == ([], False), f"ORC-97: the triggered message counted as a change: {changed}"
    hub.held.tell(s["id"], {"type": "interrupt"})


def test_ORC_111_a_wait_sessions_call_wants_nothing_from_the_polling_service(hub, lead):
    """ORC-111: the orchestrator driver wants nothing for `wait_sessions`: a wait on a session of web
    (its role without triggers) leaves web unasked at the polling service."""
    hub.roles({"lead": ORCHESTRATING, "plain": {}})
    hub.start("e3e3e3", role="plain", project="shop", parent=LEAD)
    lead.settle()
    lead.tool("wait_sessions", timeout=6)
    lead.tool("list_sessions")
    lead.tool("wait_sessions", timeout=3)
    assert not [c for c in hub.world.calls("catalog", "start") if c.startswith("catalog web ")], \
        "ORC-111: a wait_sessions call had web asked about at the polling service"
