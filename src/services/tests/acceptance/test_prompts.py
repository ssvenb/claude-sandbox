"""Acceptance tests of a prompt on its way to the agent (REQUIREMENTS.md › Services › The sandbox service, SBX-44, SBX-45), for part 4.3b1 of stage 4, and of one not delivered to a run that is resumed in a terminal (SBX-52), for step 1 of part 4.3b2: accepted, it reaches the session's agent exactly once and in order, whatever goes on the
way (the service stopped, killed or started again; a connection cut at each hop: driver to service, service to holder, the run's process to the service, which has the agent's container's input), or it is marked as not delivered and handed
to the resumed run. The faults are made to fall where a prompt could be lost, and over and over, not waited for.

The two ends settle it between them (ARCHITECTURE.md, A prompt on its way to the agent): what the service sends and takes for confirmed is tried with the test in the holder's place (Hand); the whole way with real holders, runs and
stand-in bridges (acceptance/bridge.py), one that confirms and one of before this part, which gets what it got then: each line once, without a number, and never again. What these tests pin beside that text:

    a `user` event           {"type": "user", "id", "text", …, "queued": true}: not confirmed yet; {"type": "sent", "id"} to whoever listens once it is
    not delivered            the event keeps "undelivered": true in place of `queued`; {"type": "undelivered", "id"} to whoever listens, before the `exit`
    a prompt that cannot be kept   the driver's `prompt` is answered with an error, and nothing of it goes on"""
import base64
import contextlib
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from support.harness import REPO, load

from acceptance import bridge, sealed
from acceptance.services import ADDRESSES, BLOCKS, ENVIRONMENT, SANDBOX, STATE, Block, Daemon, address_of, addresses, alive, ask, end_strays, greeted, kill_each, needs_services, strays, token, until, value_of

holders = load("src/services/tests/acceptance/test_session_holders.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")
PNG = "iVBORw0KGgo="


class Chat:
    """A chat session of the service in `home`, started by the driver: its process a stand-in bridge (`how` as bridge.argv has it), or `argv`."""

    def __init__(self, home, folder: Path, name: str = "c", argv=None, env=None, run_id="0a1b2c", held: tuple = (), **how):
        self.home, self.name, self.folder, self.run_id = home, name, folder, run_id
        self.notes = folder / f"{name}-{time.monotonic_ns()}.notes"
        for what in held:
            Path(f"{self.notes}.{what}").touch()
        said = self.ask("start", argv=argv or bridge.argv(self.notes, **how), cwd=str(folder), ui="chat", run_id=run_id, key=f"p/{name}", **({"env": env} if env else {}))
        assert "ok" in said and said["ok"]["new"], said
        self.id = said["ok"]["session"]["id"]

    def ask(self, op: str, **args):
        return ask(self.home, op, args, name=SANDBOX[1])

    def ready(self, within: float = 30) -> "Chat":
        assert until(lambda: self.snapshot()["ready"], within, 0.05), f"the bridge is not ready: {self.snapshot()['events'][-3:]}"
        return self

    def prompt(self, text: str, **more) -> None:
        said = self.ask("prompt", id=self.id, text=text, **more)
        assert "ok" in said, f"the service did not accept {text!r}: {said}"

    def snapshot(self) -> dict:
        return self.ask("snapshot", id=self.id)["ok"]

    def users(self) -> list:
        return [e for e in self.snapshot()["events"] if e["type"] == "user"]

    def says(self, what: str, text: str = "") -> None:
        """What the bridge finds beside its notes: hold, boot, end."""
        Path(f"{self.notes}.{what}").write_text(text)

    def goes_on(self, what: str) -> None:
        Path(f"{self.notes}.{what}").unlink()

    @property
    def took(self) -> list:
        return bridge.took(self.notes)

    def prompts(self) -> list:
        """`.took` less the sandbox's own word to an agent that was stopped in its turn."""
        return [text for text in self.took if not text.startswith("<session-resumed>")]

    def has(self, texts: list, within: float = 40, steady: float = 1) -> None:
        """The agent has just these prompts, in this order, none twice, and `steady` seconds later still."""
        until(lambda: len(self.took) >= len(texts), within, 0.05)
        time.sleep(steady)
        assert self.took == texts, f"SBX-44: the agent has {self.took}, not {texts}; its bridge heard {bridge.said(self.notes)[-12:]}"

    def terminal(self) -> dict:
        """The run resumed in a terminal, as run.sh --resume starts one: the new session's summary; its process says each line it is given, into `<notes>.typed`."""
        file = f"{self.notes}.typed"
        said = self.ask("start", argv=[sys.executable, "-uc", f"import sys\nprint('up')\nfor line in sys.stdin:\n    open({file!r}, 'a').write(line)\n    if line.strip() == 'bye': break"],
                        cwd=str(self.folder), ui="terminal", run_id=self.run_id, key=f"p/{self.name}", size=[24, 80])
        assert "ok" in said and said["ok"]["new"], said
        return said["ok"]["session"]

    def typed(self) -> str:
        file = Path(f"{self.notes}.typed")
        return file.read_text() if file.exists() else ""

    def ended(self, within: float = 40) -> dict:
        assert until(lambda: self.ask("get", id=self.id)["ok"]["exit"] is not None, within, 0.1), "the session goes on"
        return self.snapshot()


@pytest.fixture
def chat(sandbox, tmp_path):
    made = []

    def start(name="c", **how) -> Chat:
        made.append(Chat(sandbox.home, tmp_path, name, **how))
        return made[-1]
    yield start
    if sandbox.proc is None or not sandbox.answers():
        sandbox.start()
    for one in made:
        with contextlib.suppress(OSError, AssertionError):
            one.ask("remove", id=one.id)
    for pid in strays(os.environ[ADDRESSES]):
        with contextlib.suppress(OSError):  # one that ends meanwhile
            if b"holder.py" in Path(f"/proc/{pid}/cmdline").read_bytes():
                os.kill(pid, signal.SIGCONT)


