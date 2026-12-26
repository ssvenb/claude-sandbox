"""ORC-270, ORC-272: a session's triggers as at its start, kept in its run's record across restarts,
and each event delivered each time it comes, nothing of it kept in that record (REQUIREMENTS.md › Plugins › orchestrator › Event triggers;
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
    edit of the role afterwards, and a restart of the orchestrator driver, do not change them."""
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
    assert hub.until(lambda: "Rail old" in hub.record_file("a5a5a5").read_text(), 15), \
        f"ORC-270: the session's triggers are not in its run's record: {hub.record_file('a5a5a5').read_text()}"
    hub.end(s["id"])
    hub.roles({"coder": {"triggers": [trig(PASSED, "Rail new")]}})
    r = hub.resume("a5a5a5")
    assert hub.fire([event(head="3333cc")], lambda: has(hub.sent(r["id"]), "Rail")), hub.sent(r["id"])
    # ORC-272: fire's source repeats the event each refresh, each repeat delivered: only which triggers counts
    assert set(has(hub.sent(r["id"]), "Rail")) == {"Rail new"}, f"ORC-270: {hub.sent(r['id'])}"


def test_ORC_272_the_same_event_emitted_again_reaches_the_session_again(hub):
    """ORC-272: the same event (name, branch and fields, e.g. a second ci-passed on the same head
    commit) sent by the polling service twice reaches the session twice."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Avocet {head}")]}})
    s = hub.start("d2d2d2")
    same = event(head="abc123")
    assert hub.fire([same], lambda: has(hub.sent(s["id"]), "abc123")), hub.sent(s["id"])
    hub.fire([same], lambda: len(has(hub.sent(s["id"]), "abc123")) >= 2, within=20)
    got = has(hub.sent(s["id"]), "abc123")
    assert len(got) >= 2, f"ORC-272: the same event emitted again was not delivered again: {got}"


def test_ORC_272_the_same_event_is_delivered_again_after_either_service_restarts(hub):
    """ORC-272: an event delivered before reaches the session again when it comes again after a
    restart of the orchestrator driver and the delegation service and after one of the polling service."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Dunlin {head}")]}})
    s = hub.start("d4d4d4")
    old = event(head="bbbb01")
    count = lambda: len(has(hub.sent(s["id"]), "bbbb01"))  # noqa: E731
    assert hub.fire([old], lambda: count() >= 1), hub.sent(s["id"])
    n = count()
    hub.restart()
    assert hub.fire([old], lambda: count() > n, within=20), \
        f"ORC-272: the event was not delivered again after the orchestrator driver restarted: {hub.sent(s['id'])}"
    n = count()
    hub.served.stop()
    hub.served.start()
    assert hub.fire([old], lambda: count() > n, within=20), \
        f"ORC-272: the event was not delivered again after the polling service restarted: {hub.sent(s['id'])}"


def test_ORC_272_nothing_of_a_delivered_event_is_kept_in_the_runs_record(hub):
    """ORC-272: after an event is delivered, the session's run's record holds nothing of it (no key:
    neither its head nor its number)."""
    hub.roles({"coder": {"triggers": [trig(APPROVED, "Curlew")]}})
    s = hub.start("d3d3d3")
    assert hub.until(lambda: "Curlew" in hub.record_file("d3d3d3").read_text(), 15), \
        f"ORC-270: the session's triggers are not in its run's record: {hub.record_file('d3d3d3').read_text()}"
    before = hub.record_file("d3d3d3").read_text()
    assert hub.fire([event(APPROVED, number=4242, head="feedface99")],
                    lambda: has(hub.sent(s["id"]), "Curlew")), hub.sent(s["id"])
    time.sleep(2)
    rec = hub.record_file("d3d3d3").read_text()
    assert "feedface99" not in rec and "4242" not in rec, \
        f"ORC-272: the run's record keeps the delivered event: {rec}"
    assert rec.count(APPROVED) == before.count(APPROVED), f"ORC-272: the record gained the event's name: {rec}"
