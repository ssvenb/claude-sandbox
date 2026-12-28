"""A terminal attached to a session that runs in one: what is typed there goes to the session,
what the session prints comes back, and the session's own terminal takes this one's size. The
session is the session daemon's, not this terminal's: closing the terminal, or detaching from it
(Ctrl-P Ctrl-Q, as from a container), leaves it running, to attach to again from anywhere.

    attach(held, session id)    ("ended", its exit status) | ("detached", None)
"""
from __future__ import annotations

import base64
import collections
import os
import select
import signal
import termios
import threading
import time
import tty

DETACH = b"\x10\x11"  # Ctrl-P Ctrl-Q
TYPED = 1000  # of the last things typed, those kept for the next daemon until the one there has taken them
AGAIN = 20  # times a session is attached to anew when the daemon went meanwhile (an update of it)


def size_of(fd):
    try:
        cols, rows = os.get_terminal_size(fd)
        return [rows, cols]
    except OSError:
        return None


def typed(data, held_back=b""):
    """What to hand on of `data` typed after `held_back` (a Ctrl-P that may begin the detach
    keys): the bytes to send, what to hold back now, and whether to detach."""
    data = held_back + data
    at = data.find(DETACH)
    if at >= 0:
        return data[:at], b"", True
    if data.endswith(DETACH[:1]):
        return data[:-1], DETACH[:1], False
    return data, b"", False


def attach(held, sid, stdin=0, stdout=1, most=None, redraw=False):
    """Attaches the terminal on `stdin`/`stdout` to the terminal session `sid` until it ends or
    the terminal detaches (the detach keys, or its end: a closed window). `most` bytes of what
    the session printed before come first (all of it with None). With `redraw`, what runs in it
    is made to draw itself again: a screen attached to in the middle is not what was printed last.
    What is typed as the daemon goes (an update of it) is typed once attached anew, and so are
    the detach keys: none of it is lost on the way."""
    raw = None
    if os.isatty(stdin):
        raw = termios.tcgetattr(stdin)
        tty.setraw(stdin, termios.TCSADRAIN)  # not its default, which throws away what was typed meanwhile
    try:
        seen = {}  # "offset": how many of the session's bytes this terminal was shown
        keys = {"held": b""}  # a Ctrl-P held back; "sending", "detach": what a daemon that went did not take
        for attempt in range(AGAIN):
            try:
                how = _attached(held, sid, stdin, stdout, most, redraw, seen, keys)
            except held.Failed:
                if not seen:  # never attached: there is nothing to come back to
                    raise
                time.sleep(0.25)  # the daemon is on its way out, or the next one on its way up
                continue
            if how is not None:
                return how
        raise held.Failed("the session daemon keeps going away")
    finally:
        if raw is not None:
            try:
                termios.tcsetattr(stdin, termios.TCSADRAIN, raw)
            except (termios.error, OSError):  # the terminal is gone: nothing to put back
                pass


def _attached(held, sid, stdin, stdout, most, redraw, seen, keys):
    """One attachment: how it ended, None when the daemon went (to attach anew, from the byte
    this terminal was shown last: what the session printed meanwhile is its holder's to keep).
    What was typed and did not get there (a daemon that stops says as the last event how many of the
    lines sent it `taken`) is in `keys`, to send first next time; so is a Ctrl-P held back. What did
    not go because the session ended is not typed anywhere: it ended."""
    stream = held.attach(sid, **({"since": seen["offset"]} if "offset" in seen else {"most": most}))
    messages = iter(stream)
    first = next(messages)["ok"]
    if first.get("type") != "terminal":
        stream.close()
        raise held.Conflict("this session is a chat, not a terminal: open it in the web UI")
    os.write(stdout, base64.b64decode(first["printed"]))
    seen["offset"] = first["offset"]
    ended, taken = {}, []
    sent, typed_last = 0, collections.deque(maxlen=TYPED)  # the lines sent, and of the last ones typed (number, bytes)
    wake, woken = os.pipe()  # the thread that prints says so here when there is nothing more to print

    def printing():
        try:
            for message in messages:
                if "o" in message:
                    data = base64.b64decode(message["o"])
                    try:
                        os.write(stdout, data)
                    except OSError:  # the terminal is gone: the loop below hears of it too
                        break
                    seen["offset"] += len(data)
                elif "taken" in message:
                    taken.append(message["taken"])
                elif message.get("event", {}).get("type") == "exit":
                    ended["code"] = message["event"]["code"]
                elif "end" in message:
                    ended.setdefault("code", first["session"]["exit"])
        except Exception:  # noqa: BLE001  outside the protocol: as if the daemon went
            ended.pop("code", None)
        finally:
            os.write(woken, b"x")  # it ended, or the daemon went: the loop below always hears of it
    printer = threading.Thread(target=printing, daemon=True)
    printer.start()

    def over(sending=b"", detach=False):  # once the stream has ended: how the session did, None when the daemon went,
        os.read(wake, 1)  # `sending`, and what was sent before it that the daemon did not take, kept for the next one
        printer.join()
        if "code" in ended:
            return "ended", ended["code"]
        keys["sending"] = b"".join(data for number, data in typed_last if taken and number > taken[0]) + sending
        keys["detach"] = detach
        return None

    def send(line):  # its number, 0 where it did not go
        nonlocal sent
        sent += 1
        number = sent  # its own: a resize may come in between (SIGWINCH)
        return number if stream.send(line) else 0

    def resized(*_):
        size = size_of(stdout)
        if size:
            send({"size": size})
    before = None
    if threading.current_thread() is threading.main_thread():
        before = signal.signal(signal.SIGWINCH, resized)
    size = size_of(stdout)
    if size and redraw:  # a size it is not, then the one it is: what runs there hears of both
        send({"size": [size[0], max(1, size[1] - 1)]})
    resized()
    try:
        sending, detach = keys.pop("sending", b""), keys.pop("detach", False)
        if first["session"]["exit"] is not None:  # it ended meanwhile: nothing to type to
            sending, detach = b"", False
        while True:
            if sending:
                number = send({"in": base64.b64encode(sending).decode()})
                if not number:
                    return over(sending, detach)  # it hung up: as the session ended, or as the daemon went
                typed_last.append((number, sending))
                sending = b""
            if detach:
                return "detached", None
            ready, _, _ = select.select([stdin, wake], [], [])
            if wake in ready:
                return over()
            try:
                data = os.read(stdin, 4096)
            except OSError:
                data = b""
            if not data:  # the terminal is gone: the session runs on
                return "detached", None
            sending, keys["held"], detach = typed(data, keys["held"])
    finally:
        if before is not None:
            signal.signal(signal.SIGWINCH, before)
        stream.close()
        printer.join()  # it ends with its stream, and only then is what it writes to let go of
        os.close(wake)
        os.close(woken)
