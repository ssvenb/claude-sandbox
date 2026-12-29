"""The sessions: every run held on this machine, whoever started it, and all that is known of each.
One Sessions is what the daemon (daemon.py) keeps and serves; the service client is how the driver interface
reaches it. A session's process runs under a holder of its own (the driver interface's holder.py) in a container of its own (contained.py), so neither a restart
of the daemon nor one of a driver ends it: the next daemon takes every session back, running or ended,
from what is kept of it in the service's namespace of the storage port (KEEPS). It looks for no holder and
no process: a holder connects to it and says what its process prints and how it ended (SBX-27), and a session
whose holder stays away has ended without saying how (SBX-28). What becomes of its container the daemon says (gone, failed, stopped).

The conversation of a chat lives here and nowhere else: its events folded, the prompts that have
not reached its agent, the question that is open, its side chats. A client is told it whole
(snapshot) and then event by event (listen), and what a list says of it (summary) whenever that
changes (watch). Nothing here knows an agent, a plugin or a project.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import queue
import re
import secrets
import threading
import time
from pathlib import Path

from common.host import Repeated, get_logger
from orchestration.host.storage import Failed, PortError, Storage

LOG = get_logger("sandbox service")  # the session daemon's diagnostics (LOG-08)

# What is kept of a session, each by its id: who it is, what the daemon knows of it (a chat's conversation
# folded), what its process printed and how it ended, as its holder said it.
KEEPS = {"sessions": ("record", 1), "conversations": ("blob", 1), "output": ("log", 1), "exits": ("record", 1)}
# And, by its id and the container's, the end of the log of each of its run's own containers that was removed (SBX-60): a line of JSON that says which it was, then the log.
OF_CONTAINERS = {"containers": ("log", 2)}
# What is kept of a run, by its id on the services, whichever sessions it has meanwhile: the prompts that its chats ended without, once it was resumed
# in a terminal (SBX-52): {the chat's id: their events}. The run's next chat shows them, and they are gone with it, or with the run.
OF_RUNS = {"undelivered": ("blob", 1)}
AWAY = 10.0  # seconds a session's holder may hold no connection before the session has ended (SBX-28)
RESTARTED = 30.0  # seconds it may after the daemon started, and has for its first one from its container's start on (SBX-35)
NEVER = float("inf")
# Of a session, what never changes (`sessions`) and what the daemon before this one knew of it (`conversations`).
META = ("id", "ui", "run_id", "key", "started", "meta", "locks")
SAVED = ("exit", "events", "info", "todos", "tasks", "ready", "state", "waiting", "pending", "title", "tool",
         "said", "cost", "context", "sent", "offset", "sides", "sided", "stopped_in", "killed", "resuming",
         "numbered", "lines", "showed", "held", "plan")  # `numbered` to `showed` of a chat
CONFIRMED = 10.0  # seconds the agent's bridge has to say that it has a line before the line is sent again (SBX-44)

UIS = ("chat", "terminal")  # what a session's stdio is: a chat bridge's wire, or a terminal someone attaches theirs to
PIECE = 1 << 20  # bytes of what a session printed taken in at once from its log
TAIL = 1 << 16  # bytes of what a terminal session printed last that someone attaching is shown
SIZE = (24, 80)  # a terminal's rows and columns until it is told
RUN_ID = re.compile(r"[0-9a-f]{6}")
EFFORT = re.compile(r"[a-z]{1,20}")  # a reasoning effort's name: whichever the agent knows is its bridge's business
MODEL = re.compile(r"[^\x00-\x1f\x7f]{1,200}")  # a model's id, as its agent names it (some are JSON): the bridge's business too
STATES = {"working", "idle", "question"}  # what a chat's agent says it is doing
RS = b"\x1e"  # leads each chat event on a chat session's stdout; any other line is boot output
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[\x00-\x08\x0b-\x1f]")
BOOT_LINES = 400  # of boot output kept for a client
EVENTS = 20000  # chat events kept per session, the oldest dropped first, but for a question that is open (SBX-61)
BRIEF = 400  # characters of a value kept in a tool call's brief


class NotFound(Exception):
    """No such session, or no such side chat of it."""


class Conflict(Exception):
    """Not now: the session has ended, or its agent is not ready."""


def brief(given):
    """A tool call's input, each of its texts cut to its first line: enough to say what the call
    runs, reads or looks for, without what it writes."""
    if not isinstance(given, dict):
        return {}
    return {k: v.strip().splitlines()[0][:BRIEF] for k, v in given.items() if isinstance(v, str) and v.strip()}


IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
IMAGES, IMAGE_BYTES = 8, 5 << 20  # to a prompt, and each one's size: what the model's API takes


def pictures(images):
    """The pictures pasted into a prompt, checked: each its media type and its bytes in base64."""
    if images is None:
        return []
    if not isinstance(images, list) or len(images) > IMAGES:
        raise ValueError(f"a prompt takes up to {IMAGES} images")
    for p in images:
        if not isinstance(p, dict) or p.get("type") not in IMAGE_TYPES or not isinstance(p.get("data"), str):
            raise ValueError("an image is a PNG, JPEG, GIF or WebP")
        if len(p["data"]) * 3 // 4 > IMAGE_BYTES:
            raise ValueError("an image is at most 5 MB")
        try:
            base64.b64decode(p["data"], validate=True)
        except ValueError:
            raise ValueError("an image's data is base64") from None
    return [{"type": p["type"], "data": p["data"]} for p in images]


FILES, FILE_BYTES = 8, 10 << 20  # files attached to a prompt, and each one's size


def uploads(files):
    """The files attached to a prompt that are not pictures, checked: each its name and its bytes in base64."""
    if files is None:
        return []
    if not isinstance(files, list) or len(files) > FILES:
        raise ValueError(f"a prompt takes up to {FILES} files")
    for f in files:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("data"), str):
            raise ValueError("a file is its name and its data")
        if not f["name"].strip() or "/" in f["name"] or "\\" in f["name"] or "\0" in f["name"] or f["name"] in (".", ".."):
            raise ValueError("a file's name is a plain name, without a folder")
        if len(f["data"]) * 3 // 4 > FILE_BYTES:
            raise ValueError("a file is at most 10 MB")
        try:
            base64.b64decode(f["data"], validate=True)
        except ValueError:
            raise ValueError("a file's data is base64") from None
    return [{"name": f["name"], "data": f["data"]} for f in files]


def fold(e, events, blocks, tools):
    """A streamed event into the one it belongs to in `events`: text into its block, a tool call's
    input and its result into the call. Returns that event (none for a result without its call)."""
    kind = e["type"]
    if kind in ("delta", "text"):
        block = blocks.get(e.get("id"))
        if block is None:
            block = blocks[e.get("id")] = {**e, "type": "text", "text": ""}
            events.append(block)
        block["text"] = block["text"] + e.get("text", "") if kind == "delta" else e.get("text", "")
        return block
    tool = tools.get(e.get("id"))
    if kind == "tool":
        if tool is None:
            tool = tools[e.get("id")] = dict(e)
            events.append(tool)
        else:
            tool.update(e)
    elif tool is not None:  # its result
        tool.update(output=e.get("output", ""), error=bool(e.get("error")), done=not e.get("partial"))
    return tool


# --- one session -------------------------------------------------------------------------------------

class Session:
    """One session: a process under its holder (holder.py), which outlives this daemon, and what is
    known of it. A chat's (`ui` "chat") is an agent behind its chat bridge: its stdout is boot output
    until the bridge speaks, then chat events (../container/chat-wire.mjs), each line led by RS.
    Every event is kept in `events` so a client that attaches later (or again) starts from the whole
    conversation; streamed text is folded into the block it belongs to on the way in.

    What it runs is its starter's business: its argv, which Sessions.starts is handed once the session is kept. So is `meta` (which
    project, as which role), kept and handed back as it came. `plan`: what the service keeps of a run's plan (planned.py). `run_id` names its sandbox's
    container; `key` is what makes two sessions the same run; `locks` are
    what it holds while it runs, which no other running session may hold at once (Sessions.start).

    A terminal's (`ui` "terminal") is a run someone attaches their terminal to: bytes both ways,
    nothing of them understood, and what it printed kept in its log alone."""

    def __init__(self, sessions, *, ui, run_id, key, meta=None, info=None, title="", locks=None, plan=None, begins=None):
        self.all, self.lock = sessions, sessions.lock
        self.id = secrets.token_hex(4)
        self.ui, self.run_id, self.key = ui, run_id, key
        self.locks = dict(locks or {})  # {name: what it is}: held while it runs
        self.meta = dict(meta or {})  # the starter's own: which project, as which role, on which branch
        self.started, self.exit = time.time(), None
        self._fresh()
        self.plan = plan
        self.info = dict(info or {})  # what its agent offered the last time, until it says so itself
        self.title = title
        self.dir = sessions.dir / self.id
        self.dir.mkdir(mode=0o700, parents=True)
        try:
            if begins is not None:
                begins(self)  # what it takes over, and its first message: kept before there is a session to find (SBX-45)
            self._ask("log.append", "output", data=b"")  # there from the start, though its process prints nothing
            self._keep()
            self._ask("record.put", "sessions", value={k: getattr(self, k) for k in META})
        except (OSError, PortError):
            self.forget()
            raise

    def _ask(self, op, collection, **fields):
        """The storage port's answer on this session's item in `collection`."""
        return self.all.store.ask(op, {"collection": collection, "key": [self.id], **fields})

    def forget(self):
        """Nothing kept of it any more, first the record it is found by; nor its directory. A holder of it is refused from here on, and ends its
        process (SBX-29)."""
        self.forgotten = True
        for collection, (shape, _) in KEEPS.items():
            try:
                self._ask(f"{shape}.remove", collection)
            except PortError as e:
                LOG.warning(f"session {self.id}: not everything kept of it could be removed: {e}; it is gone from the list all the same")
        self.all.forget_logs(self.id)
        with contextlib.suppress(OSError):  # gone with its last item
            self.dir.rmdir()
        self.all.tidy(self.id)

    # --- its holder's connection (SBX-27) -----------------------------------------------------------------

    def held_by(self):
        """Its holder is connected: (what the holder is told next, a queue; the byte of the output it is to send from
        on), what waited for it told first. Conflict for a session that has ended. Caller holds `lock`."""
        if self.exit is not None:
            raise Conflict(f"session {self.id} has ended")
        self._catch_up()
        if self.holder is not None:  # the one connection of it before, whose end is not heard of yet
            self.holder.put(None)
        self.holder, waiting, self.waiting_for_it = queue.Queue(), self.waiting_for_it, []
        self.all.holders.add(self.holder)
        if not self.held:
            self.held = True
            self.save()
        self.gone_out, self.tries, self.missed = 0, 0, None  # what was sent on the connection before may be lost (SBX-44)
        self._go()
        for message in waiting:
            self.holder.put(message)
        if self.stopped_in is not None and {"hangup": True} not in waiting:  # stopped, and the daemon went before it was told
            self.holder.put({"hangup": True})
        return self.holder, self.have

    def heard(self, q, message):
        """What its holder says on the connection `q`: a part of what its process printed, put into its log before anybody is shown it
        or the holder told that it is had, or how it ended. Where it cannot be put, the connection ends: the holder, which has it still, says it
        again on the next."""
        with self.lock:
            if self.holder is not q or self.exit is not None:
                return
            try:
                if "o" in message:
                    data, at = base64.b64decode(message["o"]), self.have
                    self.have = self._ask("log.append", "output", data=data)
                    self._data(data[max(0, self.offset + len(self.partial) - at):])
                    q.put({"have": self.have})
                    self.keeping.succeeded()
                elif isinstance(message.get("exit"), int):
                    self._ask("record.put", "exits", value=message["exit"])
                    self.ended(message["exit"])
                    q.put(None)
            except PortError as e:
                self.keeping.failed(str(e), "its holder keeps it and says it again")
                self._away()
                q.put(e)

    def _catch_up(self):
        """What is in its log and was not taken in yet (a daemon that went in between, an append cut short) taken in. Caller holds `lock`."""
        while (found := self._ask("log.read", "output", start=self.offset + len(self.partial), most=PIECE)) and found["data"]:
            self._data(found["data"])
        self.have = found["end"] if found else 0

    def _away(self):
        self.holder, self.until = None, time.monotonic() + AWAY

    def let_go(self, q):
        """The holder's connection `q` ended: another within AWAY s, or it is gone (SBX-28)."""
        with self.lock:
            self.all.holders.discard(q)
            if self.holder is q:
                self._away()
                if self.exit is None and self.id not in self.all.sessions:  # deleted: its holder is refused, and ends it
                    self.forget()

    def _ctl(self, message):
        """Told its holder, now or as soon as it is connected."""
        with self.lock:
            if self.holder is not None:
                self.holder.put(message)
            else:
                self.waiting_for_it.append(message)

    def ended(self, code):
        """Its process ended with `code`. Caller holds `lock`."""
        self._end(code)
        if self.id not in self.all.sessions:  # deleted while it ran: drop() left the rest to us
            self.forget()
        else:
            self.save()

    def lost(self, status=None):
        """Its holder is gone: it said how its process ended; else it went without a word, killed with
        the machine (a reboot): resumed by its starter (`lost`). `status`: with which its container ended, where that is known. Caller holds
        `lock`."""
        said, code = self._exited()
        self.revive = not said
        self._take_in()
        if status is not None and not said:
            code = status
        self.ended(code)

    # --- what becomes of its container, as the daemon hears of it ----------------------------------------------

    def launched(self):
        """Its container runs: its holder has RESTARTED s to connect (SBX-35)."""
        with self.lock:
            if self.holder is None and not self.held:
                self.until = time.monotonic() + RESTARTED

    def gone(self, status, why):
        """SBX-34: its container has ended, or is there no more, and its holder did not say how its process did; `why` is said where it
        is read."""
        with self.lock:
            if self.exit is None:
                self._say(why)
                self.lost(status)

    def failed(self, why, status=1):
        """SBX-35: there is no process of it, and never was one that connected: ended, for its starter not to resume by itself."""
        with self.lock:
            if self.exit is None:
                self._say(why)
                self.ended(status)

    def stopped(self, why):
        """SBX-49: there is no process of it, since its start was cut short: ended as a stop ends it."""
        with self.lock:
            if self.exit is None:
                self._stopping()
                self._say(why)
                self.ended(-1)

    def _say(self, text):
        """The service's own word as its session ends, after all its process printed. Caller holds `lock`."""
        self._take_in()
        line = f"{chr(10) if self.partial else ''}❌ sandbox: {text}\n"
        try:
            self._ask("log.append", "output", data=(line if self.ui == "chat" else line.replace("\n", "\r\n")).encode())
        except PortError as e:
            LOG.warning(f"session {self.id}: {text}; it is not shown there: {e}")
        self._take_in()

    def _take_in(self):
        """_catch_up(), for a daemon that goes on without what cannot be read."""
        try:
            self._catch_up()
        except PortError as e:
            LOG.warning(f"session {self.id}: the last of what it printed cannot be read: {e}; it is left out")

    def _exited(self):
        """How its holder said it ended: (whether it said so, the exit status). -1 where it did not, or
        what it said cannot be read."""
        try:
            found = self._ask("record.get", "exits")
        except PortError:
            return True, -1
        code = found and found["value"]
        return found is not None, code if isinstance(code, int) else -1

    def save(self):
        """What a server started later takes it back from. Caller holds `lock`. Replaced whole: a
        daemon that goes as it writes (one that leaves exits under its pumps) leaves the state
        saved before, never one cut short that the next could not read."""
        try:
            self._keep()
        except PortError as e:  # the state saved before stays
            LOG.warning(f"session {self.id}: {e}; what was kept of it before stays")

    def _keep(self):
        """save(), PortError where it cannot be kept. Caller holds `lock`."""
        if not self.forgotten:
            self._ask("blob.put", "conversations", data=json.dumps(self.saved()).encode())
            self.kept_to = self.numbered

    @classmethod
    def restore(cls, sessions, meta, saved):
        """A session the daemon before this one left: its holder's to take up again, or ended."""
        s = cls.__new__(cls)
        s.all, s.lock = sessions, sessions.lock
        for k in META:
            setattr(s, k, meta[k])
        s.dir = sessions.dir / s.id
        s._fresh()
        s._load(saved)
        s.exit = saved.get("exit")
        s.taken_back = True
        s.until = NEVER  # until the daemon is on the runs' networks (Sessions.awaited)
        if s.exit is None:
            s._take_in()
        return s

    def _fresh(self):
        self.listeners, self.events = [], []
        self.forgotten = False  # deleted: nothing is kept of it any more
        self.holder, self.waiting_for_it = None, []  # what its holder is told next, while it is connected; else what waits for it
        self.held = False  # whether a holder of it has ever been connected
        self.until = NEVER  # when a holder that is not connected counts as gone: its container is still being started
        self.taken_back = False  # whether an earlier daemon started it (restore)
        self.plan = None  # what is kept of its run's plan (planned.py): no file's content
        self.tasks = []  # what its agent runs in the background right now
        self.ready, self.state = False, "idle"
        self.asking = []  # the ids of the questions that are open: not answered, not dismissed, its agent waiting on them (SBX-61)
        self.waiting = []  # (event, command) of prompts typed before `ready`; once it has ended, of all that did not reach its agent
        # The lines its bridge has not confirmed, {n, command, event? (a prompt's id)}, the numbers counted from 1 (SBX-44); what was
        # sent of them on the holder's connection (gone_out), and what the last save holds (kept_to): no line goes before it is kept.
        self.numbered, self.lines = 0, []
        self.gone_out, self.kept_to = 0, 0
        self.since, self.tries = time.monotonic(), 0  # when a line went or was confirmed last, how often they went again since
        self.missed = None  # after which line the bridge was sent the rest again, as it asked
        self.info, self.todos = {}, []
        self.pending = {}  # the model and effort it was started at (start's) or picked at before `ready`, sent ahead of the waiting prompts then
        self.title = self.said = ""
        self.tool = None  # the tool call it is in right now, in brief: what a list says it is doing
        self.revive = False  # gone without a word while no daemon listened (a reboot): `lost`, for its starter to resume
        self.cost, self.context, self.sent = None, None, 0
        self.blocks, self.tools, self.boot = {}, {}, None  # where streamed text, results and boot lines go
        self.offset, self.partial = 0, b""  # how much of its output `events` has taken in, and the line it is in
        self.have = 0  # up to which byte its output is in its log
        self.keeping = Repeated(LOG, f"session {self.id}: keeping what its process says")  # a repeated operation (LOG-34)
        self.saving = Repeated(LOG, f"session {self.id}: keeping its conversation")  # another (look)
        # Its side chats, where the run's conversation is asked about beside it: id → {id, title,
        # state, events}, the ids counted up (`sided`), and where each one's streamed text and results go.
        self.sides, self.sided, self.side_maps = {}, 0, {}
        # What it was doing when it stopped (stopped_in: its status as shown, killed: what ran in
        # the background), and what a resumed run carries on from that, once its agent is ready.
        self.stopped_in, self.killed, self.resuming = None, [], None
        self.showed = []  # the chats whose prompts its conversation began with (show)

    def saved(self):
        return {k: getattr(self, k) for k in SAVED}

    def _load(self, saved):
        for k in SAVED:
            if k in saved:
                setattr(self, k, saved[k])
        # Streamed text and results go into the event they belong to, and a waiting prompt is the
        # very event the page shows: one object each, as they were before the save.
        self.blocks = {e.get("id"): e for e in self.events if e["type"] == "text"}
        self.tools = {e.get("id"): e for e in self.events if e["type"] == "tool"}
        self.boot = self.events[-1] if self.events and self.events[-1]["type"] == "boot" else None
        self.asking = [e.get("id") for e in self.events if e["type"] == "ask" and not e.get("done") and "answers" not in e]
        users = {e.get("id"): e for e in self.events if e["type"] == "user"}
        self.waiting = [(users.get(e.get("id"), e), command) for e, command in self.waiting]
        self.kept_to = self.numbered
        self.side_maps = {sid: ({e.get("id"): e for e in side["events"] if e["type"] == "text"},
                                {e.get("id"): e for e in side["events"] if e["type"] == "tool"})
                          for sid, side in self.sides.items()}

    def _data(self, data):
        if self.ui == "terminal":  # bytes for whoever is attached, and nothing kept: its log has them
            with self.lock:
                self.offset += len(data)
                for q in self.listeners:
                    q.put(data)
            return
        *lines, self.partial = (self.partial + data).split(b"\n")
        for raw in lines:
            self._line(raw)

    def _line(self, raw):
        with self.lock:
            self.offset += len(raw) + 1
            if raw.startswith(RS):
                try:
                    event = json.loads(raw[1:])
                except ValueError:
                    return
                if isinstance(event, dict) and isinstance(event.get("type"), str):
                    self._take(event)
                return
            # A progress line redraws itself with carriage returns: its last state is what counts.
            text = ANSI.sub("", raw.decode(errors="replace").rstrip("\r").split("\r")[-1]).rstrip()
            if text:
                self._take({"type": "boot", "text": text})

    def _end(self, code):
        if self.partial:  # its last line, without a newline
            self._line(self.partial)
            self.partial = b""
        self._stopping()
        self._undelivered()
        self.exit, self.tasks = code, []
        for side in self.sides.values():
            side["state"] = "idle"
        self._tell({"type": "exit", "code": code}, keep=True)
        for q in self.listeners:
            q.put(None)
        self.all.tidy(self.id)

    def _tell(self, event, keep=False):
        """To every open page, and into the log when a page opened later needs it too."""
        if keep:
            self.events.append(event)
            self._drop_oldest()
        for q in self.listeners:
            q.put(event)
        self.all.changed(self)

    def _drop_oldest(self):
        """Of the events the latest EVENTS kept, and before them each question that is open: the next daemon knows it by its event, and a
        page opened later can answer it (SBX-61). Caller holds `lock`."""
        if (over := len(self.events) - EVENTS) > 0:
            self.events[:over] = [e for e in self.events[:over] if e["type"] == "ask" and e.get("id") in self.asking]

    def _take(self, e):
        """One event from the bridge (or a line of boot output). Caller holds `lock`."""
        kind = e["type"]
        if kind != "boot":  # it lives: what it does not confirm in time is lost on the way, not waiting for it
            self.tries = 0
        if e.get("side") is not None:
            return self._side(e)
        if kind == "boot":  # one growing entry, so the log is not a line per build step
            if self.boot is None or self.events[-1:] != [self.boot]:
                self.boot = {"type": "boot", "text": ""}
                self.events.append(self.boot)
            self.boot["text"] = "\n".join((self.boot["text"] + "\n" + e["text"]).lstrip("\n").splitlines()[-BOOT_LINES:])
            return self._tell(e)
        if kind in ("delta", "text", "tool", "result"):
            into = fold(e, self.events, self.blocks, self.tools)
            if kind == "tool" and not e.get("parent"):
                self.tool = {"name": str(e.get("name")), "input": brief(e.get("input"))}
            elif kind in ("delta", "text") and into.get("kind") != "thinking" and not into.get("parent"):
                self.said = into["text"].strip()  # whole: the dashboard's extended view shows it all
            return self._tell(e)
        if kind == "status":
            if e.get("state") in STATES:
                self.state = e["state"]
                if self.state != "working":
                    self.tool = None
            return self._tell({"type": "status", "state": self.status()})
        if kind == "ready":
            self.info = {**self.info, **{k: v for k, v in e.items() if k != "type" and v is not None}}
            for command in self.pending.values():  # the pick shows until the agent says it took it
                self.info[command["type"]] = command.get("id", command.get("level"))
            first, self.ready = not self.ready, True
            self._tell({"type": "ready", **self.info})
            if first:  # the model and effort it was started at, then what was typed while the sandbox started
                pending, self.pending = self.pending, {}
                commands = [(command, None) for command in sorted(pending.values(), key=lambda c: c["type"] != "model")]  # an effort is the model's
                if self.resuming:  # stopped mid-turn or mid-question: it goes on from there
                    commands.append(({"type": "prompt", "text": carry_on(self.resuming)}, None))
                    self._tell({"type": "notice", "level": "info", "text": "This session was stopped while "
                                + ("it worked" if self.resuming["state"] == "working" else "it asked you something")
                                + ": it carries on where it left off."}, keep=True)
                    self.resuming, self.state = None, "working"
                waiting, self.waiting = self.waiting, []
                if waiting:
                    self.state = "working"
                for event, command in waiting:
                    commands.append((command, event["id"]))
                for command, event_id in commands:
                    self._line_up(command, event_id)
                self.save()  # first: a daemon killed right after takes `ready` from here, and sends nothing twice
                self._go()
                self._tell({"type": "status", "state": self.status()})
            return
        if kind in ("model", "effort"):
            self.info[kind] = e.get("id" if kind == "model" else "level")
            return self._tell(e)
        if kind == "todos":
            self.todos = e.get("items") if isinstance(e.get("items"), list) else []
            return self._tell(e)
        if kind == "tasks":  # the whole set each time: a page opened later gets the latest
            self.tasks = [t for t in e.get("items") or [] if isinstance(t, dict)] if isinstance(e.get("items"), list) else []
            return self._tell(e)
        if kind == "asked":
            for ask in self.events:
                if ask.get("type") == "ask" and ask.get("id") == e.get("id"):
                    ask["done"] = True
            self._tell(e)
            return self._asks(e.get("id"), False)
        if kind == "turn":
            if isinstance(e.get("cost"), (int, float)):
                self.cost = e["cost"]
            if isinstance(e.get("context"), dict):
                self.context = e["context"]
        if kind == "got":
            return self._got(e.get("n"))
        if kind in ("hello", "progress"):
            return self._tell(e)
        self._tell(e, keep=True)  # user, ask, turn, notice, and whatever a bridge adds
        if kind == "ask":
            self._asks(e.get("id"), True)

    def _asks(self, question, is_open):
        """The question is open from now on, or no more; the status told where that changes it (SBX-61). Caller holds `lock`."""
        before = self.status()
        self.asking = [q for q in self.asking if q != question] + ([question] if is_open else [])
        if self.status() != before:
            self._tell({"type": "status", "state": self.status()})

    def _side(self, e):
        """One event of a side chat: kept with that chat, apart from the run's conversation, which
        (its state, what the dashboard shows of it) knows nothing of it. Caller holds `lock`."""
        sid, kind = str(e["side"]), e["type"]
        if sid not in self.sides:  # one a resumed run still has, replayed by its bridge
            if not sid.isdigit() or kind == "status":
                return
            self.sides[sid] = {"id": sid, "title": "", "state": "idle", "events": []}
            self.sided = max(self.sided, int(sid))
        side = self.sides[sid]
        if kind in ("delta", "text", "tool", "result"):
            fold(e, side["events"], *self.side_maps.setdefault(sid, ({}, {})))
        elif kind == "status":
            side["state"] = e["state"] if e.get("state") in STATES else "idle"
        elif kind != "progress":
            if kind == "user":
                side["title"] = side["title"] or " ".join(str(e.get("text")).split())[:80]
            side["events"].append(e)
            del side["events"][:-EVENTS]
        self._tell(e)

    def chat(self):
        """Refuses what only a chat takes."""
        if self.ui != "chat":
            raise Conflict("this session runs in a terminal: attach to it there (run.sh --attach)")

    def type(self, data):
        """What someone attached to a terminal session typed."""
        if self.ui == "terminal" and self.exit is None:
            self._ctl({"in": base64.b64encode(data).decode()})

    def resize(self, rows, cols):
        """An attached terminal's size, for the session's own to take."""
        if self.ui == "terminal" and self.exit is None and all(isinstance(n, int) and 0 < n < 10000 for n in (rows, cols)):
            self._ctl({"size": [rows, cols]})

    def printed(self, most=TAIL, since=None):
        """The last of what a terminal session printed, as its log has it (all of it with
        `most` None), or what it printed from its byte `since` on (someone attaching anew, who saw
        the rest). Caller holds `lock`: up to what was handed on so far, and not a byte more."""
        start = 0 if most is None else max(0, self.offset - most)
        if isinstance(since, int):
            start = min(self.offset, max(0, since))
        try:
            found = self._ask("log.read", "output", start=start, most=self.offset - start)
        except PortError as e:
            LOG.warning(f"session {self.id}: what it printed cannot be shown: {e}; what follows is")
            found = None
        return found["data"] if found else b""

    def side(self, sid, text, close=False):
        """A question for a side chat (a new one without `sid`), or the end of one. Says which."""
        self.chat()
        with self.lock:
            if close:
                if str(sid) not in self.sides:
                    raise NotFound("no such side chat")
                if self.ready and self.exit is None:
                    self._command({"type": "side", "id": str(sid), "close": True})
                del self.sides[str(sid)]
                self.side_maps.pop(str(sid), None)
                self._tell({"type": "side-closed", "side": str(sid)})
                return str(sid)
            if self.exit is not None:
                raise Conflict("this session has ended: resume it to go on")
            if not (self.ready and self.info.get("sides")):
                raise Conflict("this agent takes no side chats" if self.ready else "the agent is not ready yet")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("a question is text")
            if sid is not None and str(sid) not in self.sides:
                raise NotFound("no such side chat")
            new = sid is None
            sid = str(self.sided + 1 if new else sid)
            self._command({"type": "side", "id": sid, "text": text})
            self.sided += new
            self._side({"type": "user", "side": sid, "text": text})
            self._side({"type": "status", "side": sid, "state": "working"})
            self.save()
            return sid

    # --- what goes to its agent (SBX-44, SBX-45) -------------------------------------------------------------

    def _send(self, command):
        self._ctl({"in": base64.b64encode(line_of(command)).decode()})

    def _command(self, command):
        """A command that is no prompt, to its agent, which is ready: numbered and kept first, so that no
        number is ever given twice. Where it cannot be kept it goes without one, once and unconfirmed: an agent can be interrupted
        though the disk is full. Caller holds `lock`."""
        self._line_up(command)
        try:
            self._keep()
        except PortError as e:
            self.lines.pop()
            self.numbered -= 1
            LOG.warning(f"session {self.id}: {e}; what its agent is told goes without being kept")
            return self._send(command)
        self._go()

    def _line_up(self, command, event_id=None):
        self.numbered += 1
        self.lines.append({"n": self.numbered, "command": command, **({"event": event_id} if event_id else {})})

    def _go(self):
        """The lines that are kept and have not gone on this connection of its holder's; with none, they go once there is one. Caller holds `lock`."""
        if self.holder is None:
            return
        for line in self.lines:
            if self.gone_out < line["n"] <= self.kept_to:
                self._send({**line["command"], "n": line["n"]})
                self.gone_out, self.since = line["n"], time.monotonic()

    def _again(self):
        """Every line that is not confirmed, from the first on. Caller holds `lock`."""
        self.gone_out = 0
        self._go()

    def _got(self, n):
        """The bridge has every line up to `n`. One that says so again asks for the next: it got one that came too early. Caller holds `lock`."""
        if isinstance(n, bool) or not isinstance(n, int) or not self.lines:
            return
        if n < self.lines[0]["n"]:
            if self.missed != n and self.gone_out:  # once: each line that came too early is answered so
                self.missed = n
                self._again()
            return
        had = [line for line in self.lines if line["n"] <= n]
        self.lines = self.lines[len(had):]
        self.since, self.tries, self.missed = time.monotonic(), 0, None
        users = {e.get("id"): e for e in self.events if e["type"] == "user"} if any("event" in line for line in had) else {}
        for line in had:
            if line.get("event") in users:
                self._reached(users[line["event"]])

    def _reached(self, event):
        """A prompt its agent has: after what came while it waited (what a resumed run's bridge replayed, say), before what still waits;
        the page moves it there too. Caller holds `lock`."""
        event.pop("queued", None)
        if any(e is event for e in self.events):
            later = [e for e in self.events if e["type"] == "user" and e.get("queued")]
            moved = {id(e) for e in (event, *later)}
            self.events[:] = [*(e for e in self.events if id(e) not in moved), event, *later]
        self._tell({"type": "sent", "id": event["id"]})

    def look(self):
        """SBX-44: what was not confirmed in time sent again; twice as long after each time that nothing came of, so that an agent which
        takes nothing for an hour is not sent a big prompt hundreds of times. Caller holds `lock`."""
        if not (self.lines and self.ready and self.exit is None and self.stopped_in is None and self.holder is not None):
            return
        if self.kept_to < self.numbered:  # what could not be kept as its agent got ready
            if time.monotonic() < self.since + 1:
                return
            self.since = time.monotonic()
            try:
                self._keep()
                self.saving.succeeded()
                self._go()
            except PortError as e:
                self.saving.failed(e.message, "what its agent is to get waits until it can be")
        elif time.monotonic() >= self.since + CONFIRMED * 2 ** self.tries:
            self.tries += 1
            self._again()

    def _undelivered(self):
        """SBX-45: it ends: the prompts its agent has not said it has are marked so, for the run's next session (carry()), as are those
        that waited for the agent. Caller holds `lock`."""
        users = {e.get("id"): e for e in self.events if e["type"] == "user"}
        lines, self.lines = self.lines, []
        self.waiting = [*((users.get(line["event"], {"id": line["event"]}), line["command"]) for line in lines if "event" in line), *self.waiting]
        for line in lines:
            if line["command"]["type"] in ("model", "effort"):  # a pick it never took
                self.pending[line["command"]["type"]] = line["command"]
        for event, _ in self.waiting:
            event.pop("queued", None)
            event["undelivered"] = True
            self._tell({"type": "undelivered", "id": event["id"]})

    def prompt(self, text, images=None, files=None, nonce=None):
        """A message of the user's, with the pictures pasted into it and the files attached: to the
        agent at once, or kept until it is ready. Of a file, the page's events keep only its name.
        `nonce`, the page's own name for the message, goes on its event: the page knows it as the
        one it already shows, and a message sent again under it (the page could not tell it
        arrived) is taken once."""
        self.chat()
        images, files = pictures(images), uploads(files)
        if not isinstance(text, str) or not (text.strip() or images or files):
            raise ValueError("a prompt is text")
        if nonce is not None and not (isinstance(nonce, str) and 0 < len(nonce) <= 64):
            raise ValueError("a nonce is a short string")
        with self.lock:
            if self.exit is not None:
                raise Conflict("this session has ended: resume it to go on")
            if nonce and any(e.get("nonce") == nonce for e in self.events if e["type"] == "user"):
                return
            before = self.title, self.state
            event, command = self._accept(text, images, files, nonce)
            try:
                # Kept before it goes and before the driver is answered: it is in nothing its process prints.
                self._keep()
            except PortError as e:
                self.events.pop()
                self.sent -= 1
                self.title, self.state = before
                if not self.ready:
                    self.waiting.pop()
                else:
                    self.lines.pop()
                    self.numbered -= 1
                raise Failed(f"the message cannot be kept, and is not sent: {e.message}") from None
            self._drop_oldest()
            self._tell(event)
            self._tell({"type": "status", "state": self.status()})
            self._go()

    def _accept(self, text, images, files, nonce=None):
        """The prompt put in the conversation, and in line for its agent: its event and its command. Caller holds `lock`."""
        self.sent += 1
        self.title = self.title or " ".join(text.split()) or ("File" if files and not images else "Image")
        command = {"type": "prompt", "text": text, **({"images": images} if images else {}), **({"files": files} if files else {})}
        event = {**event_of(command), "id": f"u{self.sent}", **({"nonce": nonce} if nonce else {}), "queued": True}
        if not self.ready:
            self.waiting.append((event, command))
        else:
            self.state = "working"
            self._line_up(command, event["id"])
        self.events.append(event)
        return event, command

    def tell(self, command):
        """interrupt, answer, model, effort, task, background: straight to the bridge, which knows what
        they mean. A model or an effort picked shows at once; before its agent is ready it waits
        for it, the last pick of each winning."""
        self.chat()
        with self.lock:
            picked = self.exit is None and command.get("type") in ("model", "effort")
            if self.ready and self.exit is None:
                self._command({k: v for k, v in command.items() if k != "n"})  # its number is the service's to give
            elif picked:
                self.pending[command["type"]] = command
            if command.get("type") == "answer":
                for ask in self.events:
                    if ask.get("type") == "ask" and ask.get("id") == command.get("id"):
                        ask["answers"] = None if command.get("cancel") else command.get("answers")
                self._asks(command.get("id"), False)
            if picked:  # what its next turn runs on, as its agent takes commands in order (the efforts are the model's)
                self.info[command["type"]] = command.get("id", command.get("level"))
                self.all.changed(self)

    def snapshot(self, most=TAIL, since=None):
        """Everything a page needs to draw the session from nothing; of a terminal's, the last of
        what it printed (`most` bytes, all with None; or from its byte `since` on) and how many
        bytes it has printed by now (`offset`). Caller holds `lock`."""
        if self.ui == "terminal":
            return {"type": "terminal", "printed": base64.b64encode(self.printed(most, since)).decode(), "offset": self.offset,
                    "session": self.summary()}
        # Copies, as each event is added to in place: it is sent off once `lock` is let go, and what came by then follows it.
        return {"type": "snapshot", "events": [dict(e) for e in self.events], "info": dict(self.info), "todos": self.todos, "tasks": self.tasks,
                "sides": [{**side, "events": [dict(e) for e in side["events"]]} for side in self.sides.values()], "ready": self.ready, "status": self.status(), "session": self.summary()}

    def stop(self):
        if self.exit is not None:
            return
        self._stopping()
        self._ctl({"eof": True})
        # Its process and that one's group, which the holder started: a run ends then and closes on this service, which removes the containers
        # tied to it (SBX-14), its agent's among them. None is removed by its name here, which another run's may have (INST-147).
        self._ctl({"hangup": True})
        with self.lock:
            self.save()  # a daemon started meanwhile hangs it up

    def _stopping(self):
        """Notes what it is doing as it stops, before its bridge's last words (idle, on its way out)
        or its end clear that: what a resumed run carries on from (carry())."""
        with self.lock:
            if self.stopped_in is None and self.exit is None:
                self.stopped_in = self.shown()
                self.killed = [str(t.get("text") or t.get("id")) for t in self.tasks]
                self.all.changed(self)

    def carry(self, old):
        """Takes over from the ended session of its run: its name, the prompts (SBX-45), the model and the effort
        that never reached its agent, and the turn or question it was stopped in. Caller holds `lock`."""
        self.title = self.title or old.title
        if "terminal" in (self.ui, old.ui):  # nothing of a conversation to take over, either way
            return
        if old.resuming:  # stopped again before it could carry on
            self.resuming = old.resuming
        elif old.stopped_in in ("working", "question"):
            self.resuming = {"state": old.stopped_in, "tasks": old.killed}
        self.pending.update(old.pending)  # the model and effort it was started at, which its agent never took
        for _, command in old.waiting:
            self._accept(command.get("text", ""), command.get("images"), command.get("files"))

    def show(self, left):
        """SBX-52: the conversation begins with the prompts of the run's chats before a terminal ({chat: events}), not delivered: its agent is
        not given them. Caller holds `lock`."""
        for events in left.values():
            for event in events:
                self.sent += 1
                self.events.append({**event, "id": f"u{self.sent}", "undelivered": True})

    def status(self):
        """starting until the agent is ready, then question while one is open (SBX-61), else what its bridge says: working, idle, question.
        A terminal's says nothing of itself: it works for as long as it runs."""
        if self.exit is not None:
            return None
        if self.ui == "terminal":
            return "working"
        if not self.ready:
            return "starting"
        return "question" if self.asking else self.state

    def shown(self):
        """Its status as the page shows it, and the plugins' status commands are told it (on_status)."""
        status = self.status()
        return "working" if status == "idle" and self.tasks else status  # what it started in the background runs on

    def summary(self):
        """What a list says of it: who it is, how it is doing, and nothing of its conversation but
        its name, its last words and the tool call it is in. Caller holds `lock`."""
        return {"id": self.id, "ui": self.ui, "run_id": self.run_id, "key": self.key, "meta": self.meta,
                "started": self.started, "exit": self.exit, "status": self.shown(), "ready": self.ready,
                "title": self.title, "tool": self.tool, "said": self.said, "cost": self.cost,
                "context": self.context, "waiting": len(self.waiting), "todos": self.todos, "info": dict(self.info),
                "lost": self.revive, "events": len(self.events),
                "mirror": self.all.mirrored(self.id) if self.exit is None else None}


