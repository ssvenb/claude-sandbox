"""The sessions: each an agent behind its chat bridge, `run.sh --chat` held by infra/holder.py so it
outlives the server; how they start, stop, are taken back after a restart and resumed.
"""
import base64
import json
import os
import re
import secrets
import shutil
import signal
import socket
import sys
import threading
import time
from pathlib import Path

from domain import errors, messages, plugins, state
from infra import paths, processes

sys.path.insert(0, str(paths.ROOT / "src/contract/host"))
import sandbox_docker  # noqa: E402  the host's Docker: through the broker where there is one

META = ("id", "project", "kind", "run_id", "started")


SAVED = ("exit", "events", "info", "todos", "tasks", "ready", "state", "waiting", "pending", "title", "activity",
         "said", "cost", "context", "sent", "offset", "sides", "sided", "stopped_in", "killed", "resuming")  # of a chat


RUN_ID = re.compile(r"[0-9a-f]{6}")
STATES = {"working", "idle", "question"}  # what a chat's agent says it is doing
RS = b"\x1e"  # leads each chat event on a chat session's stdout; any other line is boot output
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|[\x00-\x08\x0b-\x1f]")
BOOT_LINES = 400  # of boot output kept for the page
EVENTS = 20000  # chat events kept per session, the oldest dropped first


