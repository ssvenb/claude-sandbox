"""src/services/sandbox/host/daemon.py: a run's executor and its job (JOB-02, SBX-01, SBX-04, SBX-20, SBX-26), a closing
run kept over a restart (SVC-37), a plugin's page commands and servers (SBX-22..SBX-24) and a session's holder
(SBX-27, SBX-29), over the daemon in this process; the runtime, the executors and the holder are the test's."""
import base64
import json
import sys
import threading
import time
import types
from pathlib import Path

import pytest
from support.poll import until

from acceptance.services import Executor, Hold, address_of, greeted, token
from interfaces.service.host.client import Error
from interfaces.service.host.sandbox import Client, RunSandbox
from services.sandbox.host import daemon as sandbox_daemon
from services.sandbox.host.daemon import Printed

RUN = "0a1b2c-00000001"
IDLE = ["/executor", "-I"]  # what is started as the run's executor: the test connects as it


def base(data: str) -> str:
    return base64.b64encode(data.encode()).decode()


@pytest.fixture
def sb(home, env, serve, monkeypatch):
    """`sb.start()` a daemon; `sb.open(…)` the run opened, its executor started; `sb.executor()` that one, connected;
    `sb.driver`, `sb.agent`, `sb.plugin` the run's clients."""
    monkeypatch.setattr(sandbox_daemon, "LIVE", 0.2)
    made = []
    s = types.SimpleNamespace(home=home, env=env, driver=RunSandbox(None, env), agent=RunSandbox(token(home, f"agent:a@{RUN}"), env),
                              plugin=RunSandbox(token(home, f"plugin:p@{RUN}"), env))

    def start():
        s.svc = serve(sandbox_daemon.Sandbox(), fake=s.svc.fake if hasattr(s, "svc") else None)
        return s.svc

    def executor(running=None, identity=f"executor@{RUN}"):
        made.append(Executor(home, "sandbox", identity, running))
        return made[-1]
    s.start, s.executor = start, executor
    s.open = lambda env=(), executor=IDLE, **more: s.driver.open_run(RUN, {"RUN_ID": "0a1b2c", **dict(env)}, plugins=[{"name": "p"}], agent="a",
                                                                     executor=executor, **more)
    s.record = lambda: (s.svc.store.ask("record.get", {"collection": "runs", "key": [RUN]}) or {}).get("value")
    start()
    yield s
    for one in made:
        one.close()


def closing(sb) -> threading.Thread:
    """close_run asked, in a thread: it answers once the run's job has ended."""
    asking = threading.Thread(target=sb.driver.close_run, args=(RUN,), daemon=True)
    asking.start()
    until(lambda: RUN not in sb.svc.runs)
    return asking


# --- the run's executor and its job -------------------------------------------------------------------------

def test_JOB_02_opening_a_run_starts_its_executor_with_its_token_and_has_the_runs_job_for_it(sb):
    """SVC-45: the job's tokens are the agent's and each plugin's; no process ID is kept of anything (SVC-82). SBX-32: in a container of its own (test_contained.py)."""
    sb.open({"X": "1"})
    [asked] = sb.svc.fake.of("workload.run")
    sid = sb.record()["state"]["session"]
    assert (asked["name"], asked["command"], asked["args"]) == (f"claude-sandbox-executor-{sid}", "/executor", ["-I"])
    assert [m["source"] for m in asked["mounts"]] == [{"secret": f"sandbox/{sid}-executor"}]
    assert (sb.svc.dir / "secrets" / f"{sid}-executor" / "token").read_text() == token(sb.home, f"executor@{RUN}") and token(sb.home, f"executor@{RUN}") not in json.dumps(asked)
    job = sb.executor().ok().job()
    assert (job["kind"], job["args"], job["env"]) == ("stage", [RUN], {"RUN_ID": "0a1b2c", "X": "1"})
    assert job["tokens"] == {who: token(sb.home, who) for who in (f"agent:a@{RUN}", f"plugin:p@{RUN}")} and "timeout" not in job
    record = sb.record()
    assert record["state"]["job"] == job["id"] and not [k for k in (*record, *record["state"], *record["args"]) if "pid" in k]


