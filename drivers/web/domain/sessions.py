"""The sessions as this server knows them. They are not its own: each runs under the sandbox's
session daemon (the driver interface's `sessions`), which keeps its conversation and outlives this
server, so a session another driver started is listed here too. What is here is a mirror of what
the daemon lists (state.sessions, kept current by follow()), what the dashboard adds to it (a
tool call in a few words, the run's checkout and items, the role a new run takes), and the calls
the pages make, passed on.
"""
import os
import secrets
import threading
import time

from domain import demos, errors, messages, plugins, projects, recorded, state

from interfaces.driver.host import BRANCH, Die, Repeated, config, get_logger, records, runs
from interfaces.driver.host import sessions as held

RUN_ID = held.RUN_ID


class daemon:
    """The session daemon, asked once it is needed; what it refuses, as this server's own errors
    (404, 409)."""
    client = None

    @classmethod
    def ask(cls, op, *args, **kw):
        if cls.client is None:
            cls.client = held.connect()
        try:
            return getattr(cls.client, op)(*args, **kw)
        except held.NotFound as e:
            raise errors.NotFound(str(e)) from None
        except held.Conflict as e:
            raise errors.Conflict(str(e)) from None


class Session:
    """One of the daemon's sessions, as it last said it is (apply()), and what the pages ask of it."""

    def __init__(self, summary):
        self.info, self.picked = {}, set()  # picked: "model", "effort" once picked in its composer
        self.run_plugins = None  # the plugins its run started with, once read (WEB-305): they stay its run's
        self.apply(summary)

    def apply(self, summary):
        """What the daemon says of it now. Caller holds `lock`."""
        meta = summary.get("meta") or {}
        if summary["started"] != getattr(self, "started", None):
            self.run_plugins = None  # another start of it (a resume) may start with others
        self.id, self.run_id, self.started, self.exit = summary["id"], summary["run_id"], summary["started"], summary["exit"]
        self.ui = summary.get("ui", "chat")  # "terminal": a run someone started in a terminal (run.sh), listed here too
        self.project, self.kind = meta.get("project", ""), meta.get("kind", "run")
        self.role, self.branch = meta.get("role", ""), meta.get("branch", "")
        self.base = meta.get("base", "")  # the branch its own was cut from, where it was given one
        # A project group's run (an orchestrator) has a group instead of a project; a run another
        # run's agent started names that run (its parent).
        self.group, self.parent = meta.get("group", ""), meta.get("parent", "")
        self.shows, self.ready = summary["status"], summary["ready"]
        self.title, self.said = summary["title"], summary["said"]
        tool = summary.get("tool")
        self.activity = messages.tool_label(tool["name"], tool.get("input")) if tool else ""
        self.cost, self.context, self.waiting, self.todos = summary["cost"], summary["context"], summary["waiting"], summary["todos"]
        self.lost = bool(summary.get("lost"))
        self.mirror = summary.get("mirror")  # its run's, by the volume's name, while it runs
        # What its agent offers (its model, its commands; its models and efforts, for the composer to
        # pick from), its model and its effort kept for the project's next session: those its run
        # picked aside, which are its alone (WEB-217), the project's kept ones staying.
        offered, self.info = self.info, summary.get("info") or {}
        if self.ready and self.project and self.info != offered:
            try:
                picked = self.picked | set(config.read_picked(dict(os.environ), self.run_id) if self.run_id else ())
            except Die as e:  # which of it is its run's alone is not known: none of it is the project's
                log.warning(f"session {self.id}: what its agent offers is not kept for the project's next chat: {e}")
                return self
            kept = plugins.agent_offers().get(self.project, {})
            of = lambda k: kept if k in picked else self.info  # noqa: E731
            plugins.agent_offers({k: of(k)[k] for k in plugins.OFFERS if k in of(k)}, self.project)
        return self

    def taken(self, summary):
        with state.lock:
            self.apply(summary)

    def shown(self):
        """Its status as the page shows it, and the plugins' status commands are told it (on_status)."""
        return self.shows

    def enabled(self):
        """The plugins whose web parts get it on its chat and panels (WEB-305, WEB-306): those its run
        started with, its role's included, as the sandbox service keeps its open run; its project's
        view (no role) where its run's were never read (it ended before, or is not open there yet)."""
        if self.run_plugins is None and self.exit is None and (self.project or self.group):
            try:
                self.run_plugins = daemon.ask("plugins_of", self.project, self.run_id, self.group)
            except held.Failed:
                pass
        if self.run_plugins is not None:
            return self.run_plugins
        return state.described.get(self.project, {}).get("plugins", []) if self.project else []

    def worked_on(self, rec):
        """The branch it works on: the one its run's record (`rec`) keeps (SET-82) where this machine keeps
        it, of the session's project; else the one it was started on; else, for a project group's run
        started on a project, the run's own as the sandbox kept it (SET-78), for the
        orchestrators band to show (WEB-308); "" while none is known. A project group's run on no
        project works on no project's branch."""
        if not self.project:
            return self.branch
        return recorded.works_on(rec, self.project) or self.branch or (recorded.own_branch(rec) if self.group else "")

    def records(self):
        """What json() takes of the records, asked before `lock` is held: a service that is down answers late."""
        return {self.run_id: recorded.record(self.run_id)}

    def json(self, recs):
        """As the page shows it, its run's record that of `recs` (recorded.every(), or records()). A project
        group's has no project: no checkout, no plugins, no items."""
        rec = recs.get(self.run_id)
        project, live = self.project, self.project and self.exit is None
        return {**{k: getattr(self, k) for k in ("id", "project", "group", "parent", "kind", "run_id", "role", "started", "exit")},
                "branch": self.worked_on(rec), "resumable": bool(recorded.own_branch(rec)),
                "status": self.shown(), "workspace": self.mirror if project else None,
                "plugins": state.described.get(project, {}).get("plugins", []) if project else [],
                "run_plugins": self.enabled(),
                "items": [plugins.answering(i, demos.where(i)) for i in map(demos.linked, plugins.live_items(project, self.run_id)) if plugins.fits(i)] if live else [],
                "title": self.title, "activity": self.activity, "said": self.said,
                "agent": self.info.get("agent"), "model": self.info.get("model"), "cost": self.cost,
                "context": self.context, "waiting": self.waiting, "todos": self.todos}

    def prompt(self, text, images=None, files=None, nonce=None):
        """A message of the user's, with the pictures pasted into it and the files attached."""
        self.taken(daemon.ask("prompt", self.id, text, images, files, nonce))

    def tell(self, command):
        """interrupt, answer, task, background: straight to the bridge, which knows what they mean."""
        self.taken(daemon.ask("tell", self.id, command))

    def pick(self, kind, value):
        """A model or an effort picked in the composer (WEB-216): its agent runs on it from its next
        turn, and a resumed run again (SET-75), kept with the run alone, never in roles.json, nor
        any other session's (WEB-217). One its agent does not list, as the daemon has the session now and not only
        as this server last heard of it, is refused, a ValueError (WEB-218); any on an ended session, a Conflict."""
        self.taken(daemon.ask("get", self.id))
        with state.lock:
            ended, offered = self.exit is not None, offers(self.info, kind)
        if ended:  # its agent would never run on it, nor would a resumed run have run on it (SET-75)
            raise errors.Conflict("this session has ended: resume it to pick its model or effort")
        if value not in offered:
            what = "model" if kind == "model" else "reasoning effort"
            raise ValueError(f"the agent offers no {what} {value!r}" + (f" (it offers: {', '.join(offered)})" if offered else ""))
        config.check_pick(kind, value)  # one the agent lists, but no name a resumed run could take
        with state.lock:
            self.picked.add(kind)  # before its agent says it runs on it: never the project's (WEB-217)
        self.tell({"type": "model", "id": value} if kind == "model" else {"type": "effort", "level": value})
        with state.lock:
            ended = self.exit is not None
        if ended:  # it ended meanwhile: the daemon told its agent nothing
            raise errors.Conflict("this session has ended: resume it to pick its model or effort")
        config.pick(dict(os.environ), self.run_id, kind, value)

    def side(self, sid, text, close=False):
        """A question for a side chat (a new one without `sid`), or the end of one. Says which."""
        return daemon.ask("side", self.id, sid, text, close)

    def stop(self):
        try:
            self.taken(daemon.ask("stop", self.id))
        except errors.NotFound:  # forgotten by another driver meanwhile
            pass

    def events(self):
        """Its conversation, for a page: everything it needs to draw the session from nothing (a
        snapshot, `session` as this server shows it), then what to read each event after it from:
        a stream of {"event": …}, ended by {"end": true}; close() it when the page goes."""
        stream = daemon.ask("attach", self.id, **({"most": 0} if self.ui == "terminal" else {}))
        messages_ = iter(stream)
        first = next(messages_)["ok"]
        if first.get("type") == "terminal":
            # Nothing of a terminal is a conversation to draw: the page says where it runs, and
            # hears of its end (what it prints meanwhile is for the terminal attached to it).
            first = {"type": "snapshot", "events": [{"type": "notice", "level": "info", "text": TERMINAL.format(self.id)}],
                     "info": {}, "todos": [], "tasks": [], "sides": [], "ready": False, "status": self.shown()}
            messages_ = (message for message in messages_ if "o" not in message)
        recs = self.records()
        with state.lock:
            first["session"] = self.json(recs)
        return first, messages_, stream