class Session:
    """An agent behind its chat bridge: `run.sh --chat` on pipes, held by src/server/infra/holder.py so it
    outlives this server. Its stdout is boot output until the bridge speaks, then chat events
    (src/services/chat/chat-bridge.mjs), each line led by RS. Every event is kept in `events` so a
    page opened later (or again) starts from the whole conversation; streamed text is folded into
    the block it belongs to on the way in."""

    def __init__(self, project, kind, run_id, task=None, images=None, sets=None, once=False):
        self.id = secrets.token_hex(4)
        self.project, self.kind, self.run_id = project, kind, run_id
        # What a plugin started it with (web_start): settings of this run alone, and whether it
        # goes by itself once its agent has finished.
        self.sets, self.once = sets or {}, once
        self.started, self.exit = time.time(), None
        self._fresh()
        self.dir = paths.STATE / self.id
        self.dir.mkdir(parents=True)
        (self.dir / "meta.json").write_text(json.dumps({k: getattr(self, k) for k in (*META, "once")}))
        try:
            processes.hold(self.dir, processes.command(self.project, self.kind, self.run_id, self.sets), Path.home())
            self._attach(0)
        except OSError:
            shutil.rmtree(self.dir, ignore_errors=True)
            raise
        if task or images:
            self.prompt(task or "", images)

    def _attach(self, start, tries=100):
        """Talks to its holder from here on: output from byte `start` on (negative: the last bytes)."""
        sock = socket.socket(socket.AF_UNIX)
        # A socket's path is at most 108 bytes: a longer one is reached through its folder's descriptor.
        folder = os.open(self.dir, os.O_PATH)
        try:
            for i in range(tries):
                try:
                    sock.connect(f"/proc/self/fd/{folder}/sock")
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    if i == tries - 1:
                        sock.close()
                        raise
                    time.sleep(0.05)
        finally:
            os.close(folder)
        self.sock, self.sending = sock, threading.Lock()
        self.pid = int((self.dir / "pid").read_text())
        self._ctl({"from": start})
        threading.Thread(target=self._pump, daemon=True).start()

    def _ctl(self, message):
        try:
            with self.sending:
                self.sock.sendall(json.dumps(message).encode() + b"\n")
        except OSError:  # its holder is gone: the pump says how it ended
            pass

    def _pump(self):
        code = -1  # its holder went without saying (killed, a reboot)
        try:
            for line in self.sock.makefile("rb"):
                message = json.loads(line)
                if "o" in message:
                    self._data(base64.b64decode(message["o"]))
                elif "from" in message:
                    with state.lock:
                        self._from(message["from"])
                elif "exit" in message:
                    code = message["exit"]
                    break
        except (OSError, ValueError):
            pass
        with state.lock:
            self._end(code)
            if self.id not in state.sessions:  # deleted while it ran: drop() left the rest to us
                self.close()
            else:
                self.save()

    def save(self):
        """What a server started later takes it back from. Caller holds `lock`."""
        try:
            (self.dir / "state.json").write_text(json.dumps(self.saved()))
        except OSError:  # deleted
            pass

    @classmethod
    def restore(cls, folder, meta, saved):
        """A session the server before this one left: back to its holder, or ended."""
        s = cls.__new__(cls)
        for k in META:
            setattr(s, k, meta[k])
        s.sets, s.once = {}, bool(meta.get("once"))
        s.dir = folder
        s._fresh()
        s._load(saved)
        s.exit = saved.get("exit")
        if s.exit is None:
            try:
                s._attach(s._resume_from(), tries=1)
            except OSError:  # its holder is gone too: ended, maybe while no server listened
                # Gone without a word, killed with the machine (a reboot): resumed (revive()).
                # One that ended by itself, saying how, stays ended, as it would have under a server.
                s.revive = not (folder / "exit").exists()
                out = folder / "out"
                if out.exists():
                    s._data(out.read_bytes()[max(0, s._resume_from()):])
                code = (folder / "exit").read_text() if (folder / "exit").exists() else "-1"
                with state.lock:
                    s._end(int(code))
                    s.save()
        return s

    def close(self):
        """Lets go of what an ended session still holds, its saved state too. Caller holds `lock`."""
        if hasattr(self, "sock"):
            self.sock.close()
        shutil.rmtree(self.dir, ignore_errors=True)


    def _fresh(self):
        self.listeners, self.events = [], []
        self.tasks = []  # what its agent runs in the background right now
        self.ready, self.state, self.waiting = False, "idle", []  # (event, command) of prompts typed before `ready`
        self.info, self.todos = plugins.agent_offers().get(self.project, {}), []
        self.pending = {}  # model and effort picked before `ready`, sent ahead of the waiting prompts
        self.title = self.activity = self.said = ""
        self.cost, self.context, self.sent = None, None, 0
        self.blocks, self.tools, self.boot = {}, {}, None  # where streamed text, results and boot lines go
        self.offset, self.partial = 0, b""  # how much of its output `events` has taken in, and the line it is in
        self.finished = False  # its last turn ended, and well: when a session started `once` goes
        # Its side chats, where the run's conversation is asked about beside it: id → {id, title,
        # state, events}, the ids counted up (`sided`), and where each one's streamed text and results go.
        self.sides, self.sided, self.side_maps = {}, 0, {}
        # What it was doing when it stopped (stopped_in: its status as shown, killed: what ran in
        # the background), and what a resumed run carries on from that, once its agent is ready.
        self.stopped_in, self.killed, self.resuming = None, [], None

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
        users = {e.get("id"): e for e in self.events if e["type"] == "user"}
        self.waiting = [(users.get(e.get("id"), e), command) for e, command in self.waiting]
        self.side_maps = {sid: ({e.get("id"): e for e in side["events"] if e["type"] == "text"},
                                {e.get("id"): e for e in side["events"] if e["type"] == "tool"})
                          for sid, side in self.sides.items()}

    def _resume_from(self):
        return self.offset

    def _from(self, start):
        self.offset, self.partial = start, b""

    def _data(self, data):
        *lines, self.partial = (self.partial + data).split(b"\n")
        for raw in lines:
            self._line(raw)

    def _line(self, raw):
        with state.lock:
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
        self.exit, self.tasks = code, []
        for side in self.sides.values():
            side["state"] = "idle"
        self._tell({"type": "exit", "code": code}, keep=True)
        for q in self.listeners:
            q.put(None)

    def _tell(self, event, keep=False):
        """To every open page, and into the log when a page opened later needs it too."""
        if keep:
            self.events.append(event)
            del self.events[:-EVENTS]
        for q in self.listeners:
            q.put(event)

    def _take(self, e):
        """One event from the bridge (or a line of boot output). Caller holds `lock`."""
        kind = e["type"]
        if e.get("side") is not None:
            return self._side(e)
        if kind == "boot":  # one growing entry, so the log is not a line per build step
            if self.boot is None or self.events[-1:] != [self.boot]:
                self.boot = {"type": "boot", "text": ""}
                self.events.append(self.boot)
            self.boot["text"] = "\n".join((self.boot["text"] + "\n" + e["text"]).lstrip("\n").splitlines()[-BOOT_LINES:])
            return self._tell(e)
        if kind in ("delta", "text", "tool", "result"):
            into = messages.fold(e, self.events, self.blocks, self.tools)
            if kind == "tool" and not e.get("parent"):
                self.activity = messages.tool_label(str(e.get("name")), e.get("input"))
            elif kind in ("delta", "text") and into.get("kind") != "thinking" and not into.get("parent"):
                self.said = into["text"].strip()[-400:]
            return self._tell(e)
        if kind == "status":
            if e.get("state") in STATES:
                self.state = e["state"]
                if self.state != "working":
                    self.activity = ""
            self._tell({"type": "status", "state": self.status()})
            return self._leave()
        if kind == "ready":
            self.info = {**self.info, **{k: v for k, v in e.items() if k != "type" and v is not None}}
            plugins.agent_offers({k: self.info[k] for k in plugins.OFFERS if k in self.info}, self.project)
            for command in self.pending.values():  # the pick shows until the agent says it took it
                self.info[command["type"]] = command.get("id", command.get("level"))
            first, self.ready = not self.ready, True
            self._tell({"type": "ready", **self.info})
            if first:  # what was picked and typed while the sandbox started, in that order
                pending, self.pending = self.pending, {}
                for command in pending.values():
                    self._send(command)
                if self.resuming:  # stopped mid-turn or mid-question: it goes on from there
                    self._send({"type": "prompt", "text": carry_on(self.resuming)})
                    self._tell({"type": "notice", "level": "info", "text": "This session was stopped while "
                                + ("it worked" if self.resuming["state"] == "working" else "it asked you something")
                                + ": it carries on where it left off."}, keep=True)
                    self.resuming, self.state, self.finished = None, "working", False
                waiting, self.waiting = self.waiting, []
                for event, command in waiting:
                    event.pop("queued", None)
                    # After what a resumed run's bridge replayed meanwhile, and the page moves it there too.
                    if any(e is event for e in self.events):
                        self.events.remove(event)
                        self.events.append(event)
                    self._send(command)
                    self._tell({"type": "sent", "id": event["id"]})
                if waiting:
                    self.state = "working"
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
            self._tell(e)
            return self._leave()
        if kind == "asked":
            for ask in self.events:
                if ask.get("type") == "ask" and ask.get("id") == e.get("id"):
                    ask["done"] = True
            return self._tell(e)
        if kind == "turn":
            if isinstance(e.get("cost"), (int, float)):
                self.cost = e["cost"]
            if isinstance(e.get("context"), dict):
                self.context = e["context"]
            self.finished = not e.get("error")  # one that failed stays, to be read
        if kind in ("hello", "progress"):
            return self._tell(e)
        self._tell(e, keep=True)  # user, ask, turn, notice, and whatever a bridge adds
        self._leave()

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
            messages.fold(e, side["events"], *self.side_maps.setdefault(sid, ({}, {})))
        elif kind == "status":
            side["state"] = e["state"] if e.get("state") in STATES else "idle"
        elif kind != "progress":
            if kind == "user":
                side["title"] = side["title"] or " ".join(str(e.get("text")).split())[:80]
            side["events"].append(e)
            del side["events"][:-EVENTS]
        self._tell(e)

    def side(self, sid, text, close=False):
        """A question for a side chat (a new one without `sid`), or the end of one. Says which."""
        with state.lock:
            if close:
                if self.sides.pop(str(sid), None) is None:
                    raise errors.NotFound("no such side chat")
                self.side_maps.pop(str(sid), None)
                if self.ready and self.exit is None:
                    self._send({"type": "side", "id": str(sid), "close": True})
                self._tell({"type": "side-closed", "side": str(sid)})
                return str(sid)
            if self.exit is not None:
                raise errors.Conflict("this session has ended: resume it to go on")
            if not (self.ready and self.info.get("sides")):
                raise errors.Conflict("this agent takes no side chats" if self.ready else "the agent is not ready yet")
            if not isinstance(text, str) or not text.strip():
                raise ValueError("a question is text")
            if sid is None:
                self.sided += 1
                sid = self.sided
            elif str(sid) not in self.sides:
                raise errors.NotFound("no such side chat")
            sid = str(sid)
            self._side({"type": "user", "side": sid, "text": text})
            self._side({"type": "status", "side": sid, "state": "working"})
            self._send({"type": "side", "id": sid, "text": text})
            return sid

    def _leave(self):
        """A session a plugin started (`once`) goes when its agent has finished: its turn over,
        nothing of it running in the background, nothing asked. Caller holds `lock`."""
        if self.once and self.finished and self.state == "idle" and not self.tasks and self.id in state.sessions:
            self.once = False
            threading.Thread(target=remove, args=(self,), daemon=True).start()  # never under its own pump

    def _send(self, command):
        self._ctl({"in": base64.b64encode(json.dumps(command).encode() + b"\n").decode()})

    def prompt(self, text, images=None, files=None, nonce=None):
        """A message of the user's, with the pictures pasted into it and the files attached: to the
        agent at once, or kept until it is ready. Of a file, the page's events keep only its name.
        `nonce`, the page's own name for the message, goes on its event: the page knows it as the
        one it already shows, and a message sent again under it (the page could not tell it
        arrived) is taken once."""
        images, files = messages.pictures(images), messages.uploads(files)
        if not isinstance(text, str) or not (text.strip() or images or files):
            raise ValueError("a prompt is text")
        if nonce is not None and not (isinstance(nonce, str) and 0 < len(nonce) <= 64):
            raise ValueError("a nonce is a short string")
        with state.lock:
            if self.exit is not None:
                raise errors.Conflict("this session has ended: resume it to go on")
            if nonce and any(e.get("nonce") == nonce for e in self.events if e["type"] == "user"):
                return
            self.sent += 1
            event = {"type": "user", "id": f"u{self.sent}", "text": text, **({"images": images} if images else {}),
                     **({"files": [f["name"] for f in files]} if files else {}), **({"nonce": nonce} if nonce else {})}
            self.title = self.title or " ".join(text.split())[:140] or ("File" if files and not images else "Image")
            command = {"type": "prompt", "text": text, **({"images": images} if images else {}), **({"files": files} if files else {})}
            self.finished = False
            if self.ready:
                self._send(command)
                self.state = "working"
            else:
                event["queued"] = True
                self.waiting.append((event, command))
            self._tell(event, keep=True)
            self._tell({"type": "status", "state": self.status()})

    def tell(self, command):
        """interrupt, answer, model, effort, task, background: straight to the bridge, which knows what they mean."""
        with state.lock:
            if command.get("type") == "answer":
                for ask in self.events:
                    if ask.get("type") == "ask" and ask.get("id") == command.get("id"):
                        ask["answers"] = None if command.get("cancel") else command.get("answers")
            if self.ready and self.exit is None:
                self._send(command)
            elif self.exit is None and command.get("type") in ("model", "effort"):  # the last pick wins
                self.pending[command["type"]] = command
                self.info[command["type"]] = command.get("id", command.get("level"))

    def snapshot(self):
        """Everything a page needs to draw the session from nothing. Caller holds `lock`."""
        return {"type": "snapshot", "events": self.events, "info": self.info, "todos": self.todos, "tasks": self.tasks,
                "sides": list(self.sides.values()), "ready": self.ready, "status": self.status(), "session": self.json()}

    def stop(self):
        if self.exit is not None:
            return
        self._stopping()
        self._ctl({"eof": True})
        try:
            os.killpg(self.pid, signal.SIGHUP)  # the holder started it in a session of its own
        except ProcessLookupError:
            pass
        # The docker client forwards SIGHUP rather than dying of it, and what the container does
        # with it is the agent's business — so remove the container by the name run.sh gave it.
        # Before `docker run` there is none yet, and this is a no-op.
        threading.Thread(target=remove_container, args=(f"sandbox-{self.run_id}",), daemon=True).start()

    def _stopping(self):
        """Notes what it is doing as it stops, before its bridge's last words (idle, on its way out)
        or its end clear that: what a resumed run carries on from (carry())."""
        with state.lock:
            if self.stopped_in is None and self.exit is None:
                self.stopped_in = self.shown()
                self.killed = [str(t.get("text") or t.get("id")) for t in self.tasks]

    def carry(self, old):
        """Takes over from the ended session of its run: its name, the prompts and picks that never
        reached its agent, and the turn or question it was stopped in. Caller holds `lock`."""
        self.title = self.title or old.title
        if old.resuming:  # stopped again before it could carry on
            self.resuming = old.resuming
        elif old.stopped_in in ("working", "question"):
            self.resuming = {"state": old.stopped_in, "tasks": old.killed}
        for command in old.pending.values():
            self.tell(command)
        for _, command in old.waiting:
            self.prompt(command.get("text", ""), command.get("images"), command.get("files"))

    def status(self):
        """starting until the agent is ready, then what its bridge says: working, idle, question."""
        if self.exit is not None:
            return None
        return self.state if self.ready else "starting"

    def shown(self):
        """Its status as the page shows it, and web_on_status is told it (on_status)."""
        status = self.status()
        return "working" if status == "idle" and self.tasks else status  # what it started in the background runs on

    def json(self):
        return {**{k: getattr(self, k) for k in ("id", "project", "kind", "run_id", "started", "exit")},
                "status": self.shown(), "workspace": plugins.checkout(self.project, self.run_id),
                "plugins": state.described.get(self.project, {}).get("plugins", []),
                "items": [plugins.answering(i) for i in plugins.live_items(self.project, self.run_id) if plugins.fits(i)] if self.exit is None else [],
                "title": self.title, "activity": self.activity, "said": self.said,
                "agent": self.info.get("agent"), "model": self.info.get("model"), "cost": self.cost,
                "context": self.context, "waiting": len(self.waiting), "todos": self.todos}