def holder_of(session: str) -> int:
    """The process ID of the session's holder: the one with the session's id on its command line, and holder.py. A process that has just started has an empty command line for a moment, and
    the one it holds has the holder's until its own program runs: it is looked for until it is there, and alone."""
    found = []

    def alone() -> bool:
        found[:] = [int(p.parent.name) for p in Path("/proc").glob("[0-9]*/cmdline") if p.parent.name != str(os.getpid()) and _is_holder(p, session)]
        return len(found) == 1
    until(alone, 10, 0.02)
    assert len(found) == 1, f"the holder of {session}: {found}"
    return found[0]


def _is_holder(file: Path, session: str) -> bool:
    try:
        words = file.read_bytes().split(b"\0")
    except OSError:
        return False
    return session.encode() in words and any(w.endswith(b"/holder.py") for w in words)


# --- what goes between the service and a holder ---------------------------------------------------------------------------------------------------------

class Hand(holders.Played):
    """The test in the place of a chat session's holder, and of the bridge behind it: `.emit(…)` an event of the bridge's, `.lines` the commands it was given, each parsed."""

    def __init__(self, d, session: str, end: int = 0):
        self.sent = end
        super().__init__(d, session, end)

    def emit(self, **event) -> None:
        data = (bridge.RS + json.dumps(event) + "\n").encode()
        self.sent += len(data)
        self.prints(data)

    @property
    def lines(self) -> list:
        data = b"".join(base64.b64decode(e["in"]) for e in list(self.events) if isinstance(e, dict) and "in" in e)
        assert not data or data.endswith(b"\n"), f"a line without its end: {data[-100:]!r}"
        return [json.loads(line) for line in data.split(b"\n")[:-1]]

    def given(self, n: int, within: float = 10) -> list:
        """The first n commands, once they are there."""
        until(lambda: len(self.lines) >= n, within, 0.02)
        return self.lines[:n]


@pytest.fixture
def hand(sandbox, tmp_path):
    """`hand(confirms)`: a chat session whose holder and process are gone and the test in their place, its bridge's hello and ready said: (the chat, connect(); the first Hand)."""
    made = []

    def start(confirms=True, ready=True):
        one = Chat(sandbox.home, tmp_path, f"h{len(made)}", argv=[sys.executable, "-c", "import time; time.sleep(600)"])
        pid = holder_of(one.id)
        children = until(lambda: Path(f"/proc/{pid}/task/{pid}/children").read_text().split(), 10, 0.02)
        assert children and len(children) == 1, f"the check itself: the holder's processes: {children}"
        kill_each(pid, int(children[0]))

        def connect() -> Hand:
            made.append(Hand(sandbox, one.id, made[-1].sent if made and made[-1].of is one else 0))
            made[-1].of = one
            return made[-1]
        first = connect()
        first.emit(type="hello", agent="stand-in", **({"confirms": True} if confirms else {}))
        if ready:
            first.emit(type="ready", agent="stand-in", commands=[])
            one.ready()
        return one, connect, first
    yield start
    for p in made:
        p.wire.close()


def event_of(said: dict) -> dict:
    """The chat event in a line of `attach`."""
    assert "event" in said, f"the stream ended without it: {said}"
    return said["event"].get("event", {})


def numbered(lines: list) -> list:
    return [(line.get("n"), line.get("text", line.get("id", line["type"]))) for line in lines]


def test_SBX_44_the_lines_to_a_bridge_that_confirms_are_numbered_from_1_and_shown_as_waiting_until_it_has_them(hand):
    """SBX-44 (ARCHITECTURE.md: the service numbers, the page is told): what was typed before the bridge was ready, what is typed after, and what is no prompt (an interrupt, a model) each carry `n`, from 1 on in their order; a prompt's
    event has `queued` until a `got` of its number or a later one, when whoever listens hears `sent` with its id."""
    one, _, it = hand(ready=False)
    one.prompt("before")
    it.emit(type="ready", agent="stand-in", commands=[])
    one.ready()
    listening = greeted(address_of(one.home, SANDBOX[1]), token(one.home, "driver"))
    assert "ok" in listening.call("attach", {"id": one.id})
    one.ask("tell", id=one.id, command={"type": "interrupt"})
    one.prompt("after", images=[{"type": "image/png", "data": PNG}])
    assert numbered(it.given(3)) == [(1, "before"), (2, "interrupt"), (3, "after")], f"SBX-44: {it.lines}"
    assert it.lines[2]["images"] == [{"type": "image/png", "data": PNG}], it.lines[2]
    assert [(e["text"], e.get("queued")) for e in one.users()] == [("before", True), ("after", True)], f"SBX-44, WEB-333: {one.users()}"
    it.emit(type="got", n=2)
    assert until(lambda: [e.get("queued", False) for e in one.users()] == [False, True], 10, 0.05), f"SBX-44: confirmed up to line 2: {one.users()}"
    it.emit(type="got", n=3)
    assert until(lambda: not [e for e in one.users() if e.get("queued")], 10, 0.05), one.users()
    ids, heard = [e["id"] for e in one.users()], []
    listening.sock.settimeout(10)
    while len([e for e in heard if e.get("type") == "sent"]) < 2:
        heard.append(event_of(listening.recv()))
    listening.close()
    assert [e["id"] for e in heard if e.get("type") == "sent"] == ids, f"WEB-333: {heard}"
    assert not [e for e in one.snapshot()["events"] if e["type"] in ("got", "sent")], "SBX-44: how lines are confirmed is no part of the conversation"