def test_a_run_whose_executor_cannot_start_is_not_opened(sb):
    sb.svc.fake.fails["workload.run"] = "no space left"
    with pytest.raises(Error, match="the container of the run's job executor, claude-sandbox-executor-[0-9a-f]{8}, does not start: no space left") as e:
        sb.open()
    del sb.svc.fake.fails["workload.run"]
    assert e.value.kind == "failed" and sb.svc.runs == {} and sb.record() is None
    until(lambda: not sb.svc.ending)
    sb.open()  # and may be opened after
    assert sb.executor().ok().job()["kind"] == "stage"



def test_a_run_opened_with_what_is_no_command_leaves_nothing_behind(sb):
    with pytest.raises(Error, match="executor is a command") as e:
        sb.open(executor=[])
    assert e.value.kind == "bad_request" and sb.svc.runs == {}
    time.sleep(0.5)
    assert sb.svc.ending == {}  # else a run of that id has no job ever after


def test_JOB_12_a_run_whose_job_ended_before_its_host_stages_were_done_is_not_waited_for(sb):
    sb.open()
    e = sb.executor().ok()
    job = e.job()
    assert sb.driver.host_stages(RUN, wait=0) is None
    e.tell(job, error={"kind": "failed", "message": "its executor ended"}, last=True)
    for ask in (sb.driver.host_stages, sb.driver.declarations):
        with pytest.raises(Error, match="the run's job ended before its host stages were done: its executor ended"):
            ask(RUN, wait=30)


class Leaving(dict):
    """The runs that still end, the one `opened` looks at taken out by the thread that ends it as soon as it was looked at."""

    def _went(self, key):
        if sys._getframe(2).f_code.co_name == "opened":
            self.pop(key, None)

    def get(self, key, default=None):
        found = super().get(key, default)
        self._went(key)
        return found

    def __contains__(self, key):
        found = super().__contains__(key)
        self._went(key)
        return found


def test_SBX_26_a_run_opened_again_as_the_one_before_it_is_over_is_opened(sb):
    """Regression: it was looked up again and again in what still ends, and gone from there at the second look: a KeyError."""
    sb.open()
    e = sb.executor().ok()
    job = e.job()
    asking = closing(sb)
    until(lambda: RUN in sb.svc.ending)
    sb.svc.ending = Leaving(sb.svc.ending)
    sb.open()
    assert sb.svc.ending == {} and sb.svc.runs[RUN].state["before"]["job"] == job["id"]  # else a daemon that starts then knows nothing of that job
    e.tell(job, exit=0, last=True)
    asking.join(10)
    until(lambda: sb.svc.runs[RUN].state["job"])  # and the next one's comes once it has ended
    assert sb.svc.runs[RUN].state["job"] != job["id"]


def test_a_run_whose_executor_stays_away_ends_its_job(sb):
    """JOB-12, by the service's own look."""
    sb.open()
    e = sb.executor().ok()
    e.job()
    e.close()
    until(lambda: f"executor@{RUN}" in sb.svc.jobs.away)
    sb.svc.jobs.away[f"executor@{RUN}"] = 0
    with pytest.raises(Error, match=f"its executor executor@{RUN} is gone"):
        sb.driver.host_stages(RUN, wait=30)
    assert RUN in sb.svc.runs  # the run's process says when it is over


# --- a run that closes, its job's exit hooks still to run (SBX-04) ------------------------------------------------

def test_SBX_04_a_closed_run_is_kept_until_its_job_has_ended_which_is_told_to_and_answers_close_run(sb):
    sb.open()
    e = sb.executor().ok()
    job = e.job()
    assert sb.agent.exit_wait(0) is False
    asking = closing(sb)
    assert e.said() == {"end": job["id"]} and sb.agent.exit_wait(10) is True
    record = sb.record()
    assert record == {"run": RUN, "args": {"env": {"RUN_ID": "0a1b2c"}, "plugins": [{"name": "p"}], "agent": "a", "executor": IDLE},
                      "state": {"job": job["id"], "mirror": None, "files": [], "session": record["state"]["session"]}, "closing": True}
    with pytest.raises(Error, match="its run is not open"):
        sb.plugin.pass_value("X", "1")
    assert asking.is_alive()
    e.tell(job, exit=0, last=True)
    asking.join(10)
    assert not asking.is_alive() and e.said() == {"end": True}
    until(lambda: sb.record() is None)
    assert sb.svc.ending == {}