def carry_on(resuming):
    """What a resumed agent is told of the turn it was stopped in. In a tag, so a replay of the
    conversation does not show it as the user's."""
    where = ("working on your turn" if resuming["state"] == "working"
             else "waiting for the user's answer to your question (ask it again)")
    tasks = resuming.get("tasks") or []
    killed = f" What ran in the background was stopped with it: {'; '.join(tasks)}. Start again what you still need." if tasks else ""
    return (f"<session-resumed>This session was stopped while you were {where}, and has been resumed.{killed}"
            " Carry on where you left off.</session-resumed>")


def restore():
    """Takes back the sessions the server before this one left, running or ended; those that went
    while none listened are resumed (revive())."""
    revived = []
    for meta in sorted(paths.STATE.glob("*/meta.json"), key=lambda m: m.stat().st_mtime):
        last = meta.parent / "state.json"  # what the last server knew of it
        try:
            m = json.loads(meta.read_text())
            saved = json.loads(last.read_text()) if last.exists() else {}
            s = Session.restore(meta.parent, m, saved)
        except (OSError, ValueError, KeyError) as e:
            print(f"  could not take back the session in {meta.parent}: {e}", file=sys.stderr, flush=True)
            continue
        with state.lock:
            state.sessions[s.id] = s
        # A shell on this machine, from before there were none, or an agent's TUI in a terminal,
        # from before every session was a chat: ended, not taken back.
        if s.kind == "shell" or m.get("ui", "chat") != "chat":
            remove(s)
        elif getattr(s, "revive", False):
            revived.append(s)
    if revived:
        threading.Thread(target=revive, args=(revived,), daemon=True).start()


