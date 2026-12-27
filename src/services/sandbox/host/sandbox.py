"""Layer 3, the sandbox service: a run's image, built where it is not up to date (SBX-03), and the agent's container, started from it and
carried to the run's process and back (SBX-10), through the runtime port. The run's process asks for them (daemon.py's `run_container`), again and again
where this service goes meanwhile: each asking is a Carried. What they are made of is in the run's environment, as its open_run gave it, and in its spec.
Nothing here knows an agent, a plugin or a project.
"""
from __future__ import annotations

import base64
import os
import queue
import threading
import time

from common.host import SANDBOX, Repeated, warning
from orchestration.host.image import (AGENT_LABEL, FILE_LABEL, HOST_LABEL, KIND_LABEL, LABEL as INPUTS_LABEL, NAME_LABEL,
                                      OWNER, inputs as image_inputs, sign_in_tag, tag as image_tag)
from orchestration.host.runtime import NotFound, PortError
from services.interface.wire import Error
from services.sandbox.host.spec import workload

LOOK = 0.2  # seconds between two looks at whether who asked is still there
AGAIN = 1.0  # seconds between two tries to attach to a container whose runtime went meanwhile
AHEAD = 64  # parts of a container's output read ahead of the run's process
CREDENTIALS = "/run/credentials"  # where the container finds the run's credentials, a secret of the credentials service's (CRED-01)
REMOVED = 137  # the exit status of a container that was removed: killed, as Docker has it
# What of the run's environment its container gets beside what the hooks pass: the core's, for every stage. The run's branch (SET-80), the group's
# branch prefix where it sets one (SET-23), and whether the run's role orchestrates its group (ORC-222); debug on in the run is debug on in its
# container-side helpers (LOG-13); the repo the run works on, with none the container starts an empty one (agent-stage.sh); where its work
# lands; a chat's bridge, the agent's first message, and what its briefing opens with.
CORE = ("RUN_ID", "RUN_DATE", "RESUME", "AGENT", "ENABLED_PLUGINS", "RUN_BRANCH", "BRANCH_PREFIX", "ORCHESTRATES", "CLAUDE_SANDBOX_LOG", "REPO_URL",
        "TARGET_BRANCH", "AGENT_UI", "AGENT_TASK", "ROLE_BRIEFING")
BUILD = ("AGENT", "AGENT_VERSION", "ENABLED_PLUGINS")  # agent, plugin mix and CLI version (which the run's job passes) are build args, so the image is built anew exactly when one changes
KEPT = ("AGENT_VERSION",)  # one that is empty: the version the image there is was built with, one the registry did not name (SET-72)
OF_A_SESSION = ("project", "group")  # the kinds of image that are a session's (KIND_LABEL)
NO_PLUGIN = "none/"  # an ENABLED_PLUGINS that names no plugin, for the Dockerfile takes an empty one for all of them: no directory is called so
LAST = 20  # lines of a build's end that a failed one's message has (SBX-58)
BUILDING = threading.Lock()  # one image build (and removal of old images) at a time (INST-32): two cold ones at once starve each other


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def taken(name: str) -> Error:
    """INST-147: why a run is refused while another run's container has the name."""
    return Error("refused", f"the container {name} runs already: it is another run's")


def pairs(build_args: list[str]) -> list[tuple[str, str]]:
    """`--build-arg NAME=VALUE` pairs as (NAME, VALUE)."""
    return [tuple(a.split("=", 1)) for a in build_args[1::2]]


def arg_label(arg: str) -> str:
    """The label an image records a kept build arg's value under."""
    return f"claude-sandbox.arg.{arg.lower()}"


def kept(build_args: list[str], keep, images: list) -> list[str]:
    """`build_args`, each one in `keep` that is empty taking the value `images` (the image under its
    tag) was built with, where it records one."""
    recorded = next((i["labels"] for i in images), {})
    out = []
    for k, v in pairs(build_args):
        if k in keep and not v:
            v = recorded.get(arg_label(k), "")
        out += ["--build-arg", f"{k}={v}"]
    return out