def test_SBX_44_what_is_not_confirmed_is_sent_again_from_the_first_on_as_the_holder_connects_anew(hand, sandbox):
    """SBX-44: four prompts, the first confirmed; the holder's connection ends, then the service is killed, then stopped: each time the holder that connects is given the three others, with the numbers and the words they had, and what was typed
    meanwhile after them; none that was confirmed."""
    one, connect, it = hand()
    for text in ("a", "b", "c", "d"):
        one.prompt(text)
    first = it.given(4)
    assert numbered(first) == [(1, "a"), (2, "b"), (3, "c"), (4, "d")], first
    it.emit(type="got", n=1)
    assert until(lambda: not one.users()[0].get("queued"), 10, 0.05)
    wanted = first[1:]
    for n, how in enumerate(("cut", "killed", "stopped")):
        it.wire.close()
        if how != "cut":
            sandbox.kill() if how == "killed" else sandbox.stop()
            sandbox.start()
        text = f"typed while it was away, {how}"
        one.prompt(text)
        it = connect()
        wanted = [*wanted, {"type": "prompt", "text": text, "n": 5 + n}]
        assert it.given(len(wanted)) == wanted, f"SBX-44: {how}: given {numbered(it.lines)}, not {numbered(wanted)}"
        time.sleep(0.5)
        assert it.lines == wanted, f"SBX-44: {how}: more than that: {numbered(it.lines)}"
    it.emit(type="got", n=7)
    assert until(lambda: not [e for e in one.users() if e.get("queued")], 10, 0.05), one.users()
    it.wire.close()
    it = connect()
    time.sleep(2)
    assert it.lines == [], f"SBX-44: confirmed, and sent again: {numbered(it.lines)}"


def test_SBX_44_a_got_that_says_that_one_is_missing_has_it_sent_again_with_what_follows(hand):
    """SBX-44 (a line cut short, with what followed on it): the bridge confirms the first again, as one that got the third and not the second: the second and the third are sent again."""
    one, _, it = hand()
    for text in ("a", "b", "c"):
        one.prompt(text)
    it.given(3)
    it.emit(type="got", n=1)
    it.emit(type="got", n=1)
    again = it.given(5, within=8)[3:]  # before the 10 s that would have them sent again without it
    assert numbered(again) == [(2, "b"), (3, "c")], f"SBX-44: {numbered(it.lines)}"


def test_SBX_44_a_line_that_is_not_confirmed_within_10_s_is_sent_again(hand):
    """SBX-44: no `got` comes, and no connection ends: the line is sent again once 10 s have passed, not much sooner; confirmed then, it is not sent a third time."""
    one, _, it = hand()
    before = time.monotonic()
    one.prompt("a")
    it.given(1)
    assert until(lambda: len(it.lines) >= 2, 30, 0.05), "SBX-44: the line is not sent again"
    took = time.monotonic() - before
    assert took >= 9.5, f"SBX-44: sent again after {took:.1f} s"
    assert numbered(it.lines[:2]) == [(1, "a")] * 2, it.lines
    it.emit(type="got", n=1)
    so_far = len(it.lines)
    time.sleep(12)
    assert len(it.lines) <= so_far + 1, f"SBX-44: sent again though confirmed: {numbered(it.lines)}"


def test_SBX_44_no_number_is_given_twice_though_the_service_is_killed_right_after_it_gave_one(hand, sandbox):
    """SBX-44: a line that is no prompt (an interrupt, a model picked) is sent and taken by the agent, and the service killed at once, before it has the `got`; then a prompt, ten times over: the prompt's number is a new one. With one the bridge
    has already, it would take the prompt for the line of before and drop it, confirmed."""
    one, connect, it = hand()
    given = 0
    for n in range(10):
        one.ask("tell", id=one.id, command={"type": "interrupt"} if n % 2 else {"type": "model", "id": "two"})
        sandbox.kill()
        assert it.gone.wait(20), "the check itself: the killed service's connection goes on"  # what it had sent by then is read
        assert all(isinstance(line.get("n"), int) for line in it.lines), f"SBX-44: a line without a number: {it.lines}"
        highest = max([given, *(line["n"] for line in it.lines)])
        it.wire.close()
        sandbox.start()
        one.prompt(f"p{n}")
        it = connect()
        assert until(lambda: [line for line in it.lines if line.get("text") == f"p{n}"], 10, 0.02), f"SBX-44: the prompt is not sent: {it.lines}"
        [line] = [line for line in it.lines if line.get("text") == f"p{n}"]
        assert line["n"] > highest, f"SBX-44: the prompt p{n} has the number {line['n']}, which a line of before the kill had (up to {highest})"
        given = line["n"]
        it.emit(type="got", n=given)
        assert until(lambda: not one.users()[-1].get("queued"), 10, 0.02)


@contextlib.contextmanager
def unwritable(home, session: str):
    """A context in which the session's conversation cannot be kept: in its file's place (ARCHITECTURE.md, What each service keeps) is a directory with something in it, which nothing replaces."""
    file = home / STATE / "sessions" / session / "state.json"
    kept = file.with_name("state.kept")
    file.rename(kept)
    (file / "in-the-way").mkdir(parents=True)
    try:
        yield
    finally:
        (file / "in-the-way").rmdir()
        file.rmdir()
        kept.rename(file)


@pytest.mark.parametrize("confirms", [True, False], ids=["a bridge that confirms", "one that does not"])
def test_SBX_44_a_prompt_that_cannot_be_kept_is_not_accepted_and_goes_nowhere(hand, confirms):
    """SBX-44: the service's state cannot be written (a full disk): the driver's `prompt` is answered with an error, and the agent gets nothing of it, nor does the conversation show it; once it can be written again the next is accepted and is the
    one after the last."""
    one, _, it = hand(confirms)
    one.prompt("a")
    it.given(1)
    if confirms:
        it.emit(type="got", n=1)
        assert until(lambda: not one.users()[0].get("queued"), 10, 0.05)
    with unwritable(one.home, one.id):
        said = one.ask("prompt", id=one.id, text="lost?")
        assert said.get("error", {}).get("kind") == "failed", f"SBX-44: accepted though it could not be kept: {said}"
    time.sleep(1)
    one.prompt("b")
    assert [line["text"] for line in it.given(2)] == ["a", "b"], f"SBX-44: {it.lines}"
    assert [line.get("n") for line in it.lines] == ([1, 2] if confirms else [None, None]), it.lines
    assert [e["text"] for e in one.users()] == ["a", "b"], one.users()