def test_SVC_37_a_run_that_was_closing_as_the_daemon_went_is_one_for_the_next(sb):
    """Not open, and not forgotten either: its executor is taken back, not refused (JOB-13), and its job goes on asking."""
    sb.open()
    first = sb.executor().ok()
    job = first.job()["id"]
    closing(sb)
    assert first.said() == {"end": job}
    sb.svc.stop()
    first.close()
    sb.start()
    assert sb.svc.runs == {} and list(sb.svc.ending) == [RUN] and sb.record()["closing"] is True
    assert sb.executor(["another"]).first["error"]["kind"] == "refused"  # JOB-14
    back = sb.executor([job]).ok()
    assert sb.agent.exit_wait(10) is True
    assert Hold(sb.home, RUN, "sandbox").first["error"]["kind"] == "not_found"  # SVC-78
    assert back.tell(job, out=base("tidied\n")) == {"ok": None}
    back.tell(job, exit=0, last=True)
    until(lambda: sb.record() is None and sb.svc.ending == {})
    assert sb.executor([job]).first["error"]["kind"] == "refused"


def test_a_closing_run_whose_executor_never_comes_back_ends_after_the_restarts_time(sb):
    sb.open()
    first = sb.executor().ok()
    first.job()
    closing(sb)
    sb.svc.stop()
    first.close()
    sb.start()
    away = sb.svc.jobs.away
    until(lambda: away[f"executor@{RUN}"] != float("inf"))  # its time begins once the services are on the runs' networks (NET-06)
    assert away[f"executor@{RUN}"] - time.monotonic() > 20
    away[f"executor@{RUN}"] = 0
    until(lambda: sb.record() is None and sb.svc.ending == {})


def test_a_closing_run_that_ends_before_the_sessions_are_taken_back_leaves_nothing_of_its_session(sb, monkeypatch):
    """Regression: the thread that ended it died, `sessions` being None yet, and a secret of the session stayed."""
    sb.svc.stop()
    sid, value = "0badcafe", {"run": RUN, "args": {"env": {"RUN_ID": "0a1b2c"}}, "closing": True}
    sb.svc.store.ask("record.put", {"collection": "runs", "key": [RUN], "value": {**value, "state": {"session": sid}}})
    secret = sb.svc.dir / "secrets" / f"{sid}-executor"
    secret.mkdir(mode=0o700, parents=True)
    real, seen = sandbox_daemon.held.Sessions, []

    def late(*args, **more):
        [ending] = [t for t in threading.enumerate() if t.name == f"end {RUN}"]
        until(lambda: sb.svc.store.ask("record.list", {"collection": "runs"}) == [])
        ending.join(0.5)
        seen.append(secret.exists())  # nothing is tidied up before it is known which sessions there are
        return real(*args, **more)
    monkeypatch.setattr(sandbox_daemon.held, "Sessions", late)
    sb.start()
    until(lambda: not secret.exists())
    assert seen == [True]


def test_a_record_of_a_closing_run_that_is_none_is_dropped_and_the_daemon_starts(sb, capsys):
    sb.svc.stop()
    sb.svc.store.ask("record.put", {"collection": "runs", "key": [RUN], "value": {"run": RUN, "closing": True}})
    sb.start()
    assert sb.svc.ending == {} and sb.record() is None and "its record is not one of a closing run" in capsys.readouterr().err



def test_SBX_05_an_executor_that_was_away_as_its_run_closed_is_told_so_once_it_is_back(sb):
    """It is the executor that counts the exit hooks' 60 s, from that word on."""
    sb.open()
    first = sb.executor().ok()
    job = first.job()["id"]
    first.close()
    until(lambda: f"executor@{RUN}" not in sb.svc.jobs.executors)
    asking = closing(sb)
    until(lambda: RUN in sb.svc.ending and sb.svc.ending[RUN].untied.is_set())
    back = sb.executor([job]).ok()
    said = back.said(2)
    back.tell(job, exit=0, last=True)
    asking.join(10)
    assert said == {"end": job}