def owner_of(env: dict) -> tuple[str, str, str, str]:
    """Whose image a run of this environment has (INST-33): (its agent, "project" or "group", that one's name, the project's file or ""). One image per
    agent and project, a group's run its own; a group's run on a project (ORC-231) has the project's. The file is a text here: it says which project of
    that name it is."""
    file = env.get("PROJECT_CONFIG_FILE") or ""
    if not file:
        return env.get("AGENT", ""), "group", env.get("SANDBOX_GROUP", ""), ""
    return env.get("AGENT", ""), "project", os.path.basename(file).removesuffix(".json"), os.path.normpath(file)


def still_there(known: dict, kind: str, name: str, file: str = "") -> bool:
    """Whether the project or project group an image was built for is still there, by what the driver of the last run said of them (`known`,
    INST-136): {projects, groups: their names, null where they cannot be read; projects_dir?: where the projects' files are; files?: {a project's file
    elsewhere: whether it is there}}. One it can say nothing of is taken to be there."""
    names = known.get("projects" if kind == "project" else "groups")
    if names is None:
        return True
    where = known.get("projects_dir")
    if kind == "project" and file and where and os.path.dirname(file) != where:
        return (known.get("files") or {}).get(file, True)
    return name in names


class Gone(Exception):
    """Who asked went."""


def image(ask, env: dict, build: list[str], known: dict, tell, gone) -> int:
    """The image of a run of the environment `env`, built with BUILD of it and `build`, the run's hooks' (`--build-arg NAME=VALUE` pairs), unless nothing
    it is built from changed: 0, or the exit status of a build that failed. `ask(op, args, …)`: the runtime port; `known`: still_there()'s;
    `tell(data)`: what the run's user is told; Gone once `gone()`."""
    agent, kind, name, file = owner_of(env)
    tag = image_tag(agent, kind, name)

    def line_told(line: str) -> None:
        tell(f"{line}\n".encode())
    if not BUILDING.acquire(blocking=False):
        line_told("⏳ Waiting for another session's image build to finish")
        while not BUILDING.acquire(timeout=LOOK):
            if gone():
                raise Gone()
    try:
        try:
            # Nothing it is built from changed since it was: no build at all, which on a slow
            # disk spares minutes of context transfer and cache checks. Asked under the lock,
            # as another session may just have built it.
            current = [i for i in ask("image.list", {"name": tag}) if tag in i["names"]]
            given = dict(pairs(build))
            build_args = kept([word for n, v in {**{n: env.get(n, "") for n in BUILD}, **given}.items() for word in ("--build-arg", f"{n}={v}")], KEPT, current)
            digest = image_inputs(SANDBOX, build_args)
            if any(i["labels"].get(INPUTS_LABEL) == digest for i in current):
                line_told(f"🧱 Image up to date: {tag}")
                return 0
            # On the newest base images (INST-133); labelled whose it is, to find it
            # once that project or group is gone (INST-138).
            line_told(f"🔨 Building the image {tag}")  # LOG-04
            building = time.monotonic()
            built = ask("image.build", {
                "name": tag, "context": str(SANDBOX), "newest_bases": True,
                "labels": {INPUTS_LABEL: digest, AGENT_LABEL: agent, KIND_LABEL: kind, NAME_LABEL: name, **({FILE_LABEL: file} if file else {}),
                           **{arg_label(k): v for k, v in pairs(build_args) if k in KEPT}},
                "args": dict(pairs(build_args))}, said=lambda _, data: tell(data), gone=gone)["exit"]
            if gone():
                raise Gone()
            if not built:
                line_told(f"🧱 Image built in {time.monotonic() - building:.0f} s: {tag}")  # LOG-26
            return built
        finally:
            # Built or not, before another session checks its own (INST-46).
            if not gone():
                remove_old(ask, env, known, tell)
    finally:
        BUILDING.release()


def of_agent(ask, agent: str) -> str | None:
    """SBX-57: the image, by its ID, that a sign-in of the agent, or its check, is run in: the newest there is of a session's, else a sign-in's own."""
    mine = str(os.getuid())
    its = [i for i in ask("image.list", {"built": True}) if i["names"] and i["labels"].get(AGENT_LABEL) == agent and i["labels"].get(OWNER, mine) == mine]
    sessions = [i for i in its if i["labels"].get(KIND_LABEL) in OF_A_SESSION]
    found = max(sessions, key=lambda i: i["created"], default=None) or next((i for i in its if sign_in_tag(agent) in i["names"]), None)
    return found["id"] if found else None


