"""ORC-284, ORC-272, ORC-274, ORC-285 (with ORC-96, ORC-98): a session's branches are the branch its
run's record works on and its target branch as that record keeps it (SET-88), the default-branch mark
resolved through the project's view as the polling service last sent it; an event on either reaches
it, once per trigger; an ended one's is dropped and logged; a triggered message to an orchestrator's
own session ends its open `wait_sessions` with an empty list (REQUIREMENTS.md › Plugins › orchestrator
› Event triggers). The whole way, as triggering.py's fixtures (`hub`, `lead`) set it up.

The record's format of the target (SET-88, as the user settled it): a named target is
`"target": "<branch>"` (`{branch}` already expanded); a default-branch target is
`"target_default": true` with no `target` key; a record created before SET-88 has neither key and
matches on its own branch alone. The project's view marks the repo's default branch as the github
plugin does: an entry `{"branch": <name>, "default": true}` of its `branches`, here in the answer of
app's stand-in source `github/pulls`. Each value a message inserts is looked for as ORC-283 wraps it
(`<event-data>…</event-data>`, D())."""
import threading
import time

from support.harness import load

T = load("drivers/orchestrator/tests/acceptance/triggering.py")  # its helpers; its fixtures through conftest.py
DEFAULT = T.DEFAULT
LEAD = T.LEAD
ORCHESTRATING = T.ORCHESTRATING
PASSED = T.PASSED
FAILED = T.FAILED
event = T.event
has = T.has
trig = T.trig


def D(value):
    """`value` as the orchestrator driver inserts it into a message (ORC-283): wrapped as event data."""
    return f"<event-data>{value}</event-data>"


def view_marks(hub, *defaults, others=("dev",)):
    """App's view (its source's answer) listing `others` and `defaults`, each of the latter marked as the
    repo's default branch; refreshed and given a moment, so that the polling service has sent it."""
    branches = [{"branch": b, "date": None} for b in others] + [{"branch": b, "date": None, "default": True} for b in defaults]
    hub.world.answer("app", "github", "pulls", {"lists": [{"title": "pulls", "items": [{"title": "x", "url": "u"}]}],
                                                "branches": branches})
    hub.fire([])
    time.sleep(1)


def test_ORC_284_ORC_272_an_event_on_the_named_target_branch_reaches_the_session(hub):
    """ORC-284, ORC-272: a session on fix/x whose record keeps `"target": "integ/a"` is sent the trigger's
    message for an event on integ/a, as for one on fix/x; a session whose target is integ/b is not."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Tern {branch}")]}})
    s = hub.start("a7a7a7", branch="fix/x", target="integ/a")
    other = hub.start("a7a7a8", branch="fix/z", target="integ/b")
    assert hub.fire([event(branch="integ/a")], lambda: has(hub.sent(s["id"]), f"Tern {D('integ/a')}")), \
        f"ORC-284, ORC-272: the event on its target branch integ/a did not reach it: {hub.sent(s['id'])}"
    assert hub.fire([event(branch="fix/x")], lambda: has(hub.sent(s["id"]), f"Tern {D('fix/x')}")), \
        f"ORC-284: the event on its own branch fix/x no longer reaches it: {hub.sent(s['id'])}"
    assert hub.sent(other["id"]) == [], f"ORC-284: a session of another target got it: {hub.sent(other['id'])}"


def test_ORC_284_the_default_branch_mark_is_the_branch_the_projects_view_marks_default(hub):
    """ORC-284: a record marking the target as the default branch (`"target_default": true`): the
    session gets an event on main, the branch app's view marks `default`, and none on dev, a branch
    the view lists unmarked."""
    hub.roles({"coder": {"triggers": [trig(FAILED, "Shag {branch}")]}})
    s = hub.start("a8a8a8", branch="fix/x", target=DEFAULT)
    view_marks(hub, "main")
    assert hub.fire([event(FAILED, branch="main")], lambda: has(hub.sent(s["id"]), f"Shag {D('main')}")), \
        f"ORC-284: the event on the view's default branch main did not reach it: {hub.sent(s['id'])}"
    hub.fire([event(FAILED, branch="dev")])
    assert not has(hub.sent(s["id"]), f"Shag {D('dev')}"), f"ORC-284: an event on dev reached it: {hub.sent(s['id'])}"


def test_ORC_284_the_default_branch_is_the_one_of_the_view_last_sent(hub):
    """ORC-284: the view as the polling service last sent it: once app's view marks trunk in place of
    main, an event on trunk reaches the default-branch session and one on main no longer does."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Smew {branch} {head}")]}})
    s = hub.start("a9a9a9", branch="fix/x", target=DEFAULT)
    view_marks(hub, "main", others=("dev", "trunk"))
    assert hub.fire([event(branch="main", head="0001")], lambda: has(hub.sent(s["id"]), f"Smew {D('main')}")), \
        f"ORC-284: the event on main, then the default branch, did not reach it: {hub.sent(s['id'])}"
    view_marks(hub, "trunk", others=("dev", "main"))
    assert hub.fire([event(branch="trunk", head="0002")], lambda: has(hub.sent(s["id"]), f"Smew {D('trunk')}")), \
        f"ORC-284: the event on trunk, the default branch of the view last sent, did not reach it: {hub.sent(s['id'])}"
    hub.fire([event(branch="main", head="0003")])
    assert not has(hub.sent(s["id"]), "0003"), f"ORC-284: main, no longer the default branch, still matched: {hub.sent(s['id'])}"