def test_SBX_04_a_closing_run_is_kept_as_one_before_anybody_is_told_it_is_closed(sb, monkeypatch):
    """Regression: a daemon killed right after its first refusal left the record of an open run, taken back as one."""
    sb.open()
    sb.executor().ok().job()
    seen = []
    real = sb.svc.end_jobs
    monkeypatch.setattr(sb.svc, "end_jobs", lambda run: (seen.append(sb.record()), real(run)))  # the first of closing it
    closing(sb)
    until(lambda: seen)
    assert seen[0]["closing"] is True and seen[0]["state"]["job"]


def test_SBX_14_a_run_without_an_executor_is_closed_once_its_tied_containers_are_gone(sb, monkeypatch):
    """Regression: close_run answered at once, and a daemon that stopped then never asked for their removal."""
    going, gone = threading.Event(), threading.Event()

    def ask(op, args, **how):
        if op != "workload.remove" or args["name"] != "c1":  # the sweep of mirrors as the run opens, its networks as it closes: none
            return []
        going.set()
        assert gone.wait(10)
    monkeypatch.setattr(sb.svc, "_ask", ask)
    monkeypatch.setattr(sandbox_daemon, "UNTIE", 10)
    sb.open(executor=None)
    sb.svc._tie(RUN, {"web": {"by": "plugin:p", "id": "c1"}})
    asking = closing(sb)
    assert going.wait(10)
    asking.join(0.3)
    assert asking.is_alive()
    gone.set()
    asking.join(10)
    assert not asking.is_alive() and sb.svc._tied(RUN) == {}


@pytest.mark.parametrize("restarted", [False, True], ids=["the same daemon", "the next one"])
def test_SBX_26_a_run_opened_again_has_its_job_once_the_one_before_has_ended(sb, restarted):
    sb.open()
    first = sb.executor().ok()
    old = first.job()["id"]
    closing(sb)
    assert first.said() == {"end": old}
    sb.open({"AGAIN": "1"})
    assert sb.record()["state"]["before"]["job"] == old and sb.record()["state"]["job"] is None
    if restarted:
        sb.svc.stop()
        first.close()
        sb.start()
        assert list(sb.svc.runs) == list(sb.svc.ending) == [RUN]
        first = sb.executor([old]).ok()
        assert first.said() == {"end": old}  # told again: it may not have heard
    assert first.said(0.3) is None  # no second job yet
    assert sb.agent.exit_wait(10) is True  # whoever calls as the run's agent is the earlier job
    first.tell(old, exit=0, last=True)
    until(lambda: sb.svc.runs[RUN].state.get("job"))
    until(lambda: f"executor@{RUN}" not in sb.svc.jobs.executors)
    job = sb.executor().ok().job()
    assert job["id"] != old and job["env"]["AGAIN"] == "1" and "before" not in sb.record()["state"]
    assert sb.agent.exit_wait(0) is False


# --- one run id at a time (INST-147) ------------------------------------------------------------------------------

ANOTHER = "0a1b2c-00000002"  # of the same run id, of another project


def another(sb, **more):
    return sb.driver.open_run(ANOTHER, {"RUN_ID": "0a1b2c"}, plugins=[{"name": "p"}], agent="a", executor=IDLE, **more)


def test_INST_147_a_run_is_refused_from_the_moment_another_of_its_run_id_is_open(sb):
    """Regression: only once the other's container ran: until then, while its hooks ran and its image was built, the second's hooks rewrote the home copy
    and the mirror that both have, and its end removed the mirror."""
    sb.open()
    first = sb.executor().ok()
    job = first.job()
    mirror = sb.home / ".agent-workspaces"
    sb.agent.turn("p")
    sb.plugin.workspace_mirror()
    [made] = mirror.iterdir()
    for _ in range(2):
        with pytest.raises(Error, match="the container sandbox-0a1b2c runs already: it is another run's"):
            another(sb)
        assert ANOTHER not in sb.svc.runs and f"executor@{ANOTHER}" not in sb.svc.jobs.executors
    time.sleep(0.3)
    assert made.exists() and first.said(0.1) is None and RUN in sb.svc.runs
    sb.svc.stop()
    first.close()
    sb.start()  # and by the next daemon
    with pytest.raises(Error, match="it is another run's"):
        another(sb)
    first = sb.executor([job["id"]]).ok()
    closing(sb)
    assert first.said() == {"end": job["id"]}
    another(sb)  # it has closed: its exit hooks still run, and its mirror is still to go
    assert made.exists() and sb.svc.runs[ANOTHER].state["job"] is None
    first.tell(job["id"], exit=0, last=True)
    until(lambda: sb.svc.runs[ANOTHER].state.get("job"))
    assert not made.exists()