def offers(info, kind):
    """What a session's agent lists to pick (its `ready`): its models' ids, or the efforts of the
    model it runs on (where its models carry their own, Copilot's), else its efforts."""
    models = [m for m in info.get("models") or [] if isinstance(m, dict) and isinstance(m.get("id"), str)]
    if kind == "model":
        return [m["id"] for m in models]
    on = next((m for m in models if m["id"] == info.get("model")), None)
    efforts = on["efforts"] if on and isinstance(on.get("efforts"), list) else info.get("efforts")
    return [e for e in efforts or [] if isinstance(e, str)]


TERMINAL = ("This session runs in a terminal, started there with run.sh: attach a terminal to it with "
            "`run.sh --attach {0}`, or stop it here.")


dropped = set()  # the ids of the sessions this server deleted (drop()), until the daemon says they are gone


def ours(summary):
    """Whether it is one of this server's: a run of a project or of a project group (else another kind of driver's), and none
    that this server deleted, which the daemon may still speak of on its way out."""
    meta = summary.get("meta") or {}
    return bool(meta.get("project") or meta.get("group")) and summary["id"] not in dropped


def find(sid):
    """The session of that id. NotFound only where the daemon has none either: a server that has just started may not have
    heard of its sessions yet, which run on (Failed, until it has)."""
    with state.lock:
        s = state.sessions.get(sid)
    if s is None:
        if ours(daemon.ask("get", sid)):
            raise held.Failed(f"session {sid} is not heard of yet")
        raise errors.NotFound("no such session")
    return s


