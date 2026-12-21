"""ORC-270, ORC-282: a session's triggers as at its start, and each event delivered at most once, kept in
its run's record across restarts (REQUIREMENTS.md › Plugins › orchestrator › Event triggers;
SECURITY.md). The whole way, as triggering.py's fixtures (`hub`, `lead`) set it up."""
import time

from support.harness import load

T = load("drivers/orchestrator/tests/acceptance/triggering.py")  # its helpers; its fixtures through conftest.py
APPROVED = T.APPROVED
PASSED = T.PASSED
event = T.event
has = T.has
trig = T.trig


def test_ORC_270_triggers_are_kept_as_at_start_in_the_runs_record_across_an_edit_and_a_restart(hub):
    """ORC-270: a session's triggers are its role's when it started, kept in its run's record: an
    edit of the role afterwards, and a restart of the delegation service, do not change them."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Quail before {head}")]}})
    s = hub.start("a4a4a4")
    assert hub.until(lambda: "Quail before" in hub.record_file("a4a4a4").read_text(), 15), \
        f"ORC-270: the session's triggers are not in its run's record: {hub.record_file('a4a4a4').read_text()}"
    hub.roles({"coder": {"triggers": [trig(PASSED, "Quail after {head}")]}})
    assert hub.fire([event(head="1111aa")], lambda: has(hub.sent(s["id"]), "Quail")), hub.sent(s["id"])
    hub.restart()
    assert hub.fire([event(head="2222bb")], lambda: len(has(hub.sent(s["id"]), "Quail")) >= 2), hub.sent(s["id"])
    got = has(hub.sent(s["id"]), "Quail")
    assert all(t.startswith("Quail before") for t in got), f"ORC-270: the edited role's trigger was sent: {got}"


def test_ORC_270_a_resumed_session_takes_its_roles_triggers_as_they_are_then(hub):
    """ORC-270: a session resumed after the role was edited has the edited triggers."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Rail old")]}})
    s = hub.start("a5a5a5")
    time.sleep(2)
    hub.end(s["id"])
    hub.roles({"coder": {"triggers": [trig(PASSED, "Rail new")]}})
    r = hub.resume("a5a5a5")
    assert hub.fire([event(head="3333cc")], lambda: has(hub.sent(r["id"]), "Rail")), hub.sent(r["id"])
    assert has(hub.sent(r["id"]), "Rail") == ["Rail new"], f"ORC-270: {hub.sent(r['id'])}"


def test_ORC_282_the_same_event_is_delivered_once_and_its_key_kept_in_the_record(hub):
    """ORC-282: the same event (its name, number and head) sent by the polling service again and
    again reaches the session once; its key is in the session's run's record."""
    hub.roles({"coder": {"triggers": [trig(APPROVED, "Avocet {head}")]}})
    s = hub.start("d2d2d2")
    assert hub.fire([event(APPROVED, head="abc123")], lambda: has(hub.sent(s["id"]), "Avocet")), hub.sent(s["id"])
    hub.fire([event(APPROVED, head="abc123")])
    time.sleep(1)
    assert len(has(hub.sent(s["id"]), "Avocet")) == 1, f"ORC-282: {has(hub.sent(s['id']), 'Avocet')}"
    rec = hub.record_file("d2d2d2").read_text()
    assert APPROVED in rec and "abc123" in rec, f"ORC-282: the event's key is not in the run's record: {rec}"


def test_ORC_282_another_head_or_another_number_is_another_event(hub):
    """ORC-282: the key holds the number and the head: a new head, or another pull request's number,
    is delivered again; an event without a number is keyed by its branch."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Curlew {head}")]}})
    s = hub.start("d3d3d3")
    one = event(head="aaaa01")
    assert hub.fire([one], lambda: len(has(hub.sent(s["id"]), "Curlew")) >= 1), hub.sent(s["id"])
    assert hub.fire([one, event(head="aaaa02")], lambda: len(has(hub.sent(s["id"]), "Curlew")) >= 2), hub.sent(s["id"])
    assert hub.fire([one, event(head="aaaa02"), event(number=8, head="aaaa02")],
                    lambda: len(has(hub.sent(s["id"]), "Curlew")) >= 3), hub.sent(s["id"])
    bare = {"name": PASSED, "branch": "fix/x", "fields": {"head": "aaaa03"}}
    assert hub.fire([bare], lambda: len(has(hub.sent(s["id"]), "Curlew")) >= 4), hub.sent(s["id"])
    hub.fire([one, event(head="aaaa02"), event(number=8, head="aaaa02"), bare])
    assert len(has(hub.sent(s["id"]), "Curlew")) == 4, f"ORC-282: {has(hub.sent(s['id']), 'Curlew')}"


def test_ORC_282_an_event_delivered_is_not_delivered_again_after_either_service_restarts(hub):
    """ORC-282: the key kept in the run's record holds across a restart of the delegation service
    and of the polling service (which then sends the current state's events again, POLL-41)."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Dunlin {head}")]}})
    s = hub.start("d4d4d4")
    old = event(head="bbbb01")
    assert hub.fire([old], lambda: has(hub.sent(s["id"]), "Dunlin bbbb01") or has(hub.sent(s["id"]), "Dunlin")), \
        hub.sent(s["id"])
    hub.restart()
    assert hub.fire([old, event(head="bbbb02")], lambda: has(hub.sent(s["id"]), "bbbb02")), \
        f"the restarted delegation service delivered nothing: {hub.sent(s['id'])}"
    hub.served.stop()
    hub.served.start()
    assert hub.fire([old, event(head="bbbb02"), event(head="bbbb03")], lambda: has(hub.sent(s["id"]), "bbbb03")), \
        f"nothing delivered after the polling service restarted: {hub.sent(s['id'])}"
    got = has(hub.sent(s["id"]), "Dunlin")
    assert len(got) == 3, f"ORC-282: an event was delivered again after a restart: {got}"
