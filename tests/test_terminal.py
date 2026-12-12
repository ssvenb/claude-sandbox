"""Unit tests of attaching a terminal to a session (interfaces/driver/host/terminal.py)."""
import base64
import os
import threading

import pytest
from support.harness import load  # noqa: F401  (puts src on the path, like the other tests)

from interfaces.driver.host import terminal


class Stream:
    def __init__(self, messages, sent):
        self.messages, self.sent = messages, sent

    def __iter__(self):
        return iter(self.messages)

    def send(self, message):
        self.sent.append(message)
        return False  # it hung up: the attach waits for the stream's end

    def close(self):
        pass


class Held:
    class Failed(Exception):
        pass

    class Conflict(Exception):
        pass

    def __init__(self, *streams):
        self.streams, self.sent = list(streams), []

    def attach(self, sid, **_):
        return Stream(self.streams.pop(0), self.sent)


FIRST = {"ok": {"type": "terminal", "printed": "", "offset": 0, "session": {"exit": None}}}


def attached(held, typing):
    stdin_r, stdin_w = os.pipe()
    out_r, out_w = os.pipe()
    os.write(stdin_w, typing)
    result = {}

    def run():
        try:
            result["how"] = terminal.attach(held, "sess0000", stdin=stdin_r, stdout=out_w)
        except Exception as e:  # noqa: BLE001
            result["how"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(5)
    assert not t.is_alive(), "the attach hangs"
    return result["how"]


@pytest.mark.parametrize("violation", [{"o": "not base64!"}, {"event": {"type": "exit"}}])
def test_a_stream_outside_the_protocol_is_as_the_daemon_going_not_a_hang(violation):
    held = Held([FIRST, violation], [FIRST, {"event": {"type": "exit", "code": 3}}, {"end": True}])
    assert attached(held, b"ls\r") == ("ended", 3)