def test_runs_that_have_no_job_may_be_open_side_by_side(sb):
    sb.open(executor=None)
    sb.driver.open_run(ANOTHER, {"RUN_ID": "0a1b2c"}, plugins=[], agent="a")
    assert set(sb.svc.runs) == {RUN, ANOTHER}


def test_INST_147_of_two_runs_of_one_run_id_that_open_at_once_one_does(sb):
    said = []

    def opening(run):
        try:
            sb.driver.open_run(run, {"RUN_ID": "0a1b2c"}, plugins=[], agent="a", executor=IDLE)
            said.append("open")
        except Error as e:
            said.append(e.kind)
    both = [threading.Thread(target=opening, args=(run,)) for run in (RUN, ANOTHER)]
    for t in both:
        t.start()
    for t in both:
        t.join(20)
    assert sorted(said) == ["open", "refused"]


def test_a_run_that_waited_for_another_of_its_run_id_and_is_closed_meanwhile_starts_no_job(sb):
    sb.open()
    first = sb.executor().ok()
    old = first.job()["id"]
    closing(sb)
    another(sb)
    sb.driver.close_run(ANOTHER)
    first.tell(old, exit=0, last=True)
    until(lambda: sb.svc.ending == {})
    time.sleep(0.3)
    assert ANOTHER not in sb.svc.stages
    another(sb)  # and the run id is free again
    until(lambda: sb.svc.runs[ANOTHER].state.get("job"))


# --- what the job prints (SBX-20) --------------------------------------------------------------------------------

def test_SBX_20_what_the_job_prints_goes_to_who_holds_the_run_all_of_it_before_close_run_answers(sb):
    sb.open()
    e = sb.executor().ok()
    job = e.job()
    e.tell(job, out=base("before anyone held it\n"))
    hold = Hold(sb.home, RUN, "sandbox").ok()
    e.tell(job, err=base("a warning\n"))
    until(lambda: hold.text("err"))
    asking = closing(sb)
    e.tell(job, out=base("tidied\n"))
    e.tell(job, exit=0, last=True)
    asking.join(10)
    assert not asking.is_alive()
    until(lambda: hold.got[-1:] == [{"end": True}])
    assert hold.text() == "before anyone held it\ntidied\n" and hold.text("err") == "a warning\n"


def parts(printed, going=lambda: True):
    return [(which, base64.b64decode(data)) for event in printed.events(going) for which, data in event.items()]


def test_what_is_printed_is_told_in_its_order_and_what_waits_is_the_last_of_it(monkeypatch):
    monkeypatch.setattr(sandbox_daemon, "KEPT", 10)
    p = Printed()
    for which, data in (("out", b"abcdef"), ("err", b"12345"), ("out", b"xyz")):
        p.add(which, data)
    p.end()
    assert p.size == 10 and parts(p) == [("out", b"ef"), ("err", b"12345"), ("out", b"xyz")]
    assert p.size == 0 and p.to is None and parts(p) == []
    p.add("out", b"0123456789ABCDEF")  # one part, longer than all that is kept
    assert parts(p) == [("out", b"6789ABCDEF")]


def test_nothing_is_cut_while_someone_listens_and_a_newer_connection_takes_over(monkeypatch):
    monkeypatch.setattr(sandbox_daemon, "KEPT", 4)
    p = Printed()
    first = p.events(lambda: True)
    p.add("out", b"1")
    assert next(first) == {"out": base("1")}
    p.add("out", b"a long line, more than is kept")
    second = p.events(lambda: True)
    assert next(second) == {"out": base("a long line, more than is kept")}
    with pytest.raises(StopIteration):
        next(first)  # the newest one's (SBX-20)
    assert p.to is not None  # and the older one's end takes nothing from it


def test_a_part_that_did_not_reach_its_connection_is_the_next_ones():
    p = Printed()
    p.add("out", b"one")
    p.add("err", b"two")
    p.end()
    gone = p.events(lambda: True)
    assert next(gone) == {"out": base("one")}
    gone.close()  # the connection went as it was sent
    assert parts(p) == [("out", b"one"), ("err", b"two")]