def test_SBX_44_a_bridge_that_does_not_confirm_gets_each_line_as_before_without_a_number_and_never_again(hand, sandbox):
    """SBX-44, for a session whose agent's container was started before part 4.3b1: its hello says nothing of confirming: its lines carry no `n`, are not shown as waiting once it is ready, and are not sent again, neither 12 s later nor as its
    holder connects anew, also after a restart of the service, which it would take for new ones."""
    one, connect, it = hand(confirms=False)
    one.prompt("a")
    one.ask("tell", id=one.id, command={"type": "interrupt"})
    assert it.given(2) == [{"type": "prompt", "text": "a"}, {"type": "interrupt"}], f"SBX-44: {it.lines}"
    assert not [e for e in one.users() if e.get("queued")], f"WEB-333: shown as waiting for ever: {one.users()}"
    time.sleep(12)
    assert len(it.lines) == 2, f"SBX-44: sent again: {it.lines}"
    for how in ("cut", "killed"):
        it.wire.close()
        if how == "killed":
            sandbox.kill()
            sandbox.start()
        it = connect()
        one.prompt(f"b, {how}")
        assert it.given(1) == [{"type": "prompt", "text": f"b, {how}"}], f"SBX-44: {how}: {it.lines}"
        time.sleep(1)
        assert len(it.lines) == 1, f"SBX-44: {how}: {it.lines}"


OF_4_3A = {"exit", "events", "info", "todos", "tasks", "ready", "state", "waiting", "pending", "title", "tool", "said", "cost", "context", "sent", "offset", "sides", "sided", "stopped_in", "killed", "resuming"}


@pytest.mark.parametrize("ready", [True, False], ids=["ready", "still starting"])
def test_SBX_44_a_session_that_a_service_of_before_kept_goes_on_through_the_update(chat, sandbox, ready):
    """SBX-44, SVC-37, for the update to part 4.3b1, which needs `./install.sh` alone: a session whose bridge does not confirm, and what is kept of it only what a service of part 4.3a kept (its conversation's file without a word of numbers): the service started on it, what waited for
    `ready` and what is typed after it reach the agent once each, in order, without a number, and nothing is shown as waiting."""
    one = chat("u", confirms=False, held=() if ready else ("boot",))
    if ready:
        one.ready()
    one.prompt("before")
    if ready:
        one.has(["before"], steady=0.2)
    sandbox.kill()
    file = one.home / STATE / "sessions" / one.id / "state.json"
    kept = json.loads(file.read_text())
    file.write_text(json.dumps({k: v for k, v in kept.items() if k in OF_4_3A}))
    sandbox.start()
    if not ready:
        one.goes_on("boot")
        one.ready()
    one.prompt("after")
    one.has(["before", "after"])
    assert not [c for c in bridge.commands(one.notes) if "n" in c], bridge.commands(one.notes)
    assert not [e for e in one.users() if e.get("queued")], one.users()


# --- the whole way, with real holders ------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["killed", "stopped"])
def test_SBX_44_accepted_while_the_holder_is_away_a_prompt_outlives_the_service(chat, sandbox, how):
    """SBX-44, the window on purpose: the holder is stopped and its connection gone, so that the service can only keep what it accepts; prompts are accepted, the service is killed or stopped at once, and the holder goes on: the agent has each, once
    and in order. Five times over."""
    one, texts = chat().ready(), []
    holder = holder_of(one.id)
    for n in range(5):
        os.kill(holder, signal.SIGSTOP)
        try:
            for m in range(3):
                one.prompt(f"{n}.{m}")
                texts.append(f"{n}.{m}")
            sandbox.kill() if how == "killed" else sandbox.stop()
        finally:
            os.kill(holder, signal.SIGCONT)
        sandbox.start()
        one.prompt(f"{n}.then")
        texts.append(f"{n}.then")
    one.has(texts)
    assert until(lambda: not [e for e in one.users() if e.get("queued")], 10, 0.05) and len(one.users()) == len(texts), one.users()[-4:]


@pytest.mark.parametrize("confirms", [True, False], ids=["a bridge that confirms", "one that does not"])
def test_SBX_44_killed_right_after_it_answered_the_service_has_lost_and_doubled_nothing(chat, sandbox, confirms):
    """SBX-44: the service is killed the moment it has answered a `prompt`, or up to 30 ms later, 15 times: the agent whose bridge confirms has each prompt once, in order. One of before this part, which cannot say what it has, gets none twice and
    none out of its order."""
    one, texts, dice = chat(confirms=confirms).ready(), [], random.Random(44)
    for n in range(15):
        one.prompt(f"p{n}")
        texts.append(f"p{n}")
        time.sleep(dice.choice([0, 0, 0.002, 0.01, 0.03]))
        sandbox.kill()
        sandbox.start()
    if confirms:
        one.has(texts)
        return
    time.sleep(3)
    took = one.took
    assert took == [t for t in texts if t in took] and took, f"SBX-44: doubled or out of order: {took}"