def event_of(command) -> dict:
    """A prompt as the conversation has it: of a file its name alone."""
    return {"type": "user", "text": command.get("text", ""), **({"images": command["images"]} if command.get("images") else {}),
            **({"files": [f["name"] for f in command["files"]]} if command.get("files") else {})}


def line_of(command) -> bytes:
    """The command as a line for its bridge. One with a number has the digest of what follows it in front, under the name of the number, which
    comes last and is what whoever parses it finds: on its way through the container's input a big one goes in pieces, and with one of them
    twice, missing or in another's place it could still be read (chat-wire.mjs drops it then, and gets it again)."""
    text = json.dumps(command)
    if "n" in command:
        text = text[1:]
        text = f'{{"n": "{hashlib.sha256(text.encode()).hexdigest()}", {text}'
    return text.encode() + b"\n"


def carry_on(resuming):
    """What a resumed agent is told of the turn it was stopped in. In a tag, so a replay of the
    conversation does not show it as the user's."""
    where = ("working on your turn" if resuming["state"] == "working"
             else "waiting for the user's answer to your question (ask it again)")
    tasks = resuming.get("tasks") or []
    killed = f" What ran in the background was stopped with it: {'; '.join(tasks)}. Start again what you still need." if tasks else ""
    return (f"<session-resumed>This session was stopped while you were {where}, and has been resumed.{killed}"
            " Carry on where you left off.</session-resumed>")