def test_told_waits_for_all_of_it_to_be_told_and_for_nobody_where_nobody_listens():
    p = Printed()
    p.add("out", b"x")
    began = time.monotonic()
    p.told(30)
    assert time.monotonic() - began < 10  # nobody listens
    events = p.events(lambda: True)
    next(events)
    waiting = threading.Thread(target=p.told, args=(30,))
    waiting.start()
    waiting.join(0.2)
    assert waiting.is_alive()  # on its way, not told yet
    p.end()
    assert next(events, None) is None
    waiting.join(10)
    assert not waiting.is_alive()


# --- a plugin's page commands and servers (SBX-22..SBX-24) -------------------------------------------------------------

def asked(fn, *args):
    """`fn(*args)` in a thread: `.get()` its answer, or the Error it raised."""
    said = []

    def ask():
        try:
            said.append(fn(*args))
        except Error as e:
            said.append(e)
    thread = threading.Thread(target=ask, daemon=True)
    thread.start()

    def get(within=10):
        thread.join(within)
        assert said, "it was never answered"
        return said[0]
    return types.SimpleNamespace(get=get, thread=thread)


@pytest.fixture
def paged(sb):
    """A run with a mirror, its executor connected, its job taken."""
    sb.open()
    sb.e = sb.executor().ok()
    sb.stage = sb.e.job()
    sb.agent.turn("plugin:p", "Plugin 'p'")
    assert sb.plugin.workspace_mirror() == "workspace/0a1b2c"
    [sb.mirror] = (Path(sb.home) / ".agent-workspaces").glob("*-0a1b2c")
    return sb


def test_a_running_session_is_listed_with_its_runs_mirror_and_whoever_watches_is_told_as_it_is_made(sb):
    """WEB-108: a driver sees none of the mirrors, which lie in the stack's volume: the service says whether a run has one, after a restart of its own too."""
    held = sb.svc.sessions
    mine, other = (held.start(argv=["x"], run_id=run_id)[0].id for run_id in ("0a1b2c", "ffffff"))
    sb.open(session=mine)
    sb.executor().ok().job()
    sb.agent.turn("plugin:p", "Plugin 'p'")
    said, q = held.watch()
    assert {s["id"]: s["mirror"] for s in said} == {mine: None, other: None}
    assert sb.plugin.workspace_mirror() == "workspace/0a1b2c"
    assert q.get(timeout=5) == mine and {s["id"]: s["mirror"] for s in held.list()} == {mine: "workspace/0a1b2c", other: None}
    sb.svc.stop()
    held = sb.start().sessions
    assert held.summary(mine)["mirror"] == "workspace/0a1b2c"
    with held.lock:
        held.sessions[mine].exit = 0
    assert held.summary(mine)["mirror"] is None


def test_SBX_22_a_page_command_is_a_job_of_the_runs_as_the_plugin_told_nothing_of_the_mirror(paged):
    for arg, args in ((None, ["p", "diff"]), ("x y", ["p", "diff", "x y"])):
        asking = asked(paged.driver.page_command, RUN, "p", "diff", arg)
        job = paged.e.job()
        assert (job["kind"], job["args"], job.get("input"), job["timeout"]) == ("page-command", args, None, 20)
        assert set(job["tokens"]) == {f"plugin:p@{RUN}"} and job["env"]["RUN_ID"] == "0a1b2c"
        paged.e.answer(job, {"ok": {"files": []}})
        assert asking.get() == {"files": []}
    asking = asked(paged.driver.page_command, RUN, "p", "nope")
    paged.e.answer(paged.e.job(), {"not_found": "the plugin p declares no page command nope"})
    assert asking.get().kind == "not_found" and "no page command nope" in asking.get().message