def remove_container(name):
    try:
        sandbox_docker.connect().remove(name, force=True)
    except (sandbox_docker.Refused, sandbox_docker.DockerFailed, OSError) as e:
        print(f"  could not remove {name}: {e}", file=sys.stderr, flush=True)


DOCKER_WAIT = 300  # seconds revive() waits for Docker after a reboot


def revive(ended):
    """Resumes the sessions that went while no server listened (a reboot, a crash): each in the
    state it was in (carry()). Once Docker answers, which after a boot may take a while."""
    for _ in range(DOCKER_WAIT):
        try:
            sandbox_docker.connect().info()
            break
        except (sandbox_docker.Refused, sandbox_docker.DockerFailed, OSError):
            pass
        time.sleep(1)
    for s in ended:
        with state.lock:
            if state.sessions.get(s.id) is not s:  # resumed or deleted meanwhile
                continue
        try:
            start(s.project, "resume", s.run_id, once=s.once)
        except (OSError, ValueError) as e:
            print(f"  could not resume session {s.id} ({s.project} {s.run_id}): {e}", file=sys.stderr, flush=True)


def drop(s):
    """Forget a session. Caller holds `lock`. A live one is stopped first, and what it holds let
    go of by its pump once it has ended, never under it."""
    if state.sessions.pop(s.id, None) and s.exit is not None:
        s.close()