# --- all of them -------------------------------------------------------------------------------------

def run_of(key: str, run_id: str) -> str:
    """The id on the services of the run that a session's `key` and `run_id` are, as the driver interface makes it (credentials.service_run) and
    names it as the run is deleted for good."""
    of = key.removesuffix(f"/{run_id}") if run_id else key
    return f"{run_id or 'none'}-{hashlib.sha256(of.encode()).hexdigest()[:8]}"


def _started(meta) -> float:
    """When a session started, as its record says; 0 where it does not."""
    at = meta.get("started") if isinstance(meta, dict) else None
    return at if isinstance(at, (int, float)) else 0


class Sessions:
    """Every session of this user: started, taken back, listed, forgotten; what is kept of them in `store`,
    the service's namespace of the storage port (this process's HOME's, by default), in
    `folder`, the service's directory. `home` is the HOME `store` is of. The daemon's: `starts(session, argv, size)` has the process
    of a session that is kept started, by its holder in its container; `absent(session)` is told of one whose holder never connected (SBX-35);
    `over(id)` of each session that has ended or is forgotten, `lock` held; `mirrored(id)` answers the mirror of a session's run, None without one.
    `lock` guards them all, and every session's events, listeners, holder and exit."""

    def __init__(self, folder, store=None, home=None, starts=lambda s, argv, size: None, absent=None, over=lambda sid: None, mirrored=lambda sid: None):
        self.dir, self.home = Path(folder), Path(home or os.environ.get("HOME") or Path.home())
        self.store = store or Storage("sandbox", {**KEEPS, **OF_CONTAINERS, **OF_RUNS}, {"HOME": str(self.home)})
        self.starts, self.tidy, self.mirrored = starts, over, mirrored
        self.absent = absent or (lambda s: s.failed("its process never connected"))
        self.lock = threading.RLock()
        self.sessions = {}
        self.watchers = []  # a queue each: the ids of the sessions whose summary changed, or went
        self.holders = set()  # what each holder that is connected is told, a queue each: a deleted session's too
        self.handed_over = False  # the daemon stops, and has told each holder all it had for it (hand_over)

    def restore(self):
        """Takes back the sessions the daemon before this one (or the web UI's server, before the
        sessions were the daemon's) left, running or ended. One whose holder said meanwhile how it ended has
        ended; any other is shown as running until its holder is back, or RESTARTED s are over from awaited() on (look)."""
        kept = self.store.ask("record.list", {"collection": "sessions"})
        for found in sorted(kept, key=lambda found: _started(found.get("value"))):
            [sid] = found["key"]
            with self.lock:
                try:
                    if "error" in found:
                        raise ValueError(found["error"]["message"])
                    last = self.store.ask("blob.get", {"collection": "conversations", "key": [sid]})  # what the last daemon knew of it
                    s = Session.restore(self, {**found["value"], "id": sid}, json.loads(last) if last else {})
                except Exception as e:  # noqa: BLE001 - whatever it is: one broken session must not keep the daemon from the rest
                    LOG.warning(f"could not take back session {sid}: {e or type(e).__name__}; it is left out")
                    continue
                for old in [o for o in self.sessions.values() if s.key and o.key == s.key and o.exit is not None]:
                    self.drop(old)  # the daemon went as this one had just taken over from it: its prompts are here (SBX-45)
                self.sessions[s.id] = s
                if s.exit is None and s._exited()[0]:
                    s.lost()
        with self.lock:
            for s in self.sessions.values():
                self._showed(s)  # the daemon went before it had
        self._sweep({found["key"][0] for found in kept})

    def _sweep(self, kept):
        """What there is of sessions that have no record (`kept`: the ids of those that have): the daemon went as one was made, or forgotten."""
        try:
            for [sid] in self.store.ask("log.list", {"collection": "output"}):
                for collection, (shape, _) in KEEPS.items() if sid not in kept else ():
                    self.store.ask(f"{shape}.remove", {"collection": collection, "key": [sid]})
            for sid in {sid for sid, _ in self.store.ask("log.list", {"collection": "containers"})} - kept:
                self.forget_logs(sid)
        except PortError as e:
            LOG.warning(f"what sessions that are no more left could not be removed: {e}; it is tried again when the service starts")

    # --- the logs of its containers (SBX-60) -----------------------------------------------------------------

    def keep_log(self, sid, c) -> None:
        """What contained.py has of a container that goes, unless the session is deleted; PortError where it cannot be kept."""
        about = json.dumps({k: c[k] for k in ("container", "started")}).encode()
        with self.lock:
            if sid in self.sessions:
                self.store.ask("log.put", {"collection": "containers", "key": [sid, c["id"]], "data": about + b"\n" + c["log"]})

    def logs(self, sid) -> list[dict]:
        found = []
        for _, cid in self.store.ask("log.list", {"collection": "containers", "under": [sid]}):
            if kept := self.store.ask("log.read", {"collection": "containers", "key": [sid, cid]}):
                about, _, log = kept["data"].partition(b"\n")
                found.append({"id": cid, **json.loads(about), "log": log})
        return found

    def forget_logs(self, sid) -> None:
        try:
            for key in self.store.ask("log.list", {"collection": "containers", "under": [sid]}):
                self.store.ask("log.remove", {"collection": "containers", "key": key})
        except PortError as e:
            LOG.warning(f"session {sid}: the logs kept of its containers could not be removed: {e}; it is tried again when the service starts")

    # --- what a run's chats ended without, while it is in a terminal (SBX-52) --------------------------------

    def left(self, run) -> dict:
        """What is kept of the run, {chat: its prompts' events}; {} where it cannot be read, which stays as it is."""
        try:
            data = self.store.ask("blob.get", {"collection": "undelivered", "key": [run]})
            return json.loads(data) if data else {}
        except (PortError, ValueError) as e:
            LOG.warning(f"run {run}: the messages that were not delivered before it ran in a terminal cannot be read: {e}; its chat does not show them")
            return {}

    def leave(self, run, left) -> None:
        """That kept of the run from now on; PortError where it cannot be."""
        if left:
            self.store.ask("blob.put", {"collection": "undelivered", "key": [run], "data": json.dumps(left).encode()})
        else:
            self.store.ask("blob.remove", {"collection": "undelivered", "key": [run]})

    def _showed(self, s) -> None:
        """What the chat `s`, which is kept, showed is kept beside it no more. Caller holds `lock`."""
        run = run_of(s.key, s.run_id)
        if not s.showed or not (left := self.left(run)):
            return
        try:
            self.leave(run, {chat: events for chat, events in left.items() if chat not in s.showed})
        except PortError as e:
            LOG.warning(f"run {run}: the messages that its chat shows as not delivered are still kept beside it: {e}; it is tried again when the service starts")

    def awaited(self):
        """The daemon has started and can be reached by the holders now (NET-06): those that are not connected have RESTARTED s."""
        with self.lock:
            for s in self.sessions.values():
                if s.exit is None and s.holder is None and s.until == NEVER:
                    s.until = time.monotonic() + RESTARTED

    def look(self):
        """SBX-28: a session whose holder has held no connection for too long has ended; SBX-35: one whose holder never had one."""
        with self.lock:
            now = time.monotonic()
            late = [s for s in self.sessions.values() if s.exit is None and s.holder is None and now >= s.until]
            for s in late:
                if s.held:
                    s.lost()
                else:
                    s.until = NEVER
            for s in self.sessions.values():
                s.look()
        for s in late:
            if not s.held:
                self.absent(s)

    def hand_over(self, within):
        """The daemon stops: what each holder that is connected is still to be told goes first, for `within` s at most; what a
        bridge confirms is kept besides, and goes again."""
        with self.lock:
            self.handed_over = True
            told = []
            for q in self.holders:
                told.append(threading.Event())
                q.put(told[-1])  # hold_session sets it once all before it went
        until = time.monotonic() + within
        for one in told:
            one.wait(max(0.0, until - time.monotonic()))

    def save(self):
        """What the next daemon takes them back from: they run on."""
        with self.lock:
            for s in self.sessions.values():
                s.save()

    def get(self, sid):
        with self.lock:
            s = self.sessions.get(sid)
        if s is None:
            raise NotFound("no such session")
        return s

    def list(self):
        with self.lock:
            return [s.summary() for s in self.sessions.values()]

    def live(self):
        with self.lock:
            return [s for s in self.sessions.values() if s.exit is None]

    def start(self, *, argv, ui="chat", run_id="", key="", meta=None, info=None, prompt=None, title="", size=None,
              effort=None, model=None, locks=None, plan=None, hand=None):
        """A new session running `argv`, or the live one of the same `key` it would double: two
        containers of one run would push over each other. Returns it, and whether it is new. An
        ended one of that key goes: a run is one session however often it is resumed, and the new
        one takes over from it (carry()). `prompt` ({text, images}) is a new one's first message,
        there before anything it prints: checked first, so no session is started for one refused.
        A terminal's has a `title` instead, what a list names it by, and its terminal's `size`
        (rows, columns) to start with. `effort` and `model` are a chat's reasoning effort and model,
        named before its agent is ready (an orchestrator's start_session, what a resumed run last ran
        with): they reach its agent ahead of the first message, the model first.

        `plan` is what is kept of a run's plan with the session (planned.py); `hand(id)` puts what its containers are handed, once it is kept.

        `locks` ({name: what it is, or "" where the starter cannot say}, a branch's demo) are what the session holds for as long
        as it runs: a start that would hold one a running session of another key holds is refused
        (Conflict, naming that session), before anything of it starts. Checked and taken under
        `lock`, so of two starts at once one wins; one that ended holds nothing."""
        if ui not in UIS:
            raise ValueError(f"a session is one of: {', '.join(UIS)}")
        if not isinstance(argv, list) or not argv or not all(isinstance(a, str) for a in argv):
            raise ValueError("a session runs a command: its argv")
        if run_id and not RUN_ID.fullmatch(run_id):
            raise ValueError("a run id is 6 hex chars")
        if not isinstance(key, str) or not all(given is None or isinstance(given, dict) for given in (meta, info)):
            raise ValueError("a session's key is text, its meta and info objects")
        if not isinstance(title, str) or (ui == "terminal" and prompt is not None):
            raise ValueError("a terminal session has a title, a chat a first message")
        if size is not None and not (isinstance(size, (list, tuple)) and len(size) == 2
                                     and all(isinstance(n, int) and 0 < n < 10000 for n in size)):
            raise ValueError("a terminal's size is its rows and columns")
        if effort is not None and (ui != "chat" or not isinstance(effort, str) or not EFFORT.fullmatch(effort)):
            raise ValueError("an effort is a chat's, a level's name")
        if model is not None and (ui != "chat" or not isinstance(model, str) or not MODEL.fullmatch(model)):
            raise ValueError("a model is a chat's, a model's id")
        if locks is not None and not (isinstance(locks, dict) and all(isinstance(v, str) for v in locks.values())):
            raise ValueError("a session's locks are names and what each is")
        if prompt is not None:
            if not isinstance(prompt, dict) or not isinstance(prompt.get("text", ""), str):
                raise ValueError("a prompt is text")
            first = (prompt.get("text", ""), pictures(prompt.get("images")))
            if not (first[0].strip() or first[1]):
                raise ValueError("a prompt is text")
        with self.lock:
            same = [s for s in self.sessions.values() if key and s.key == key]
            for s in same:
                if s.exit is None:
                    return s, False
            self.refuse_held(locks or {})

            run = run_of(key, run_id)
            # Of the chats that are there still, what they ended without is theirs to hand on (carry), or was shown by one of them already.
            theirs = {s.id for s in same} | {chat for s in same for chat in s.showed}
            kept = self.left(run) if key else {}
            left = {chat: events for chat, events in kept.items() if chat not in theirs}

            def begins(s):
                if ui == "chat":
                    s.show(left)
                    s.showed = [*kept]
                elif key and (now := {**left, **{o.id: [event_of(command) for _, command in o.waiting] for o in same if o.waiting}}) != kept:
                    self.leave(run, now)  # before the terminal's session is kept, and its chat's goes
                for ended in same:
                    s.carry(ended)
                if model is not None:  # over one carried from the ended session: the last pick wins
                    s.pending["model"] = {"type": "model", "id": model}
                    s.info["model"] = model
                if effort is not None:
                    s.pending["effort"] = {"type": "effort", "level": effort}
                    s.info["effort"] = effort
                if prompt is not None:
                    s._accept(*first, [])
            s = Session(self, ui=ui, run_id=run_id, key=key, meta=meta, info=info, title=" ".join(title.split()), locks=locks, plan=plan, begins=begins)
            if hand is not None:
                try:
                    hand(s.id)
                except Exception:
                    s.forget()
                    raise
            self._showed(s)
            for ended in same:  # once the new one is kept with all it took over: a daemon killed in between loses no prompt (restore)
                self.drop(ended)
            self.sessions[s.id] = s
            self.changed(s)
            self.starts(s, argv, (tuple(size) if size else SIZE) if ui == "terminal" else None)
            return s, True

    def refuse_held(self, locks):
        """Conflict if a running session holds one of `locks` ({name: what it is}), naming the
        first that does: what is held, as whichever of the two can say it does ("": cannot), and
        the holder's run, role and title. Caller holds `lock`."""
        for name, what in locks.items():
            for s in self.sessions.values():
                if s.exit is None and name in s.locks:
                    role = (s.meta or {}).get("role") or "none"
                    what = what or s.locks[name] or f"The lock {name!r}"
                    raise Conflict(f"{what} is held by another session: run {s.run_id or s.id}, role {role},"
                                   f" “{s.title[:140] or 'untitled'}”. Stop that session first, or start this one on another branch.")

    def drop(self, s):
        """Forget a session. Caller holds `lock`. A live one is stopped first, and what is kept of it goes once its
        holder has said how it ended, or is gone (one that comes back is refused, and ends it: SBX-29)."""
        if self.sessions.pop(s.id, None) and (s.exit is not None or s.holder is None):
            s.forget()
        self.changed(s)

    def remove(self, s):
        """Stops a session, unless it is being stopped already, and forgets it."""
        if s.stopped_in is None:
            s.stop()
        with self.lock:
            self.drop(s)

    # --- for a client that draws one, or lists them all ------------------------------------------------

    def listen(self, s, most=TAIL, since=None):
        """A session's conversation so far and a queue of what comes after it, in one step, so no
        event is lost or doubled; `None` on the queue ends it (so does an ended session, at once).
        A terminal's: the last of what it printed, then bytes as they come, and how it ended."""
        q = queue.Queue()
        with self.lock:
            first = s.snapshot(most, since) if s.ui == "terminal" else s.snapshot()
            if s.exit is None:
                s.listeners.append(q)
            else:
                q.put(None)
        return first, q

    def listen_once(self, s):
        """A session's conversation so far, and nothing after."""
        with self.lock:
            return s.snapshot()

    def unlisten(self, s, q):
        with self.lock:
            if q in s.listeners:
                s.listeners.remove(q)

    def watch(self):
        """What a list says of every session now, and a queue of the ids of those it changes for."""
        q = queue.Queue()
        with self.lock:
            self.watchers.append(q)
            return [s.summary() for s in self.sessions.values()], q

    def unwatch(self, q):
        with self.lock:
            if q in self.watchers:
                self.watchers.remove(q)

    def changed(self, s):
        """What a list says of `s` may have changed (or it is gone). Caller holds `lock`."""
        for q in self.watchers:
            q.put(s.id)

    def summary(self, sid):
        """What a list says of a session now, None for one that is gone."""
        with self.lock:
            s = self.sessions.get(sid)
            return s.summary() if s else None
