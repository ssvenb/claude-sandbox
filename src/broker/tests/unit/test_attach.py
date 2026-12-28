"""src/broker/sandbox_api.py: an attached container (RTM-16) and watched ones (RTM-15), Docker stood in for by what decides here:
it logs a piece at its newline, at 16 KiB or at the program's end, and shows one at once to who is attached already."""
import importlib.util
import queue
import threading
import time
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("sandbox_api", Path(__file__).resolve().parents[2] / "sandbox_api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)
CID = "c" * 64


class Container:
    """A container that prints what the test says, as Docker has it."""
    owner = 7

    def __init__(self):
        self.lock = threading.Lock()
        self.log, self.pending, self.live, self.following = [], {"out": b"", "err": b""}, [], []
        self.code, self.ended, self.said = None, threading.Event(), []

    def _logged(self, which, data):
        self.log.append((which, data))
        for q in self.following:
            q.put((which, data))

    def prints(self, data, which="out"):
        with self.lock:
            for q in self.live:
                q.put((which, data))
            held = self.pending[which] + data
            while (n := held.find(b"\n") + 1) or len(held) >= 16384:
                n = n if 0 < n <= 16384 else 16384
                self._logged(which, held[:n])
                held = held[n:]
            self.pending[which] = held

    def ends(self, code=0):
        with self.lock:
            for which, held in self.pending.items():
                if held:
                    self._logged(which, held)
            self.pending = {"out": b"", "err": b""}
            self.code = code
            for q in self.live + self.following:
                q.put(None)
        self.ended.set()

    # --- what sandbox_api asks of its docker ---
    def engine_socket(self):
        return f"/nonexistent/{id(self)}"

    def docker_inspect(self, cid):
        return {"State": {"Running": self.code is None}}

    def engine(self, method, path, body=None, timeout=300):
        self.said.append(path)
        return 200, None

    def run(self, argv):
        self.said.append(argv)

    def restarted(self):
        """The process that recorded it is another now: its connections ended, what it held in memory is gone."""
        with self.lock:
            for q in self.live + self.following:
                q.put(None)
            self.live, self.following = [], []
        assert until(lambda: not api.RECORDERS or self.code is not None)
        api.RECORDERS.clear()


class Opened:
    """api.Opened on a Container."""

    def __init__(self, docker, cid, method, path, headers=None):
        self.docker, self.path, self.q, self.sent = docker, path, queue.Queue(), []
        self.conn = self.raw = self  # .conn.raw.sendall
        with docker.lock:
            if "stdout=1" in path:
                if path.startswith("/logs"):
                    for piece in docker.log:
                        self.q.put(piece)
                over = docker.code is not None or "follow=0" in path
                if over:
                    self.q.put(None)
                else:
                    (docker.following if path.startswith("/logs") else docker.live).append(self.q)

    def answer(self):
        return self

    def read(self):
        self.docker.ended.wait(30)
        return b'{"StatusCode": %d}' % self.docker.code

    def output(self, tty):
        while (piece := self.q.get()) is not None:
            yield piece

    def sendall(self, data):
        self.docker.said.append(data)

    def close(self):
        self.q.put(None)


@pytest.fixture
def container(monkeypatch):
    monkeypatch.setattr(api, "Opened", Opened)
    monkeypatch.setattr(api, "RECORDERS", {})
    monkeypatch.setattr(api.Recorder, "SETTLED", 0.1, raising=False)
    return Container()


class Reader:
    """An attachment read by a thread: `.text(which)`, `.said`, `.error`, `.over`."""

    def __init__(self, docker, out=0, err=0):
        self.a = api.Attachment(docker, CID, {k: n for k, n in (("out", out), ("err", err)) if n}, False)  # one left out is 0
        self.said, self.error, self.over = [], None, threading.Event()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for one in self.a:
                self.said.append(one)
        except Exception as e:  # noqa: BLE001
            self.error = e
        self.over.set()

    def text(self, *which):
        return b"".join(v for one in list(self.said) for k, v in one.items() if k in (which or ("out", "err")))


def until(test, within=5):
    end = time.monotonic() + within
    while time.monotonic() < end and not test():
        time.sleep(0.005)
    return test()


def started(container):
    api.record(container, CID, False, True)
    return container


def test_a_prompt_without_a_newline_comes_at_once_whether_printed_before_or_after_the_attachment(container):
    started(container).prints(b"hello\nname? ")
    first = Reader(container)
    assert until(lambda: first.text() == b"hello\nname? ")
    container.prints(b"again? ")
    assert until(lambda: first.text().endswith(b"again? "))
    second = Reader(container, len(b"hello\nna"))
    assert until(lambda: second.text() == b"me? again? ")
    container.ends(3)
    assert first.over.wait(5) and second.over.wait(5) and first.said[-1] == second.said[-1] == {"exit": 3}


def test_what_is_older_than_what_is_kept_comes_from_the_log_and_a_piece_that_waits_there_from_what_was_kept(container, monkeypatch):
    monkeypatch.setattr(api.Recorder, "KEPT", 64)
    started(container)
    for n in range(100):
        container.prints(b"line %02d\n" % n)
    container.prints(b"a prompt on the other output", "err")
    for n in range(100, 200):  # until the prompt is older than what is kept, and still in no log
        container.prints(b"line %02d\n" % n)
    until(lambda: api.RECORDERS and next(iter(api.RECORDERS.values())).total == sum(len(b"line %02d\n" % n) for n in range(200)) + 28)
    whole = b"".join(b"line %02d\n" % n for n in range(200))
    for start in (0, 5, 700):
        r = Reader(container, start)
        assert until(lambda: len(r.text()) >= len(whole) + 28 - start), len(r.text())
        assert r.text("out") == whole[start:] and r.text("err") == b"a prompt on the other output"
        r.a.close()
    late = Reader(container, len(whole), 28)
    container.prints(b"!")
    assert until(lambda: late.text() == b"!")


def test_a_reader_that_falls_behind_what_is_kept_loses_and_doubles_nothing_of_either_output(container, monkeypatch):
    """Regression: its place was one count for both, and the log has them in another order."""
    monkeypatch.setattr(api.Recorder, "KEPT", 256)
    started(container)
    a = api.Attachment(container, CID, {"out": 0, "err": 0}, False)
    got, reading = {"out": b"", "err": b""}, iter(a)
    want = {"out": b"", "err": b""}
    for n in range(400):
        for which, piece in (("err", b"e%03d " % n), ("out", b"o%03d\n" % n), ("err", b"\n" if n % 3 == 0 else b"")):
            if piece:
                container.prints(piece, which)
                want[which] += piece
        if n % 50 == 0:  # it reads a little, now and then
            for k, v in next(reading).items():
                got[k] += v
    container.ends()
    for one in reading:
        for k, v in one.items():
            if k != "exit":
                got[k] += v
    assert got == want


def test_after_a_restart_an_attachment_has_the_log_then_all_of_it_from_the_first_newline_on(container):
    started(container).prints(b"one\npend")
    container.restarted()
    r = Reader(container)
    assert until(lambda: r.text() == b"one\n")  # what waits for its newline is in nobody's hands but Docker's
    time.sleep(0.1)
    container.prints(b"ing")
    container.prints(b" line\nprompt? ")
    assert until(lambda: r.text() == b"one\npending line\nprompt? "), r.text()
    container.prints(b"more")
    container.prints(b"an error", "err")  # whose place in its output is not known yet
    assert until(lambda: r.text("out").endswith(b"prompt? more"))
    container.ends(0)
    assert r.over.wait(5) and r.text("out") == b"one\npending line\nprompt? more" and r.text("err") == b"an error" and r.said[-1] == {"exit": 0}


# A piece on one output that waits for its newline, the other output's line in between: Docker logs `E` before `ab`.
BEHIND = [("out", b"a"), ("err", b"E\n"), ("out", b"b\n")]
SINCE = ["nothing else", "more than is kept was printed", "its process was started again", "it ended and was let go of", "both",
         "it was started again before the rest was printed"]


@pytest.mark.parametrize("since", SINCE)
@pytest.mark.parametrize("out, err", [(1, 0), (0, 0), (1, 1), (0, 2), (3, 1), (3, 2)])
def test_an_attachment_resumed_behind_a_piece_that_waited_for_its_newline_has_the_rest_of_each_output(container, monkeypatch, since, out, err):
    """Regression: its place was one count of both, taken in the order they were printed and applied to Docker's log, which has them in
    another: one byte came twice and another never."""
    monkeypatch.setattr(api.Recorder, "KEPT", 64)
    started(container)
    first = Reader(container)
    container.prints(b"a")
    assert until(lambda: first.text("out") == b"a")  # a service has it, and goes
    first.a.close()
    if since == SINCE[-1]:
        container.restarted()
    for which, data in BEHIND[1:]:
        container.prints(data, which)
    whole = {"out": b"ab\n", "err": b"E\n"}
    if since == SINCE[1]:
        for n in range(40):
            container.prints(b"line %03d\n" % n)
            whole["out"] += b"line %03d\n" % n
    if api.RECORDERS:
        assert until(lambda: next(iter(api.RECORDERS.values())).count == {k: len(v) for k, v in whole.items()})
    if since in ("its process was started again", "both"):
        container.restarted()
    if since in ("it ended and was let go of", "both"):
        container.ends(5)
        until(lambda: all(r.over for r in api.RECORDERS.values()))
        api.RECORDERS.clear()
    r = Reader(container, out, err)
    assert until(lambda: (r.text("out"), r.text("err")) == (whole["out"][out:], whole["err"][err:])), r.said
    container.prints(b"x\n", "err") if container.code is None else None
    assert r.over.wait(5) if container.code is not None else until(lambda: r.text("err").endswith(b"x\n"))
    assert (r.text("out"), r.text("err").removesuffix(b"x\n")) == (whole["out"][out:], whole["err"][err:]), r.said


def test_after_a_restart_a_prompt_comes_at_once_though_lines_were_printed_all_the_while(container):
    """Regression: the live stream found its place only where nothing was logged as it was opened."""
    started(container)
    container.restarted()
    stop, n = threading.Event(), [0]

    def busy():
        while not stop.is_set():
            container.prints(b"the same line\n")
            n[0] += 1
            time.sleep(0.002)
    printing = threading.Thread(target=busy)
    printing.start()
    r = Reader(container)
    time.sleep(0.5)
    stop.set()
    printing.join()
    container.prints(b"name? ")
    whole = b"the same line\n" * n[0] + b"name? "
    assert until(lambda: r.text() == whole, 3), (len(r.text()), len(whole), r.text()[-30:])
    container.prints(b"again? ")
    assert until(lambda: r.text() == whole + b"again? ", 1)


def test_after_a_restart_dots_after_a_newline_come_as_they_are_printed(container):
    started(container).prints(b"wait")
    container.restarted()
    r = Reader(container, 4)  # it had these
    time.sleep(0.1)
    container.prints(b"ing\n")
    for _ in range(60):
        container.prints(b".")
        time.sleep(0.005)
    assert until(lambda: r.text() == b"ing\n" + b"." * 60, 3), r.text()


def test_a_log_that_lags_behind_the_live_stream_misplaces_nothing(container, monkeypatch):
    """Docker's log follows later than usual: the last line it has is not the live stream's last."""
    started(container)
    container.restarted()
    real = Container._logged
    late: queue.Queue = queue.Queue()
    monkeypatch.setattr(Container, "_logged", lambda self, which, data: late.put((time.monotonic() + 0.5, (which, data))))

    def logs():
        while True:
            when, piece = late.get()
            time.sleep(max(0.0, when - time.monotonic()))
            with container.lock:
                real(container, *piece)
    threading.Thread(target=logs, daemon=True).start()
    r = Reader(container)
    time.sleep(0.1)
    container.prints(b"one\n")
    container.prints(b"two\nname? ")
    assert until(lambda: r.text() == b"one\ntwo\nname? ", 5), r.text()


def test_a_container_that_ends_as_it_is_attached_to_has_all_of_its_log_read(container, monkeypatch):
    """Regression: the live stream refused, the log was not read either."""
    started(container).prints(b"last words")
    container.restarted()
    real = Opened.answer

    def answer(self):
        if self.path.startswith("/attach"):
            container.ends(4)
            raise api.DockerFailed("container is not running")
        return real(self)
    monkeypatch.setattr(Opened, "answer", answer)
    r = Reader(container)
    assert r.over.wait(5) and r.text() == b"last words" and r.said[-1] == {"exit": 4}, (r.said, r.error)


def test_a_count_beyond_what_was_printed_is_waited_for_and_holds_the_other_output_up_in_nothing(container):
    started(container)
    r = Reader(container, 3, 0)
    container.prints(b"abc")
    container.prints(b"E", "err")
    assert until(lambda: r.text() == b"E")
    container.prints(b"d")
    assert until(lambda: r.text("out") == b"d")
    container.ends()
    past = Reader(container, 9, 9)
    assert past.over.wait(5) and past.said == [{"exit": 0}]


def test_an_ended_container_nobody_recorded_is_read_from_its_log(container):
    container.prints(b"all of it")
    container.ends(9)
    r = Reader(container, 4)
    assert r.over.wait(5) and r.text() == b"of it" and r.said[-1] == {"exit": 9}


def test_closing_ends_an_attachment_and_nothing_else(container):
    started(container)
    one, other = Reader(container), Reader(container)
    one.a.close()
    assert one.over.wait(5) and one.error is None and one.said == []
    container.prints(b"on")
    assert until(lambda: other.text() == b"on") and not container.ended.is_set()


def test_what_it_is_sent_goes_to_the_container_and_what_is_none_is_refused_without_it(container):
    a = api.Attachment(started(container), CID, {"out": 0, "err": 0}, False)
    a.send({"in": b"typed"})
    a.send({"size": [40, 120]})
    a.send({"signal": 10})
    assert container.said == [b"typed", f"/containers/{CID}/resize?h=40&w=120", ["kill", "--signal", "10", CID]]
    for word in ({"eof": True}, {"in": "text s3cret"}, {"size": [0, 1]}, {"signal": 9}, {"in": b"s3cret", "eof": 1}, {}, "s3cret", {"signal": True}):
        with pytest.raises(api.Refused, match="takes one of in") as e:
            a.send(word)
        assert "s3cret" not in str(e.value)
    a.close()
    a.send({"in": b"late"})
    assert b"late" not in container.said


# --- watching (RTM-15) --------------------------------------------------------------------------------------------

class Watched(api.Watch):
    """A watch told `events` in place of Docker's; the containers are `docker`'s."""

    def __init__(self, docker, events):
        self.docker, self.labels, self.closed, self.known, self.over = docker, {}, False, {}, threading.Event()
        self.events = type("Events", (), {"readline": lambda _: events.pop(0) if events else b""})()
        self.conn = type("Conn", (), {"hang_up": lambda _: None})()


class There:
    """Containers by id, as `docker inspect` has them."""
    owner = 7

    def __init__(self, **states):
        self.states = states

    def docker_inspect(self, cid):
        if cid not in self.states:
            raise api.NoSuchContainer("No such container")
        status, started, code = self.states[cid]
        return {"Id": cid, "Name": f"/{cid}", "State": {"Status": status, "Running": status == "running", "StartedAt": started, "ExitCode": code}}

    def listed(self, a):
        return [api.container(self.docker_inspect(c), 7) for c in self.states if c in ("a", "b")]


def told(watch) -> list:
    """What it says until its Docker does no more, which is an error (RTM-15)."""
    said = []
    with pytest.raises(api.DockerFailed, match="stopped telling"):
        for one in watch:
            said.append(one)
    return said


def event(action, cid, **said):
    import json
    return json.dumps({"Action": action, "Actor": {"ID": cid, "Attributes": {"name": cid, **said}}, "time": 1}).encode()


def test_a_watch_tells_what_happened_since_its_list_and_nothing_twice():
    there = There(a=("running", "t1", 0), b=("exited", "t1", 4), new=("running", "t2", 0))
    watch = Watched(there, [event("start", "a"), event("die", "b", exitCode="4"),  # of before the list
                            event("create", "new"), event("start", "new"), event("die", "a", exitCode="5"), event("destroy", "a"), event("destroy", "gone")])
    said = told(watch)
    assert [c["id"] for c in said[0]] == ["a", "b"]
    assert [(k, v if isinstance(v, str) else (v["id"], v["exit"])) for one in said[1:] for k, v in one.items()] == [
        ("started", ("new", None)), ("ended", ("a", 5)), ("removed", "a")]


def test_a_container_gone_before_it_was_looked_at_is_told_of_all_the_same():
    watch = Watched(There(), [event("create", "x", **{"claude-sandbox.y": "1", "other": "2"}), event("start", "x", **{"claude-sandbox.y": "1"}),
                              event("die", "x", exitCode="3"), event("destroy", "x")])
    assert [next(iter(one)) for one in told(watch)[1:]] == ["started", "ended", "removed"]
    watch = Watched(There(), [event("create", "x", **{"claude-sandbox.y": "1", "other": "2"}), event("start", "x", **{"claude-sandbox.y": "1"}),
                              event("die", "x", exitCode="3")])
    ended = told(watch)[-1]["ended"]
    assert (ended["name"], ended["exit"], ended["state"], ended["labels"]) == ("x", 3, "exited", {"claude-sandbox.y": "1"})