def take(summary):
    """The mirror of a session the daemon says there is, new or known. Caller holds `lock`.
    None for one that is not ours()."""
    if not ours(summary):
        return None
    s = state.sessions.get(summary["id"])
    if s is None:
        s = state.sessions[summary["id"]] = Session(summary)
    else:
        s.apply(summary)
    return s


def sync():
    """state.sessions as the daemon lists them now. Returns those it lost (see revive())."""
    listed = daemon.ask("list")
    with state.lock:
        for gone in state.sessions.keys() - {s["id"] for s in listed}:
            del state.sessions[gone]
        # A chat is resumed for its user; a run someone started in a terminal is theirs to start again.
        return [s for s in map(take, listed) if s and s.lost and s.ui == "chat"]


log = get_logger("web UI server")
following = threading.Event()  # set: follow() ends (a server that goes just goes; its tests say so)


LOST_WITHIN = 45  # seconds from this server's start on in which a chat it found running may turn out to have been lost before:
# the daemon, started with it, waits 30 s for the session's holder (SBX-28)


def follow(pause=0.5):
    """Keeps state.sessions current for as long as this server runs: every change the daemon
    says, and all of it again whenever the daemon was away (an update of its own, a restart). A chat that runs as
    this server starts, and that the daemon then says went with the machine, is resumed (revive(), WEB-37)."""
    watching = Repeated(log, "following the session daemon")  # LOG-34..LOG-36
    found = until = None  # the ids of the chats that ran as the daemon first said, and until when they may prove lost

    def lost_with_the_machine():
        """Those the daemon says now are lost. Caller holds `lock`."""
        if not found or time.monotonic() > until:
            return []
        lost = [s for i in found if (s := state.sessions.get(i)) is not None and s.lost]
        found.difference_update(s.id for s in lost)
        return lost
    while not following.is_set():
        try:
            for message in daemon.ask("watch"):
                watching.succeeded()
                went = []
                with state.lock:
                    if "ok" in message:
                        dropped.intersection_update(s["id"] for s in message["ok"])
                        for gone in state.sessions.keys() - {s["id"] for s in message["ok"]}:
                            went.append(state.sessions.pop(gone))
                        for summary in message["ok"]:
                            take(summary)
                        if found is None:
                            found, until = {i for i, s in state.sessions.items() if s.exit is None and s.ui == "chat"}, time.monotonic() + LOST_WITHIN
                    elif "session" in message:
                        take(message["session"])
                    elif "gone" in message:
                        dropped.discard(message["gone"])
                        went.append(state.sessions.pop(message["gone"], None))
                    ended, lost = last_of_runs(went), lost_with_the_machine()
                if ended:
                    for _, run_id in ended:
                        plugins.end_servers(run_id)
                if lost:
                    threading.Thread(target=revive, args=(lost,), daemon=True).start()
        except (held.Failed, OSError) as e:
            if not following.is_set():
                watching.failed(f"the session daemon does not answer: {e}", f"asked again in {pause} s")
        following.wait(pause)