def test_ORC_284_a_view_marking_no_default_branch_or_two_leaves_the_own_branch_alone(hub):
    """ORC-284: where the view marks no branch, or more than one, as the default branch, the
    default-branch session's branches are its own alone: an event on main, the default branch until
    then, reaches it no more, while one on its own branch still does."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Eider {branch} {head}")]}})
    s = hub.start("b9b9b9", branch="fix/x", target=DEFAULT)
    view_marks(hub, "main")
    assert hub.fire([event(branch="main", head="0101")], lambda: has(hub.sent(s["id"]), f"Eider {D('main')}")), \
        f"ORC-284: the event on the view's default branch main did not reach it: {hub.sent(s['id'])}"
    for marked, head in (((), "0102"), (("main", "trunk"), "0103")):
        view_marks(hub, *marked, others=("dev",) if marked else ("dev", "main"))
        assert hub.fire([event(branch="fix/x", head=head)], lambda: has(hub.sent(s["id"]), f"{D('fix/x')} {D(head)}")), \
            f"ORC-284: the event on its own branch did not reach it: {hub.sent(s['id'])}"
        hub.fire([event(branch="main", head=head + "m")])
        assert not has(hub.sent(s["id"]), head + "m"), \
            f"ORC-284: with the view marking {list(marked) or 'no branch'} as default, main still matched: {hub.sent(s['id'])}"


def test_ORC_284_a_record_with_no_target_matches_on_its_own_branch_alone(hub):
    """ORC-284: a record keeping no target (created before SET-88: neither `target` nor `target_default`)
    matches on the branch it works on alone: an event on main, the view's default branch, reaches a
    default-branch session beside it but not this one; one on its own branch reaches it."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Scaup {branch}")]}})
    old = hub.start("c9c9c9", branch="fix/x", target=None)
    marked = hub.start("c9c9ca", branch="fix/y", target=DEFAULT)
    view_marks(hub, "main")
    assert hub.fire([event(branch="main")], lambda: has(hub.sent(marked["id"]), f"Scaup {D('main')}")), \
        f"ORC-284: the event on main did not reach the default-branch session: {hub.sent(marked['id'])}"
    assert not has(hub.sent(old["id"]), f"Scaup {D('main')}"), f"ORC-284: a record of no target matched main: {hub.sent(old['id'])}"
    assert hub.fire([event(branch="fix/x")], lambda: has(hub.sent(old["id"]), f"Scaup {D('fix/x')}")), hub.sent(old["id"])


def test_ORC_272_where_its_own_branch_is_its_target_each_message_is_sent_once(hub):
    """ORC-272: once for each matching trigger, also where its own branch is its target branch: a
    session on integ/a whose target is integ/a is sent the very messages a session on fix/y with the
    target integ/a is sent for the same events, in the same order (two triggers of the event's name),
    neither twice."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Loon one {head}"), trig(PASSED, "Loon two {head}")]}})
    same = hub.start("d9d9d9", branch="integ/a", target="integ/a")
    aimed = hub.start("d9d9da", branch="fix/y", target="integ/a")
    assert hub.fire([event(branch="integ/a", head="0201")], lambda: len(has(hub.sent(aimed["id"]), "Loon")) >= 2), \
        f"ORC-272, ORC-284: the session targeting integ/a was sent nothing: {hub.sent(aimed['id'])}"
    hub.world.emits("app", "github", "pulls", events=[], declared=T.DECLARED)
    time.sleep(3)  # the deliveries under way done
    got, control = has(hub.sent(same["id"]), "Loon"), has(hub.sent(aimed["id"]), "Loon")
    assert got == control, f"ORC-272: not each message once where its own branch is its target: {got} vs {control}"
    assert [t.splitlines()[0] for t in got[:2]] == [f"Loon one {D('0201')}", f"Loon two {D('0201')}"], got


def test_ORC_274_an_ended_sessions_event_on_its_target_branch_is_dropped_and_logged(hub):
    """ORC-274, ORC-284: an ended session whose target is integ/a, with a trigger for the event, is sent
    nothing for an event on integ/a, and the log names its id, the event's name and integ/a, not the
    message's text; a live session on integ/a gets it meanwhile."""
    hub.roles({"coder": {"triggers": [trig(PASSED, "Brant {number}")]},
               "reviewer": {"triggers": [trig(PASSED, "Garganey {number}")]}})
    gone = hub.start("e9e9e9", role="coder", branch="fix/x", target="integ/a")
    live = hub.start("e9e9ea", role="reviewer", branch="integ/a")
    hub.until(lambda: "Brant" in hub.record_file("e9e9e9").read_text(), 10)  # its triggers taken (ORC-270)
    hub.end(gone["id"])
    assert hub.fire([event(branch="integ/a")], lambda: has(hub.sent(live["id"]), "Garganey")), hub.sent(live["id"])
    assert hub.sent(gone["id"]) == [], f"ORC-274: the ended session was sent {hub.sent(gone['id'])}"
    lines = [line for line in hub.err().splitlines() if gone["id"] in line]
    assert [line for line in lines if PASSED in line and "integ/a" in line], \
        f"ORC-274: no log line names the ended session {gone['id']}, {PASSED} and its target integ/a: {lines}"
    assert "Brant" not in hub.err(), "ORC-274: the log has the message's text"