def for_sign_in(ask, agent: str, tell, gone) -> str:
    """SBX-58: of_agent()'s, built first where there is none, with the agent's program and no plugin's or project's tools: what the build prints goes to
    `tell(data)`, and nothing, once, as it is built. Error with its last lines where it fails; Gone once `gone()`."""
    if (there := of_agent(ask, agent)) is not None:
        return there
    if not BUILDING.acquire(blocking=False):
        tell("⏳ Waiting for another image build to finish\n".encode())
        while not BUILDING.acquire(timeout=LOOK):
            if gone():
                raise Gone()
    try:
        if (there := of_agent(ask, agent)) is not None:  # built meanwhile
            return there
        args, last = {"AGENT": agent, "AGENT_VERSION": "", "ENABLED_PLUGINS": NO_PLUGIN}, bytearray()

        def said(_, data: bytes) -> None:
            last.extend(data)
            del last[:-(64 << 10)]
            tell(data)
        name = sign_in_tag(agent)
        digest = image_inputs(SANDBOX, [word for n, v in args.items() for word in ("--build-arg", f"{n}={v}")])
        status = ask("image.build", {"name": name, "context": str(SANDBOX), "newest_bases": True, "args": args,
                                     "labels": {INPUTS_LABEL: digest, AGENT_LABEL: agent, KIND_LABEL: "sign-in"}}, said=said, gone=gone)["exit"]
        if gone():
            raise Gone()
        if status:
            lines = bytes(last).decode("utf-8", "replace").rstrip().splitlines()[-LAST:]
            raise Error("failed", "\n".join([f"the image {name} was not built (exit status {status}):", *lines]))
        if (there := of_agent(ask, agent)) is None:
            raise Error("failed", f"the image {name} was built, and is not there")
        tell(b"")
        return there
    finally:
        BUILDING.release()


def remove_old(ask, env: dict, known: dict, tell) -> None:
    """Removes this user's old images (INST-136): those the sandbox's run built that no tag of
    its own names (untagged), or that were built for a sign-in of an agent that has a session's by now, or whose project or project
    group is gone (still_there), but none a container uses (the runtime refuses that), and never the run's own. Called with BUILDING held;
    a failure is said, and stops nothing."""
    mine = str(os.getuid())
    try:
        old, there = [], ask("image.list", {"built": True})
        signed = {i["labels"].get(AGENT_LABEL) for i in there if i["names"] and i["labels"].get(KIND_LABEL) in OF_A_SESSION and i["labels"].get(OWNER, mine) == mine}
        for i in there:
            labels = i["labels"]
            if labels.get(OWNER, mine) != mine:
                continue  # another user's
            if HOST_LABEL in labels:
                continue  # the services' own: install.sh's to remove (STK-13)
            if labels.get(KIND_LABEL) == "sign-in" and labels.get(AGENT_LABEL) not in signed and sign_in_tag(labels.get(AGENT_LABEL) or "") in i["names"]:
                continue
            owner = (labels.get(AGENT_LABEL), labels.get(KIND_LABEL), labels.get(NAME_LABEL))
            if None in owner or image_tag(*owner) not in i["names"] \
                    or owner[1:] != owner_of(env)[1:3] and not still_there(known, *owner[1:], labels.get(FILE_LABEL, "")):
                old.append(i["id"])
        if old:
            ask("image.remove", {"ids": old})
    except Error as e:
        tell((warning("sandbox", f"old sandbox images not removed: {e.message}; they are tried again after the next build") + "\n").encode())


# --- the container --------------------------------------------------------------------------------------------------------