def last_of_runs(went):
    """Of the sessions gone from the list some other way than this server's Delete (another driver's,
    an orchestrator's delete_session), the project runs none of whose sessions is listed any more:
    (project, run_id) each. Caller holds `lock`."""
    left = {o.run_id for o in state.sessions.values()}
    return sorted({(s.project, s.run_id) for s in went
                   if s is not None and getattr(s, "project", "") and getattr(s, "run_id", "") and s.run_id not in left})


def restore():
    """Takes up the sessions the daemon holds, running or ended, whoever started them; those that
    went while no daemon listened (a reboot) are resumed (revive()). And follows them from here on."""
    try:
        lost = sync()
    except held.Failed as e:
        log.warning(f"the session daemon does not answer: {e}; no session is resumed")
        lost = []
    if lost:
        threading.Thread(target=revive, args=(lost,), daemon=True).start()
    threading.Thread(target=follow, daemon=True).start()


def forget_run(run_id, project=""):
    """A run whose last session was deleted (SVC-53): deleted for good through the driver interface
    (what its agent kept of it on this machine, its home copy with the run's conversations, goes), or
    kept, its record marked deleted, while an open item is listed on its branch, the project's view
    cannot be trusted, or a run it started has a record (SVC-54..SVC-56). `project`: the session's,
    for a record that keeps none. Says what failed."""
    try:
        return records.delete_run(dict(os.environ), run_id, project)
    except Die as e:
        return [str(e)]


DOCKER_WAIT = 300  # seconds revive() waits for Docker after a reboot


def revive(ended):
    """Resumes the sessions that went while no daemon listened (a reboot, a crash): each in the
    state it was in (the daemon carries that over). Once Docker answers, which after a boot may take a while."""
    for _ in range(DOCKER_WAIT):
        if runs.docker_ready():
            break
        time.sleep(1)
    for s in ended:
        with state.lock:
            if state.sessions.get(s.id) is not s:  # resumed or deleted meanwhile
                continue
        try:
            start(s.project, "resume", s.run_id, role=s.role, group=s.group or None)
        except (OSError, ValueError, held.Failed) as e:
            log.warning(f"session {s.id} ({s.project or '@' + s.group}, run {s.run_id}): could not resume it: {e}; "
                        "it stays as it was")