def test_SBX_22_a_page_of_a_run_that_is_not_open_a_plugin_not_in_it_or_no_mirror_runs_nothing(sb):
    def kind(fn, *args):
        with pytest.raises(Error) as e:
            fn(*args)
        return e.value.kind, e.value.message
    assert kind(sb.driver.page_command, RUN, "p", "diff") == ("not_found", f"page_command: run {RUN} is not open on the sandbox service")
    sb.open()
    e = sb.executor().ok()
    e.job()
    for ask in ((sb.driver.page_command, RUN, "q", "diff"), (sb.driver.page_server, RUN, "q")):
        assert kind(*ask)[0] == "not_found" and "did not start with the plugin q" in kind(*ask)[1]
    assert kind(sb.driver.page_command, RUN, "p", "diff") == ("not_found", f"page_command: run {RUN} has no mirror of its /workspace")
    assert kind(sb.plugin.page_command, RUN, "p", "diff")[0] == "refused"  # the driver's
    assert e.said(0.1) is None


def listens(executor, job, host="10.0.0.2") -> dict:
    """The page server of `job` says that it listens: where a driver then reaches it."""
    given = json.loads(job["input"])
    executor.tell(job, out=base(json.dumps({"host": host, "port": given["port"]}) + "\n"))
    return {"host": host, **given}


def test_SBX_23_SEC_114_a_page_server_is_started_once_and_answered_once_it_says_where_it_listens(paged):
    asking, twice = (asked(paged.driver.page_server, RUN, "p") for _ in range(2))
    job = paged.e.job()
    assert (job["kind"], job["args"], set(job["tokens"])) == ("page-server", ["p"], {f"plugin:p@{RUN}"}) and "timeout" not in job
    given = json.loads(job["input"])
    assert set(given) == {"port", "secret"} and given["port"] in sandbox_daemon.PAGE_PORTS and len(bytes.fromhex(given["secret"])) == 32
    assert paged.e.said(0.2) is None  # one for both
    where = listens(paged.e, job)
    assert asking.get() == twice.get() == paged.driver.page_server(RUN, "p") == where and paged.e.said(0.1) is None
    assert paged.record()["state"]["pages"]["p"] == {**where, "job": job["id"]}
    paged.e.tell(job, exit=0, last=True)
    again = asked(paged.driver.page_server, RUN, "p")  # it ended: another, with a secret of its own
    second = paged.e.job()
    assert second["id"] != job["id"] and json.loads(second["input"])["secret"] != given["secret"]
    assert again.thread.is_alive()
    assert listens(paged.e, second, "10.0.0.3") == again.get()


@pytest.mark.parametrize("line", ["an image is built", "[1]", "3", "null", '{"warm": true}', '{"host": "10.0.0.9"}', '{"host": "10.0.0.9", "port": "1"}', '{"host": "10.0.0.9", "port": true}', '{"host": null, "port": 1}'])
def test_SBX_23_no_other_line_of_a_page_servers_says_where_it_listens(line):
    assert sandbox_daemon._listens(line.encode()) is None and sandbox_daemon._listens(b"\xff") is None


def test_SBX_23_a_page_servers_line_counts_once_all_of_it_came_and_of_its_output_alone(paged):
    asking = asked(paged.driver.page_server, RUN, "p")
    job = paged.e.job()
    line = json.dumps({"host": "10.0.0.2", "port": 10}).encode() + b"\n"
    paged.e.tell(job, err=base(line.decode()))
    paged.e.tell(job, out=base("building\n" + line[:9].decode()))
    asking.thread.join(0.3)
    assert asking.thread.is_alive()
    paged.e.tell(job, out=base(line[9:].decode()))
    assert asking.get() == {"host": "10.0.0.2", "port": 10, "secret": json.loads(job["input"])["secret"]}


def test_SBX_23_a_page_server_that_ends_before_it_listens_fails_with_its_last_line(paged):
    asking = asked(paged.driver.page_server, RUN, "p")
    job = paged.e.job()
    paged.e.tell(job, out=base("building\n"), err=base("no space left\n\n"))
    paged.e.tell(job, exit=1, last=True)
    assert (asking.get().kind, asking.get().message) == ("failed", "p's server exited before it listened: no space left")
    asking = asked(paged.driver.page_server, RUN, "p")
    paged.e.tell(paged.e.job(), exit=7, last=True)
    assert asking.get().message.endswith("exit status 7")


