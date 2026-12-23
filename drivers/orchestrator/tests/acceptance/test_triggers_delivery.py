"""ORC-269, ORC-271, ORC-272, ORC-111: an event delivered to the live sessions on its branch, and the
projects the orchestrator driver wants for it (REQUIREMENTS.md › Plugins › orchestrator › Event triggers;
SECURITY.md). The whole way, as triggering.py's fixtures (`hub`, `lead`) set it up."""
import time

from support.harness import load

T = load("drivers/orchestrator/tests/acceptance/triggering.py")  # its helpers; its fixtures through conftest.py
APPROVED = T.APPROVED
PASSED = T.PASSED
PUSHED = T.PUSHED
event = T.event
has = T.has
trig = T.trig
worker_pids = T.worker_pids
alive = T.alive


def test_ORC_271_ORC_272_an_event_reaches_a_session_on_its_branch_with_no_orchestrator_run_open(hub):
    """ORC-271: the orchestrator driver watches every session of the sandbox service, here one the
    web UI started, with no orchestrator run open, and subscribes to its project; ORC-272: the
    event's trigger's message is sent to it through the sandbox service's prompt."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Pelican: CI went green")]}})
    s = hub.start("a1a1a1")
    assert hub.fire([event()], lambda: has(hub.sent(s["id"]), "Pelican")), \
        f"ORC-271, ORC-272: the session on fix/x was sent nothing for {PASSED}: {hub.sent(s['id'])}"
    assert hub.sent(s["id"])[0] == "Pelican: CI went green"


def test_ORC_272_only_live_sessions_of_the_events_project_on_its_branch_get_it(hub):
    """ORC-272: each live session of the event's project whose run's record works on the event's
    branch gets it; one on another branch, and one of another project on the same branch, do not."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Heron sent")]}})
    on = hub.start("b1b1b1", branch="fix/x")
    also = hub.start("b2b2b2", branch="fix/x")
    other_branch = hub.start("b3b3b3", branch="fix/y")
    other_project = hub.start("b4b4b4", branch="fix/x", project="blog")
    assert hub.fire([event()], lambda: has(hub.sent(on["id"]), "Heron") and has(hub.sent(also["id"]), "Heron")), \
        f"ORC-272: both sessions on app's fix/x must get it: {hub.sent(on['id'])}, {hub.sent(also['id'])}"
    hub.fire([event()])
    assert hub.sent(other_branch["id"]) == [], "ORC-272: a session on another branch got it"
    assert hub.sent(other_project["id"]) == [], "ORC-272: a session of another project got it"


def test_ORC_272_the_branch_is_the_one_the_runs_record_works_on(hub):
    """ORC-272, SET-82: a session started with no branch works on its run's own branch, which its
    record keeps; an event on that branch reaches it."""
    hub.roles({"coder": {"triggers": [trig(PUSHED, "Ibis pushed")]}})
    s = hub.start("c1c1c1", branch="")
    own = "claude-code/20261221-c1c1c1"
    assert hub.fire([event(PUSHED, branch=own)], lambda: has(hub.sent(s["id"]), "Ibis")), \
        f"ORC-272: the event on the branch its record works on ({own}) did not reach it: {hub.sent(s['id'])}"


def test_ORC_272_each_matching_trigger_is_sent_in_the_order_of_the_triggers(hub):
    """ORC-272: the message of each of the session's triggers whose `event` is the event's name, in
    the order of its triggers; a trigger of another event's name is not sent."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Kestrel one"), trig(APPROVED, "Kestrel other"),
                                      trig(PASSED, "Kestrel two")]}})
    s = hub.start("d1d1d1")
    assert hub.fire([event()], lambda: len(has(hub.sent(s["id"]), "Kestrel")) >= 2), hub.sent(s["id"])
    got = has(hub.sent(s["id"]), "Kestrel")
    assert got[:2] == ["Kestrel one", "Kestrel two"], f"ORC-272: not both, in their order: {got}"
    assert "Kestrel other" not in got, f"ORC-272: another event's trigger was sent: {got}"


def test_ORC_272_a_session_mid_turn_is_sent_the_message_at_once(hub):
    """ORC-272: at once through `held.prompt`, whether the session is idle or mid-turn: a session
    busy with a turn that runs until interrupted gets the message while it is still working."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Magpie now")]}})
    s = hub.start("e1e1e1")
    hub.held.prompt(s["id"], "long work")
    assert hub.until(lambda: hub.held.get(s["id"])["status"] == "working", 10)
    assert hub.fire([event()], lambda: has(hub.sent(s["id"]), "Magpie"), within=30), \
        f"ORC-272: a session mid-turn was sent nothing: {hub.sent(s['id'])}"
    assert hub.held.get(s["id"])["status"] == "working", "the turn ended before: nothing tested"
    hub.held.tell(s["id"], {"type": "interrupt"})


def test_ORC_269_a_session_with_no_role_or_a_role_without_triggers_gets_nothing(hub):
    """ORC-269: a role without `triggers`, and a session with no role, has none: neither is sent
    anything for an event on its branch, while a session of a role with a trigger for it is."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Osprey")]}, "plain": {"briefing": "Work."}})
    s = hub.start("f1f1f1")
    plain = hub.start("f2f2f2", role="plain")
    none = hub.start("f3f3f3", role="")
    assert hub.fire([event()], lambda: has(hub.sent(s["id"]), "Osprey")), hub.sent(s["id"])
    hub.fire([event()])
    assert hub.sent(plain["id"]) == [] and hub.sent(none["id"]) == [], \
        f"ORC-269: {hub.sent(plain['id'])}, {hub.sent(none['id'])}"


def test_ORC_271_ORC_111_it_wants_a_project_while_a_live_session_has_triggers_and_none_without(hub):
    """ORC-271, ORC-111: a project with a live session whose triggers are not empty (blog) is wanted,
    naming no interval: its source runs at its own 5 s in one job worker kept for the want (POLL-37),
    and once that session ended the want ends (the worker with it); a project whose live sessions
    have no triggers (web) is never asked about."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Plover")]}, "plain": {}})
    s = hub.start("a2a2a2", project="blog")
    hub.start("a3a3a3", role="plain", project="web")
    assert hub.until(lambda: worker_pids(hub.world, "blog"), 20), \
        "ORC-271: blog, with a live session with triggers, was never wanted (no call of its source)"
    began = len(hub.world.calls("source", "start"))
    time.sleep(11)
    blog_calls = [c for c in hub.world.calls("source", "start")[began:] if c.startswith("source blog ")]
    assert len(blog_calls) <= 3, f"ORC-111: blog polled more often than its own 5 s ({len(blog_calls)} calls in 11 s)"
    pids = set(worker_pids(hub.world, "blog"))
    assert len(pids) == 1, f"ORC-271: blog's source was not wanted throughout (a worker per call: {pids})"
    assert not [c for c in hub.world.calls("catalog", "start") if c.startswith("catalog web ")], \
        "ORC-111: web, whose live session has no triggers, was asked about"
    hub.end(s["id"])
    [pid] = pids
    assert hub.until(lambda: not alive(pid), 20), "ORC-111: blog is still wanted after its one triggered session ended"