def drop(s):
    """Forget a session: gone from the daemon (stopped first, if it still runs) and from here.
    Caller holds `lock`."""
    state.sessions.pop(s.id, None)
    dropped.add(s.id)  # what the daemon says of it on its way out (stopped) does not bring it back
    try:
        daemon.ask("remove", s.id)
    except errors.NotFound:  # forgotten by another driver meanwhile
        pass


def start(project, kind, run_id, task=None, images=None, role=None, branch=None, group=None, base=None):
    """A new session, or the live one it would double. A new run takes `role`, any (the first
    without one: named here, so resuming it takes the same); a resumed one the role it ran as.
    A new run on `branch` (a pull request's) works on that existing branch instead of one of its
    own; one given `base` on a branch of its own cut from that one, as is a resumed one again.
    A resumed one goes back to the branch it ran on, and stays the session of the run that started
    it (its parent, an orchestrator's), if one did. With `group`, a project group's run: an
    orchestrator, which starts sessions on the group's projects; started on `project` where one is
    given, on `branch` of it where given, else on no project's repo and with no branch."""
    images = held.pictures(images)  # checked before a run is started for them
    project, group = project or "", group or ""
    if not (project or group):
        raise ValueError("a session is a project's, or a project group's")
    if group and not project and branch is not None:
        raise ValueError("a project group's run on no project has no branch")
    if branch is not None and (kind != "run" or not isinstance(branch, str) or not BRANCH.fullmatch(branch)):
        raise ValueError("a branch starts a new run, and is a branch's name")
    if base is not None and (kind != "run" or group or branch or not isinstance(base, str) or not BRANCH.fullmatch(base)):
        raise ValueError("a base starts a new project's run on a branch of its own, and is a branch's name")
    if (task is not None or images) and (kind != "run" or not isinstance(task or "", str) or not ((task or "").strip() or images)):
        raise ValueError("a task starts a new run, and is text")
    if kind == "run":
        run_id = secrets.token_hex(3)
    elif kind != "resume" or not RUN_ID.fullmatch(run_id or ""):
        raise ValueError("kind must be run, or resume with a 6-hex-char run_id")
    with state.lock:
        live = [s for s in state.sessions.values() if (s.project, s.group, s.run_id) == (project, group, run_id) and s.exit is None]
    for s in live:  # as the daemon has it now: a page may have heard of its end before this server did
        try:
            s.taken(daemon.ask("get", s.id))
        except errors.NotFound:  # forgotten by another driver meanwhile
            pass
    with state.lock:
        ended = None
        for s in list(state.sessions.values()):
            if (s.project, s.group, s.run_id) != (project, group, run_id):
                continue
            # Two containers on one branch would push over each other: hand back the live one.
            # An ended one stays (its tab shows how it ended) until the next one of its run replaces it:
            # a run is one session however often it is resumed, and a resumed chat replays it.
            if s.exit is None:
                return s
            ended = ended or s
        if role is None and ended:
            role = ended.role
        if branch is None:
            branch = ended.branch if ended else ""
        if base is None:
            base = ended.base if ended else ""
        # One an orchestrator started stays its own, however it is resumed here (issue #444).
        parent = ended.parent if ended else ""
    role = projects.session_role(role, resumed=kind == "resume")
    # Without the lock: the run is worked out first, which may take a while (USR-02), and of two starts of one run the
    # daemon hands both the same session. It forgets the ended ones of this run as it starts the new one, which takes over
    # from them: its name, what was typed and picked but never reached its agent.
    started = daemon.ask("run", project, kind, run_id, role=role, branch=branch,
                         info=plugins.agent_offers().get(project, {}) if project else {}, task=task, images=images,
                         **({"group": group} if group else {}), **({"base": base} if base else {}),
                         **({"parent": parent} if parent else {}))
    with state.lock:
        for s in list(state.sessions.values()):
            if (s.project, s.group, s.run_id) == (project, group, run_id) and s.id != started["session"]["id"]:
                del state.sessions[s.id]
        return take(started["session"])