def test_ORC_284_an_orchestrators_session_matches_its_own_branches_never_its_sessions(hub):
    """ORC-284: the orchestrator's own session (run LEAD, group work's run on app as role lead, on integ/l, its target the default
    branch) is sent the message of an event on main, the view's default branch, and none for an event
    on fix/c, the branch of a session it started, which gets that one."""
    hub.roles({"lead": {**ORCHESTRATING, "triggers": [trig(FAILED, "Lead heard {branch}")]},
               "coder": {"triggers": [trig(FAILED, "Coder heard {branch}")]}})
    mine = hub.start(LEAD, role="lead", branch="integ/l", target=DEFAULT, group="work")
    child = hub.start("f9f9f9", role="coder", branch="fix/c", target="integ/l", parent=LEAD)
    view_marks(hub, "main")
    assert hub.fire([event(FAILED, branch="main")], lambda: has(hub.sent(mine["id"]), f"Lead heard {D('main')}")), \
        f"ORC-284: the orchestrator's session was not sent the event on its target, the default branch: {hub.sent(mine['id'])}"
    assert hub.fire([event(FAILED, branch="fix/c")], lambda: has(hub.sent(child["id"]), f"Coder heard {D('fix/c')}")), \
        hub.sent(child["id"])
    assert not has(hub.sent(mine["id"]), "fix/c"), \
        f"ORC-284: the orchestrator's session was matched on its session's branch fix/c: {hub.sent(mine['id'])}"


def test_ORC_285_ORC_96_ORC_98_a_triggered_message_to_the_orchestrators_session_ends_its_wait_with_an_empty_list(hub, lead):
    """ORC-285, ORC-96, ORC-98: while the orchestrator's `wait_sessions` (timeout 60 s) is open on a
    session it started that stays idle, a triggered message sent to the orchestrator's own session
    (an event on its branch integ/l) has the wait answer at once, with an empty list, not at its
    timeout."""
    hub.roles({"lead": {**ORCHESTRATING, "triggers": [trig(FAILED, "Wigeon {branch}")]}, "coder": {}})
    mine = hub.start(LEAD, role="lead", branch="integ/l", target=DEFAULT, group="work")
    hub.start("a0a0a0", role="coder", branch="fix/w", parent=LEAD)
    lead.settle()
    began = time.monotonic()
    asked = lead.send("wait_sessions", timeout=60)
    sent_at, over = [], threading.Event()

    def arrived():
        if not sent_at and has(hub.sent(mine["id"]), "Wigeon"):
            sent_at.append(time.monotonic())
        return bool(sent_at) and over.is_set()
    # The event comes again each second until the wait has answered: the first may be there before the wait is open, which it then ends not
    t = threading.Thread(target=lambda: hub.fire([event(FAILED, branch="integ/l")], arrived, within=40))
    t.start()
    changed, failed = lead.receive(asked)
    answered = time.monotonic()
    over.set()
    t.join()
    assert sent_at, f"ORC-272: the orchestrator's session was not sent the triggered message: {hub.sent(mine['id'])}"
    assert answered - began < 50, \
        f"ORC-285: the wait ran to its timeout ({answered - began:.0f} s) after the triggered message to the orchestrator's session"
    assert answered - sent_at[0] < 10, f"ORC-285: answered {answered - sent_at[0]:.0f} s after the message, not at once"
    assert (changed, failed) == ([], False), f"ORC-285, ORC-98: not an empty list: {changed}"