class Typing(threading.Thread):
    """A driver that sends prompts one after another, each again under its `nonce` until it is answered (as a page does that could not tell whether it arrived), with a command that is no prompt between; `.texts` those answered."""

    def __init__(self, one: Chat, count: int):
        super().__init__(daemon=True)
        self.one, self.count, self.texts, self.failed = one, count, [], None
        self.start()

    def run(self):
        try:
            for n in range(self.count):
                if n % 5 == 4:
                    with contextlib.suppress(OSError, AssertionError, KeyError):
                        self.one.ask("tell", id=self.one.id, command={"type": "effort", "level": "high"})
                end = time.monotonic() + 60
                while True:
                    try:
                        said = self.one.ask("prompt", id=self.one.id, text=f"t{n}", nonce=f"nonce-{n}")
                        if isinstance(said, dict) and "ok" in said:
                            break
                        assert said is None, f"refused: {said}"
                    except (OSError, AssertionError) as e:
                        if "refused" in str(e) and "Connection" not in str(e):
                            raise
                    assert time.monotonic() < end, f"t{n} is not answered"
                    time.sleep(0.05)
                self.texts.append(f"t{n}")
                time.sleep(0.02)
        except BaseException as e:  # noqa: BLE001 - the test's to say
            self.failed = e

    def done(self, within: float = 90) -> list:
        self.join(within)
        assert not self.is_alive() and self.failed is None, f"the driver stopped at {len(self.texts)}: {self.failed}"
        return self.texts


def test_SBX_44_prompts_typed_through_kills_at_any_moment_arrive_once_and_in_order(chat, sandbox):
    """SBX-44: a driver types 120 prompts without a pause, each again until it is answered, while the service is killed or stopped twelve times, by turns the moment one of them is answered and at moments of no plan, also between a prompt's being kept, sent and
    answered: each arrives once, in order."""
    one, dice = chat().ready(), random.Random()
    typing = Typing(one, 120)
    for n in range(12):
        time.sleep(dice.uniform(0.05, 0.3))
        if n % 2:
            answered = len(typing.texts)
            until(lambda: len(typing.texts) > answered, 20, 0.0005)
        sandbox.kill() if n % 4 else sandbox.stop()
        sandbox.start()
    one.has(typing.done())
    assert len(one.took) == 120


def test_SBX_44_a_frozen_agent_takes_what_was_accepted_meanwhile_once_it_goes_on(chat, sandbox):
    """SBX-44: the bridge reads nothing for a while, longer than the 10 s after which a line is sent again, and the service is killed in between, so that it finds each line several times: it takes each once."""
    one = chat().ready()
    one.says("hold")
    texts = [f"p{n}" for n in range(6)]
    for n, text in enumerate(texts):
        one.prompt(text)
        if n == 2:
            sandbox.kill()
            sandbox.start()
    time.sleep(13)
    assert one.took == [] and [e.get("queued") for e in one.users()] == [True] * 6, one.users()
    one.goes_on("hold")
    one.has(texts)
    assert [s for s in bridge.said(one.notes) if "again" in s], "the check itself: no line came a second time"
    assert until(lambda: not [e for e in one.users() if e.get("queued")], 10, 0.05), one.users()


# --- a connection cut at each hop ----------------------------------------------------------------------------------------------------------------------

class Cutting:
    """What stands between the sandbox service and those who look it up at `.value` (CLAUDE_SANDBOX_SERVICES): each connection passed on, until `.cut()`, which ends every one there is, or `.arm(n)`, which ends the connection that brings
    the nth record from now on towards the service's callers, that record and all after it lost."""

    def __init__(self, home):
        self.block = Block()
        where = addresses(os.environ[ADDRESSES])
        ports = {name: port for name, (_, port) in where.items()}
        self.value = value_of({**ports, "sandbox": self.block.first})
        self.left, self.cuts = None, 0
        self.lock = threading.Lock()
        self.relay = sealed.Relay(("127.0.0.1", self.block.first), where["sandbox"], change_back=self._back)
        self.relay.__enter__()

    def _back(self, record, _n):
        with self.lock:
            if self.left is None:
                return record
            self.left -= 1
            if self.left > 0:
                return record
            self.left, self.cuts = None, self.cuts + 1
            return None

    def arm(self, n: int) -> None:
        with self.lock:
            self.left = n

    def cut(self) -> None:
        import socket
        self.cuts += 1
        conns, self.relay.conns = list(self.relay.conns), []
        for conn in conns:
            with contextlib.suppress(OSError):
                conn.shutdown(socket.SHUT_RDWR)

    def close(self) -> None:
        self.relay.__exit__()
        self.block.release()


@pytest.fixture
def cutting(home):
    """A sandbox service whose holders reach it through a Cutting: (the daemon, the Cutting)."""
    between, real = Cutting(home), os.environ[ADDRESSES]
    d = Daemon(home, name=SANDBOX[1], folder=SANDBOX[0])
    d.place = BLOCKS[-1].tree  # it listens at its own port; what it tells its holders, from HOME's environment file as it starts (INST-90), is the Cutting's
    file = home / ENVIRONMENT
    text = file.read_text()
    file.write_text(text.replace(real, between.value))
    d.start()
    file.write_text(text)
    yield d, between
    d.stop()
    end_strays(between.value)  # what a failed test left: its addresses are the Cutting's, not the test's block's, whose strays are ended anyway
    between.close()


def test_SBX_44_the_holders_connection_cut_as_a_prompt_goes_over_it_loses_and_doubles_nothing(cutting, tmp_path):
    """SBX-44, service to holder: the connection ends with the record that carries a prompt, or one of the next, lost on it, 20 times, and between two records too; the service itself runs on: each prompt arrives once, in order."""
    d, between = cutting
    crossed = len(between.relay.heard)
    one, texts = Chat(d.home, tmp_path).ready(), []
    assert len(between.relay.heard) == crossed + 1, "the check itself: the holder does not come this way"
    holder = holder_of(one.id)
    for n in range(20):
        cuts = between.cuts
        between.arm(1 + n % 3) if n % 4 else between.cut()
        for m in range(2):
            one.prompt(f"{n}.{m}")
            texts.append(f"{n}.{m}")
        until(lambda: between.cuts > cuts, 1.5, 0.02)  # the holder connects again within a second
        time.sleep(0.05 * (n % 3))
    one.has(texts, within=60)
    assert between.cuts >= 15, f"the check itself: cut only {between.cuts} times"
    one.ask("remove", id=one.id)
    # Its holder goes once the service has answered it; with the service stopped before that, it would try to reach it for ever.
    assert until(lambda: not alive(holder), 20, 0.1), "SBX-29: the removed session's holder goes on"