class Carried:
    """One asking for the run's container: its host stages waited for, the image built and the container started where it was not yet, then its output
    handed on, from the byte its asker has reached in each (`start`), and what comes for it handed to it, until it ends or `gone()`. In events():

        {"build": base64}                   what the image's build prints, and this service's own lines about it
        {"started": true}                   the container is there: it takes what heard() is given
        {"out" | "err": base64}             what it prints, each output from `start` on
        {"took": n}                         the first n pieces of input it was given it has: what a service that goes had not taken is sent the next
        {"exit": status}                    it has ended, or its image's build failed with that status: the last
        {"failed": {kind, message}}         why there is none: the last

    `run` is the daemon's (its `state`: how far the container is, kept so that the next daemon knows), `before` the asking this one takes the
    place of, which is over first: there is one container, whoever asks how often (SBX-31). `tty`: whether it has a terminal, of `size`."""

    def __init__(self, service, run, spec, tty: bool, size, start: dict, gone, before: "Carried | None" = None):
        self.service, self.run, self.spec, self.tty, self.size, self.before = service, run, spec, tty, size, before
        self.counts = {which: start.get(which, 0) for which in ("out", "err")}
        self.went = gone
        self.ended = threading.Event()  # no more is wanted of it
        self.finished = threading.Event()  # and nothing more is done
        self.name = container_name(service.run_id_of(run))
        self.events_: queue.Queue = queue.Queue(AHEAD)
        self.changed = threading.Condition()  # over the next two
        self.attachment, self.took = None, 0
        self.failing = Repeated(service.log, f"run {run.id}: following its container {self.name}")

    def gone(self) -> bool:
        return self.ended.is_set() or self.went()

    def end(self) -> None:
        """No more of it: a build ended, the container left as it is."""
        self.ended.set()
        with self.changed:
            if self.attachment is not None:
                self.attachment.close()
            self.changed.notify_all()

    def ask(self, op: str, args: dict, **how):
        return self.service._ask(op, args, **how)

    # --- what its asker hears ----------------------------------------------------------------------------------------

    def events(self):
        threading.Thread(target=self._work, daemon=True, name=f"container {self.run.id}").start()
        while not self.gone():
            try:
                event = self.events_.get(timeout=LOOK)
            except queue.Empty:
                continue
            if event is None:
                return
            yield event

    def _put(self, event) -> None:
        """Waiting where its asker is slow; Gone once it is."""
        while not self.gone():
            try:
                self.events_.put(event, timeout=LOOK)
                return
            except queue.Full:
                continue
        raise Gone()

    def tell(self, data: bytes) -> None:
        self._put({"build": base64.b64encode(data).decode()})

    def _work(self) -> None:
        last = None
        try:
            if self.before is not None:
                self.before.finished.wait()
                self.before = None
            if not self.gone():
                self._carry()
        except Gone:
            pass
        except Error as e:
            last = {"kind": e.kind, "message": e.message}
        except Exception as e:  # noqa: BLE001 - whatever it was, the run's user hears of it
            self.service.log.debug("the run's container failed", exc_info=True)  # LOG-06
            last = {"kind": "failed", "message": f"the run's container: {type(e).__name__}: {e}"}
        finally:
            with self.changed:
                self.finished.set()
                self.changed.notify_all()
            try:
                if last is not None:
                    self._put({"failed": last})
                self._put(None)
            except Gone:
                pass

    # --- the image, and the container started --------------------------------------------------------------------------

    def _there(self) -> dict | None:
        try:
            return self.ask("workload.inspect", {"name": self.name})
        except Error as e:
            if e.kind != "not_found":
                raise
            return None

    def _kept(self, how: str) -> None:
        with self.run.lock:
            self.run.state["container"] = how
            self.service.save(self.run)

    def _carry(self) -> None:
        while not self.service.staged_within(self.run, LOOK):
            if self.gone():
                raise Gone()
        state, there = self.run.state.get("container"), self._there()
        if state is None or state == "starting" and (there is None or there["state"] == "waiting"):
            if self.service.tied_elsewhere(self.run, self.name) or there is not None and there["state"] == "running":
                raise taken(self.name)
            if there is not None:  # one that a run before left, or that was made as the daemon went and not started
                self.ask("workload.remove", {"name": self.name})
            status = self._started()
            if status:
                self._put({"exit": status})
                return
        elif there is None:  # it was removed: its run is being stopped
            self._put({"exit": REMOVED})
            return
        elif state == "starting":
            self._kept("started")
        self._attached()

    def _started(self) -> int:
        """The container started: 0, or the exit status of its image's build."""
        env = self.run.args["env"]
        self.tell(f"🐳 Docker: {self.service.backend().describe()}\n".encode())
        with self.run.lock:
            handed, build = workload(self.spec.entries), list(self.spec.build)
        status = image(self.ask, env, build, self.service.known, self.tell, self.gone)
        if status:
            return status
        if self.gone():
            raise Gone()
        own = self.service.contained.agents(self.run.state["session"], self.run.id, env)
        way_out = self.service.own.network(self.run, self.name)
        # What the plugins handed the sandbox (env, mounts, features) over the core's own, the run's credentials, and the host's own
        # services at host.docker.internal from inside: the container has a way out of its
        # own (NET-05) beside its network with the services it may call (NET-02), and nothing it serves is published (dev-server's demo container shows you the checkout).
        # Detached, and there until the run is over: what it prints and how it ends are its log's (RTM-17).
        core = {"HOST_UID": str(os.getuid()),  # whose the host's mounts are (Claude's ~/.claude): the agent's user takes that uid
                **{name: env[name] for name in CORE if env.get(name)}, "ENABLED_PLUGINS": env.get("ENABLED_PLUGINS", "")}
        self._kept("starting")
        self.service.start_agents(self.run, {
            **handed, "name": self.name, "image": image_tag(*owner_of(env)[:3]), "env": {**core, **handed["env"], **own["env"]},
            "mounts": [*handed["mounts"], own["mount"], {"source": {"secret": f"credentials/{self.run.id}"}, "target": CREDENTIALS, "readonly": True}],
            "networks": [own["network"], {"name": way_out}], "input": True, "terminal": self.tty, "host_services": True,
            "reaper": True})  # an init process as its PID 1 reaps orphans (AGT-89)
        self._kept("started")
        return 0

    # --- its output and its input ----------------------------------------------------------------------------------------

    def _attached(self) -> None:
        """Followed to its end; where the runtime goes meanwhile, attached to again from the byte each output had reached (RTM-16)."""
        self._put({"started": True})
        while not self.gone():
            try:
                attachment = self.ask("workload.attach", {"name": self.name, "start": dict(self.counts)})
                with self.changed:
                    self.attachment = attachment
                    self.changed.notify_all()
                if self.gone():
                    attachment.close()
                    raise Gone()
                if self.size:
                    attachment.send({"size": self.size})
                    self.size = None
                for event in attachment:
                    if "exit" in event:
                        self._ended(event["exit"])
                        return
                    [(which, data)] = event.items()
                    self._put({which: base64.b64encode(data).decode()})
                    self.counts[which] += len(data)
                    self.failing.succeeded()
            except (Error, PortError) as e:
                if self.gone():
                    raise Gone() from None
                if isinstance(e, NotFound) or getattr(e, "kind", None) == "not_found":
                    self._put({"exit": REMOVED})
                    return
                self.failing.failed(e.message, "it is attached to again")
            finally:
                with self.changed:
                    if self.attachment is not None:
                        self.attachment.close()
                    self.attachment = None
            self.ended.wait(AGAIN)
        raise Gone()

    def _ended(self, status: int) -> None:
        """The container has ended: old images go, unless another session checks, builds or
        removes them right now, whose removal follows (INST-137)."""
        if BUILDING.acquire(blocking=False):
            try:
                remove_old(self.ask, self.run.args["env"], self.service.known, self.tell)
            finally:
                BUILDING.release()
        self._put({"exit": status if status >= 0 else 128 - status})

    def heard(self, message) -> None:
        """What comes for the container: {"in": base64}, {"size": [rows, columns]}, {"signal": number}, each once it runs."""
        if not isinstance(message, dict) or len(message) != 1:
            return
        [(what, value)] = message.items()
        if what == "in":
            value = base64.b64decode(value)
        elif what not in ("size", "signal"):
            return
        while True:
            with self.changed:
                self.changed.wait_for(lambda: self.attachment is not None or self.finished.is_set() or self.ended.is_set(), LOOK)
                attachment = self.attachment
            if attachment is not None:
                try:
                    attachment.send({what: value})
                    break
                except PortError as e:
                    if e.kind == "refused":  # a size that is none, a signal that is none
                        return
                    self.service.log.debug(f"run {self.run.id}: its container did not get its {what}: {e.message}")
                    if self.ended.wait(LOOK):
                        return
            elif self.finished.is_set() or self.gone():
                return
        if what == "in":
            self.took += 1
            try:
                self._put({"took": self.took})
            except Gone:
                pass