def remove(s):
    """Stops a session and forgets it: a deleted one, with nothing of its run tidied up."""
    s.stop()
    with state.lock:
        drop(s)


def start(project, kind, run_id, task=None, images=None, sets=None, once=False):
    """A new session, or the live one it would double."""
    images = messages.pictures(images)
    if (task is not None or images) and (kind != "run" or not isinstance(task or "", str) or not ((task or "").strip() or images)):
        raise ValueError("a task starts a new run, and is text")
    if kind == "run":
        run_id = secrets.token_hex(3)
    elif kind != "resume" or not RUN_ID.fullmatch(run_id or ""):
        raise ValueError("kind must be run, or resume with a 6-hex-char run_id")
    with state.lock:
        ended = None
        for s in list(state.sessions.values()):
            if (s.project, s.run_id) != (project, run_id):
                continue
            # Two containers on one branch would push over each other: hand back the live one.
            # An ended one stays (its tab shows how it ended) until the next one of its run replaces it:
            # a run is one session however often it is resumed, and a resumed chat replays it.
            if s.exit is None:
                return s
            ended = ended or s
            drop(s)
        s = Session(project, kind, run_id, task, images, sets=sets, once=once)
        if ended:
            s.carry(ended)
        state.sessions[s.id] = s
        return s