@pytest.mark.parametrize("said", ["before", "after"])
def test_a_page_server_goes_on_over_a_restart_and_with_the_run(paged, said):
    """JOB-08, SBX-24: whether it said where it listens before the service went, or says so once it is back."""
    asking = asked(paged.driver.page_server, RUN, "p")
    job = paged.e.job()
    if said == "before":
        where = listens(paged.e, job)
        assert asking.get() == where
    until(lambda: (paged.record()["state"].get("pages") or {}).get("p", {}).get("job") == job["id"])  # kept only once it was handed out: a service that goes before that has it no more
    paged.svc.stop()
    paged.e.close()
    paged.start()
    back = paged.executor([paged.stage["id"], job["id"]]).ok()
    if said == "after":
        where = listens(back, job)
    assert paged.driver.page_server(RUN, "p") == where and back.said(0.1) is None
    asking = closing(paged)
    assert {json.dumps(back.said()) for _ in range(2)} == {json.dumps({"end": j["id"]}) for j in (job, paged.stage)}
    back.tell(paged.stage, exit=0, last=True)
    asking.join(10)


# --- a session's holder (SBX-27, SBX-29) --------------------------------------------------------------------------------

@pytest.fixture
def session(sb):
    """A terminal session whose holder the test is: `.id`, `.connect()` its connection, greeted, `.client` the driver's."""
    client = Client(sb.env)
    sid = client.start(argv=["x"], ui="terminal", title="t")["session"]["id"]
    made = []

    def connect(as_=None):
        made.append(greeted(address_of(sb.home, "sandbox"), token(sb.home, f"holder@{as_ or sid}")))
        return made[-1]
    yield types.SimpleNamespace(id=sid, connect=connect, client=client, svc=sb.svc)
    for one in made:
        one.close()


def test_SBX_27_a_holder_tells_what_its_process_prints_and_how_it_ends_and_is_told_what_is_typed(session):
    h = session.connect()
    assert h.call("hold_session", {"session": session.id, "end": 0}) == {"ok": {"from": 0}}
    stream = session.client.attach(session.id)
    messages = iter(stream)
    next(messages)
    h.send({"o": base("hello")})
    assert next(messages) == {"o": base("hello")}
    stream.send({"in": base("ls\r")})
    stream.send({"size": [30, 100]})
    assert h.recv() == {"event": {"have": 5}}  # the service has kept it: the holder need not
    assert [h.recv(), h.recv()] == [{"event": {"in": base("ls\r")}}, {"event": {"size": [30, 100]}}]
    session.client.stop(session.id)
    assert [h.recv(), h.recv()] == [{"event": {"eof": True}}, {"event": {"hangup": True}}]
    h.send({"exit": 3})
    assert list(messages) == [{"event": {"type": "exit", "code": 3}}, {"end": True}] and h.recv() == {"end": True}
    assert session.client.get(session.id)["exit"] == 3


def test_a_holder_that_connects_again_is_asked_for_what_was_not_heard(session):
    h = session.connect()
    h.call("hold_session", {"session": session.id, "end": 0})
    h.send({"o": base("12345")})
    s = session.svc.sessions.get(session.id)
    until(lambda: s.offset == 5)
    h.close()
    until(lambda: s.holder is None)
    session.client.stop(session.id)  # meanwhile
    h = session.connect()
    assert h.call("hold_session", {"session": session.id, "end": 9}) == {"ok": {"from": 5}}
    assert [h.recv(), h.recv()] == [{"event": {"eof": True}}, {"event": {"hangup": True}}]


def test_SBX_29_a_holder_of_a_session_not_kept_or_ended_or_anothers_is_refused(session):
    h = session.connect()
    said = h.call("hold_session", {"session": "deadbeef", "end": 0})
    assert said["error"]["kind"] == "refused" and "about session deadbeef" in said["error"]["message"]  # SVC-31
    said = session.connect("deadbeef").call("hold_session", {"session": "deadbeef", "end": 0})
    assert said["error"] == {"kind": "refused", "message": "holder@deadbeef may not call hold_session: no such session"}
    s = session.svc.sessions.get(session.id)
    held = session.connect()
    held.call("hold_session", {"session": session.id, "end": 0})
    held.close()
    until(lambda: s.holder is None and s.held)
    s.until = 0
    until(lambda: s.exit is not None)  # SBX-28: the service looks
    said = session.connect().call("hold_session", {"session": session.id, "end": 0})
    assert said["error"]["kind"] == "refused" and "has ended" in said["error"]["message"]
    assert session.client.get(session.id)["lost"] is True