def test_SBX_44_the_drivers_connection_cut_before_the_answer_the_prompt_sent_again_is_one(sandbox, chat, home):
    """SBX-44, driver to service: the connection ends with the answer to a `prompt` lost on it: sent again under its `nonce`, it is accepted and arrives once."""
    one, between, texts = chat().ready(), Cutting(home), []
    try:
        for n in range(10):
            text, tries = f"p{n}", 0
            while True:
                tries += 1
                try:
                    with contextlib.closing(sealed_wire(between, home)) as w:
                        w.call("hello")
                        if tries == 1:
                            between.arm(1)
                        said = w.call("prompt", {"id": one.id, "text": text, "nonce": text})
                    if said is not None:
                        assert "ok" in said, said
                        break
                except OSError:
                    pass
                assert tries < 20
            assert tries > 1, "the check itself: the answer was not lost"
            texts.append(text)
        one.has(texts)
    finally:
        between.close()


def sealed_wire(between: Cutting, home):
    from acceptance.services import Address, Wire
    return Wire(Address(addresses(between.value)["sandbox"], "sandbox"), token(home, "driver"))


@pytest.fixture
def whole(cred, tmp_path):
    """A chat session as the web UI starts one: a run's process under its holder, the agent's container a stand-in docker's, whose program is the stand-in bridge; `whole(**how)` the Chat; `.between` a Cutting that the run's process
    reaches the sandbox service through."""
    home = cred.sb.home
    between, made = Cutting(home), []
    notes = tmp_path / "in-the-container.notes"
    cred.sb.docker(on_start="exec " + " ".join(f"'{word}'" for word in bridge.argv(notes)) + "\n")

    def start() -> Chat:
        needs_services(cred.copy.root)
        cred.sb.config({"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}, "plugins": {}})
        env = cred.sb._env({ADDRESSES: between.value})
        one = Chat(home, tmp_path, "whole", argv=[*cred.copy.command, "--run-id", env["RUN_ID"], "--chat"], env=env, run_id=env["RUN_ID"])
        one.notes = notes
        made.append(one)
        return one.ready(120)
    start.between, start.service = between, cred.service
    yield start
    for one in made:
        with contextlib.suppress(OSError, AssertionError):
            if not start.service.sandbox.answers():
                start.service.sandbox.start()
            one.ask("remove", id=one.id)
            until(lambda: not [p for p in strays(between.value) if alive(p)], 20, 0.2)
    end_strays(between.value)
    between.close()


def test_SBX_44_through_a_run_every_hop_cut_or_the_service_killed_each_prompt_reaches_the_agents_container_once(whole):
    """SBX-44, the whole way (service, holder, the run's process, the service again, the agent's container's input): while a driver types 60 prompts, the connections of the run's process to the service are cut six times, one of them with a record lost
    on it, and the service is killed three times: the bridge in the container has each prompt once, in order."""
    one, between = whole(), whole.between
    assert between.relay.heard, "the check itself: the run's process does not come this way"
    typing = Typing(one, 60)
    for n in range(9):
        time.sleep(0.4)
        if n % 3 == 2:
            whole.service.sandbox.kill()
            whole.service.sandbox.start()
        elif n % 3:
            between.cut()
        else:
            between.arm(2)
    one.has(typing.done(120), within=60)
    assert len(one.took) == 60


# --- SBX-45: a session that ends first ----------------------------------------------------------------------------------------------------------------------

def shown(events: list) -> list:
    return [(e["text"], bool(e.get("queued")), bool(e.get("undelivered"))) for e in events if e["type"] == "user"]


ENDS = ["stopped by the driver", "its process ends by itself", "its process ends while the service is away", "its holder goes without a word"]


@pytest.mark.parametrize("end", ENDS)
def test_SBX_45_what_did_not_reach_the_agent_before_the_session_ended_is_marked_and_handed_to_the_resumed_run(chat, sandbox, end):
    """SBX-45: the agent has the first prompt, and is frozen as three more are accepted, one with an image and a file; the session ends: the three are in its conversation, marked as not delivered and no longer as waiting, the first is not; whoever listens hears so before
    the `exit`. The run resumed (a session of its key): its agent has the three, once, in order, with the image and the file, and not the first."""
    one = chat("r").ready()
    one.prompt("had")
    one.has(["had"], steady=0.2)
    assert until(lambda: not one.users()[0].get("queued"), 10, 0.05)
    one.says("hold")
    more = {"images": [{"type": "image/png", "data": PNG}], "files": [{"name": "notes.txt", "data": "aGk="}]}
    one.prompt("not had 1")
    one.prompt("not had 2", **more)
    one.prompt("not had 3")
    listening = None
    if "service is away" not in end:
        listening = greeted(address_of(one.home, SANDBOX[1]), token(one.home, "driver"))
        assert "ok" in listening.call("attach", {"id": one.id})
    if end == ENDS[0]:
        one.ask("stop", id=one.id)
    elif end == ENDS[3]:
        holder = holder_of(one.id)
        os.kill(holder, signal.SIGKILL)
        one.says("end", "0")
    else:
        if end == ENDS[2]:
            sandbox.kill()
        one.says("end", "3")
        if end == ENDS[2]:
            time.sleep(1)
            sandbox.start()
    over = one.ended()
    wanted = [("had", False, False), *((f"not had {n}", False, True) for n in (1, 2, 3))]
    assert shown(over["events"]) == wanted, f"SBX-45: {end}: {shown(over['events'])}"
    if listening is not None:
        heard = []
        listening.sock.settimeout(15)
        while not heard or heard[-1].get("type") != "exit":
            heard.append(event_of(listening.recv()))
        listening.close()
        ids = [e["id"] for e in over["events"] if e["type"] == "user"][1:]
        assert [e["id"] for e in heard if e.get("type") == "undelivered"] == ids, f"SBX-45, WEB-333: {[e for e in heard if e.get('type') != 'text']}"
    sandbox.kill()  # what is not delivered is kept, whatever becomes of the service meanwhile
    sandbox.start()
    assert shown(one.snapshot()["events"]) == wanted, "SBX-45: another after a restart"
    again = chat("r").ready()
    until(lambda: len(again.prompts()) >= 3, 40, 0.05)
    time.sleep(1)
    assert again.prompts() == ["not had 1", "not had 2", "not had 3"], f"SBX-45: the resumed run's agent has {again.took}"
    [second] = [c for c in bridge.commands(again.notes) if c.get("text") == "not had 2"]
    assert (second["images"], second["files"]) == (more["images"], more["files"]), f"SBX-45: {second}"
    assert [c["n"] for c in bridge.commands(again.notes)][0] == 1, "SBX-44: its numbers are not the new session's own"
    delivered = [(f"not had {n}", False, False) for n in (1, 2, 3)]
    assert until(lambda: [row for row in shown(again.snapshot()["events"]) if row[0].startswith("not had")] == delivered, 10, 0.05), shown(again.snapshot()["events"])


def test_SBX_45_WEB_88_what_waited_for_an_agent_that_never_got_ready_goes_from_session_to_session(chat):
    """SBX-45, WEB-88: prompts accepted while the sandbox starts, which ends before its agent is ready, twice over: marked as not delivered each time, with what was typed to the next one after them; the third session's agent has them all, once and in order."""
    texts = []
    for n in range(2):
        one = chat("w", held=("boot",))
        for m in range(2):
            one.prompt(f"{n}.{m}")
            texts.append(f"{n}.{m}")
        one.says("end", "1")
        over = one.ended()
        assert shown(over["events"]) == [(text, False, True) for text in texts], f"SBX-45: session {n}: {shown(over['events'])}"
    last = chat("w").ready()
    last.prompt("and now")
    last.has([*texts, "and now"])


def test_SBX_45_a_prompt_the_agent_took_whose_confirmation_never_came_is_handed_to_the_resumed_run_again(chat, sandbox):
    """SBX-45, the one gap (ARCHITECTURE.md): the agent has taken a prompt, and its run's process is killed while the confirmation is on its way: the prompt is in the conversation as not delivered, and the resumed run's agent gets it again, once, with what was typed after it: twice is better than lost."""
    one = chat("g").ready()
    one.says("mute")
    one.prompt("taken, and not said so")
    one.has(["taken, and not said so"], steady=0.5)
    one.says("hold")
    one.prompt("not taken")
    os.kill(holder_of(one.id), signal.SIGKILL)
    one.says("end", "0")
    texts = ["taken, and not said so", "not taken"]
    assert shown(one.ended()["events"]) == [(text, False, True) for text in texts], f"SBX-45: {shown(one.snapshot()['events'])}"
    again = chat("g").ready()
    until(lambda: len(again.prompts()) >= 2, 40, 0.05)
    time.sleep(1)
    assert again.prompts() == texts, f"SBX-45: the resumed run's agent has {again.took}"


# --- SBX-52: the run resumed in a terminal ------------------------------------------------------------------------------------------------------------------------

def gone(one: Chat, session: str) -> None:
    """The terminal session's agent told to end, and ended."""
    with contextlib.closing(greeted(address_of(one.home, SANDBOX[1]), token(one.home, "driver"))) as w:
        assert "ok" in w.call("attach", {"id": session}), "the check itself: the terminal is not attached"
        w.sock.sendall(json.dumps({"in": base64.b64encode(b"bye\n").decode()}).encode() + b"\n")
        assert until(lambda: one.ask("get", id=session)["ok"]["exit"] is not None, 20, 0.05), "the check itself: the terminal session goes on"


# Each terminal session the run is resumed as: whether the service is killed as it starts and again once it ended, and whether it is forgotten then, as run.sh does with one whose end it showed.
TERMINALS = {"once": [(False, False)], "twice": [(False, False)] * 2, "once, forgotten": [(False, True)], "twice, each forgotten": [(False, True)] * 2, "once, the service killed": [(True, False)],
             "twice, each forgotten, the service killed": [(True, True)] * 2}


@pytest.mark.parametrize("how", TERMINALS)
def test_SBX_52_what_was_not_delivered_waits_through_a_terminal_for_the_next_chat_and_is_handed_to_nobody(chat, sandbox, how):
    """SBX-52: a chat ends with three prompts that its agent has not confirmed, one with an image and a file. The run is resumed in a terminal, once or twice, whose agent is given nothing of them; the ended terminal session stays in the list or is forgotten, as run.sh does with one whose end it showed; the
    service is killed meanwhile. Then the run is resumed as a chat: its conversation begins with the three, in order, marked as not delivered and not as waiting, the image and the file's name with them; its agent is given none of them, but what is said there. That one ends with a prompt of its own not
    delivered: the next chat's agent is given this one alone."""
    one = chat("t").ready()
    one.prompt("had")
    one.has(["had"], steady=0.2)
    one.says("hold")
    one.prompt("not had 1")
    one.prompt("not had 2", images=[{"type": "image/png", "data": PNG}], files=[{"name": "notes.txt", "data": "aGk="}])
    one.prompt("not had 3")
    one.ask("stop", id=one.id)
    wanted = [(f"not had {n}", False, True) for n in (1, 2, 3)]
    assert shown(one.ended()["events"]) == [("had", False, False), *wanted]

    def restart():
        sandbox.kill()
        sandbox.start()
    for killed, forgotten in TERMINALS[how]:
        s = one.terminal()
        if killed:
            restart()
        gone(one, s["id"])
        if forgotten:
            one.ask("remove", id=s["id"])
        if killed:
            restart()
    assert "not had" not in one.typed(), f"SBX-52: the terminal's agent was given {one.typed()!r}"
    again = chat("t").ready()
    again.prompt("and now")
    again.has(["and now"])
    until(lambda: not [e for e in again.users() if e.get("queued")], 10, 0.05)
    events = again.snapshot()["events"]
    assert shown(events) == [*wanted, ("and now", False, False)], f"SBX-52: the chat's conversation has {shown(events)}, not first the prompts that were not delivered, so marked"
    [second] = [e for e in events if e.get("text") == "not had 2"]
    assert [i["data"] for i in second.get("images", [])] == [PNG] and second.get("files") == ["notes.txt"], f"SBX-52: {second}"
    assert len({e["id"] for e in events if e["type"] == "user"}) == 4, "SBX-52: two of them have one id, by which the page is told of each"
    again.says("hold")
    again.prompt("not had 4")
    again.ask("stop", id=again.id)
    again.ended()
    last = chat("t").ready()
    until(lambda: last.prompts(), 40, 0.05)
    time.sleep(1)
    assert last.prompts() == ["not had 4"], f"SBX-52, SBX-45: the chat after that one's agent has {last.took}"


def test_SBX_45_what_a_bridge_that_does_not_confirm_was_sent_is_not_handed_on_again(chat):
    """SBX-45, for a session of before part 4.3b1: what went to its agent counts as delivered, as ever: the session ended, nothing is marked, and the resumed run is not given it a second time; what waited for `ready` is."""
    one = chat("o", confirms=False).ready()
    one.prompt("had")
    one.has(["had"], steady=0.2)
    one.says("end", "0")
    assert shown(one.ended()["events"]) == [("had", False, False)]
    again = chat("o").ready()
    again.prompt("new")
    again.has(["new"])


def test_SBX_45_a_prompt_to_a_session_that_has_ended_is_refused(chat):
    """SBX-44, SBX-45: what comes after the end is not accepted, so that nothing is promised for it: `conflict`."""
    one = chat().ready()
    one.says("end", "0")
    one.ended()
    assert one.ask("prompt", id=one.id, text="late").get("error", {}).get("kind") == "conflict"
    assert one.users() == []


# --- the bridges' own half: chat-wire.mjs -----------------------------------------------------------------------------------------------------------------------

WIRE = REPO / "src/services/sandbox/container/chat-wire.mjs"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="needs node")


def heard(stdin: bytes) -> tuple[list, list]:
    """What chat-wire.mjs's `commands()` makes of these bytes on its standard input: (the commands it hands on, without `n`; the events it prints)."""
    script = (f"import {{ emit, commands }} from {json.dumps(str(WIRE))};\nemit({{ type: 'hello', agent: 'x' }});\n"
              "await commands(c => { const { n, ...rest } = c; console.log(JSON.stringify(rest)); if (c.text === 'boom') throw new Error('it broke'); });\nawait new Promise(r => setTimeout(r, 50));")
    done = subprocess.run(["node", "--input-type=module", "-e", script], input=stdin, capture_output=True, timeout=60, env={"PATH": os.environ["PATH"]})
    assert done.returncode == 0, done.stderr.decode()
    lines = done.stdout.decode().split("\n")[:-1]
    return [json.loads(line) for line in lines if not line.startswith(bridge.RS)], [json.loads(line[1:]) for line in lines if line.startswith(bridge.RS)]


def line(n, text) -> bytes:
    return json.dumps({"type": "prompt", "text": text, **({"n": n} if n else {})}).encode() + b"\n"


CAME = {  # what comes, the prompts handed on, the numbers confirmed
    "each once": (line(1, "a") + line(2, "b"), ["a", "b"], [1, 2]),
    "all of it twice": ((line(1, "a") + line(2, "b")) * 2, ["a", "b"], [1, 2, 2, 2]),
    "one too early, then what was missing": (line(1, "a") + line(3, "c") + line(2, "b") + line(3, "c"), ["a", "b", "c"], [1, 1, 2, 3]),
    "the first missing": (line(2, "b") + line(1, "a") + line(2, "b"), ["a", "b"], [0, 1, 2]),
    "a line cut short, the next on its end": (line(1, "a") + line(2, "b")[:20] + line(2, "b") + line(3, "c") + line(2, "b") + line(3, "c"), ["a", "b", "c"], [1, 1, 2, 3]),
    "one its agent cannot take": (line(1, "boom") + line(2, "b"), ["boom", "b"], [1, 2]),
    "lines without a number": (line(None, "a") + line(None, "a"), ["a", "a"], []),
}


@needs_node
@pytest.mark.parametrize("what", CAME)
def test_SBX_44_the_bridges_library_takes_each_line_once_and_in_order_and_says_up_to_which_it_has_them(what):
    """SBX-44 (ARCHITECTURE.md: the bridge confirms, in `commands()` of chat-wire.mjs, one place for every agent): it says in its hello that it confirms; the line after the last it took it takes and confirms, `{"type": "got", "n"}`; one it has already it
    confirms again and drops; one that comes too early it answers with the last it took, and drops; a line cut short it drops, with what follows on it. A service of before this part sends lines without a number: taken as they come, and not confirmed."""
    stdin, texts, got = CAME[what]
    taken, events = heard(stdin)
    assert [c["text"] for c in taken] == texts, f"SBX-44: {what}: taken {taken}"
    assert events[0] == {"type": "hello", "agent": "x", "confirms": True}, f"SBX-44: {events[0]}"
    assert [e for e in events if e["type"] == "got"] == [{"type": "got", "n": n} for n in got], f"SBX-44: {what}: {events}"
