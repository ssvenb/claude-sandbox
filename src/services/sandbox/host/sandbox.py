"""Layer 3, the sandbox service: a run's image, built where it is not up to date (SBX-03), and the agent's container, started from it and
carried to the run's process and back (SBX-10), through the runtime port. The run's process asks for them (daemon.py's `container`), again and again
where this service goes meanwhile: each asking is a Carried.

What is asked for, `asked`, is the driver interface's to say: {agent, kind, name, file, build_args, keep, entries, env, terminal, began, there}
(image() and Carried say what each is). Nothing here knows an agent, a plugin or a project.
"""
from __future__ import annotations

import base64
import os
import queue
import threading
import time

from common.host import SANDBOX, Die, Repeated, warning
from orchestration.host.image import (AGENT_LABEL, FILE_LABEL, KIND_LABEL, LABEL as INPUTS_LABEL, NAME_LABEL,
                                      OWNER, inputs as image_inputs, tag as image_tag)
from orchestration.host.runtime import NotFound, PortError, Runtime
from services.interface.wire import Error
from services.sandbox.host.spec import workload

LOOK = 0.2  # seconds between two looks at whether who asked is still there
AGAIN = 1.0  # seconds between two tries to attach to a container whose runtime went meanwhile
AHEAD = 64  # parts of a container's output read ahead of the run's process
REMOVED = 137  # the exit status of a container that was removed: killed, as Docker has it
BUILDING = threading.Lock()  # one image build (and removal of old images) at a time (INST-32): two cold ones at once starve each other


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a session whose process cannot (it hands a
    signal on rather than dying of it). Whether there was one."""
    try:
        return Runtime().ask("workload.remove", {"name": container_name(run_id)})
    except PortError as e:
        raise Die(e.message) from None


# --- the image ------------------------------------------------------------------------------------------------------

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


def still_there(there: dict, kind: str, name: str, file: str = "") -> bool:
    """Whether the project or project group an image was built for is still there, by what the driver said of them as it started the run
    (`there`): {projects: [the projects' files], projects_dir, files: {a project's file elsewhere: whether it is there}, groups: [their
    names], or null where they cannot be read}. One it says nothing of is taken to be there."""
    if kind == "group":
        return there.get("groups") is None or name in there["groups"]
    file = file or os.path.join(there.get("projects_dir") or "", f"{name}.json")
    if file in (there.get("projects") or []):
        return True
    return os.path.dirname(file) != there.get("projects_dir") and (there.get("files") or {}).get(file, True)


class Gone(Exception):
    """Who asked went."""


def image(ask, asked: dict, build: list[str], tell, gone) -> int:
    """The image of `agent` and the project (`kind` "project") or project group ("group") `name`, built with `build_args` and `build`, the
    run's hooks' (`--build-arg NAME=VALUE` pairs), unless nothing it is built from changed: 0, or the exit status of a build that failed.
    `file`: a project's file, which its image's labels name. `keep`: the build args whose empty value means the value the image under its
    tag was built with (labelled so), such as a CLI version the registry did not name (SET-72). `ask(op, args, …)`: the runtime port;
    `tell(which, data)`: what the run's user is told, on "out" or "err"; Gone once `gone()`."""
    agent, kind, name = asked["agent"], asked["kind"], asked["name"]
    image_ = image_tag(agent, kind, name)

    def say(line: str) -> None:
        tell("out", f"{line}\n".encode())
    if not BUILDING.acquire(blocking=False):
        say("⏳ Waiting for another session's image build to finish")
        while not BUILDING.acquire(timeout=LOOK):
            if gone():
                raise Gone()
    try:
        try:
            # Nothing it is built from changed since it was: no build at all, which on a slow
            # disk spares minutes of context transfer and cache checks. Asked under the lock,
            # as another session may just have built it.
            current = [i for i in ask("image.list", {"name": image_}) if image_ in i["names"]]
            build_args = kept([*asked["build_args"], *build], asked.get("keep") or (), current)
            digest = image_inputs(SANDBOX, build_args)
            if any(i["labels"].get(INPUTS_LABEL) == digest for i in current):
                say(f"🧱 Image up to date: {image_}")
                return 0
            # On the newest base images (INST-133); labelled whose it is, to find it
            # once that project or group is gone (INST-138).
            say(f"🔨 Building the image {image_}")  # LOG-04
            building = time.monotonic()
            built = ask("image.build", {
                "name": image_, "context": str(SANDBOX), "newest_bases": True,
                "labels": {INPUTS_LABEL: digest, AGENT_LABEL: agent, KIND_LABEL: kind, NAME_LABEL: name,
                           **({FILE_LABEL: asked["file"]} if asked.get("file") else {}),
                           **{arg_label(k): v for k, v in pairs(build_args) if k in (asked.get("keep") or ())}},
                "args": dict(pairs(build_args))}, said=tell, gone=gone)["exit"]
            if gone():
                raise Gone()
            if not built:
                say(f"🧱 Image built in {time.monotonic() - building:.0f} s: {image_}")  # LOG-26
            return built
        finally:
            # Built or not, before another session checks its own (INST-46).
            if not gone():
                remove_old(ask, asked, tell)
    finally:
        BUILDING.release()


def remove_old(ask, asked: dict, tell) -> None:
    """Removes this user's old images (INST-136): those the sandbox's run built that no tag of
    its own names (untagged), or whose project or project
    group is gone (still_there), but none a container uses (the runtime refuses that). Called with BUILDING held;
    a failure is said, and stops nothing."""
    mine = str(os.getuid())
    try:
        old = []
        for i in ask("image.list", {"built": True}):
            labels = i["labels"]
            if labels.get(OWNER, mine) != mine:
                continue  # another user's
            owner = (labels.get(AGENT_LABEL), labels.get(KIND_LABEL), labels.get(NAME_LABEL))
            if None in owner or image_tag(*owner) not in i["names"] \
                    or owner[1:] != (asked["kind"], asked["name"]) and not still_there(asked.get("there") or {}, *owner[1:], labels.get(FILE_LABEL, "")):
                old.append(i["id"])
        if old:
            ask("image.remove", {"ids": old})
    except Error as e:
        tell("err", (warning("sandbox", f"old sandbox images not removed: {e.message}; they are tried again after the next build") + "\n").encode())


# --- the container --------------------------------------------------------------------------------------------------------

class Carried:
    """One asking for the run's container: the image built and the container started where it was not yet, then its output handed on, from
    the byte its asker has reached in each (`start`), and what comes for it handed to it, until it ends or `gone()`. In events():

        {"said": {"out" | "err": base64}}   what the run's user is told before it: this service's own lines, and the build's
        {"up": true}                        it runs: it takes what heard() is given
        {"out" | "err": base64}             what it prints, each output from `start` on
        {"took": n}                         the first n pieces of input it was given it has
        {"exit": status}                    it has ended, or the build failed: the last

    `run` is the daemon's (its `state`: how far the container is, kept so that the next daemon knows), `before` the asking this one takes the
    place of, which is over first: there is one container, whoever asks how often (SBX-31). `asked` is image()'s, and `entries`, what
    of the run's spec the driver interface adds; `env`, the container's own, under the spec's; `terminal`, whether it has one;
    `began`, when the run's start began (time.monotonic(): LOG-26)."""

    def __init__(self, service, run, spec, asked: dict, start: dict, gone, before: "Carried | None" = None):
        self.service, self.run, self.spec, self.asked, self.before = service, run, spec, asked, before
        self.counts = {which: start.get(which, 0) for which in ("out", "err")}
        self.went = gone
        self.ended = threading.Event()  # no more is wanted of it
        self.over = threading.Event()  # and nothing more is done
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
        return self.service._ask(self.run.args["env"], op, args, **how)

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
            if isinstance(event, Error):
                raise event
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

    def tell(self, which: str, data: bytes) -> None:
        self._put({"said": {which: base64.b64encode(data).decode()}})

    def _work(self) -> None:
        last = None
        try:
            if self.before is not None:
                self.before.over.wait()
                self.before = None
            if not self.gone():
                self._carry()
        except Gone:
            pass
        except Error as e:
            last = Error(e.kind, f"Docker: {e.message}")
        except Exception as e:  # noqa: BLE001 - whatever it was, the run's user hears of it
            self.service.log.debug("the run's container failed", exc_info=True)  # LOG-06
            last = Error("failed", f"the run's container: {type(e).__name__}: {e}")
        finally:
            with self.changed:
                self.over.set()
                self.changed.notify_all()
            try:
                if last is not None:
                    self._put(last)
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
        state, there = self.run.state.get("container"), self._there()
        if state is None or state == "starting" and (there is None or there["state"] == "waiting"):
            if there is not None:  # one that a run before left, or that was made as the daemon went and not started
                if there["state"] == "running":
                    raise Error("failed", f"the container {self.name} runs already: another run has it")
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
        """The container started, as this service's of the run's session: 0, or the exit status of its image's build."""
        self.tell("out", f"🐳 Docker: {Runtime(self.run.args['env']).describe()}\n".encode())
        with self.run.lock:
            handed = workload([*self.spec.entries, *(self.asked.get("entries") or [])])
            build = list(self.spec.build)
        status = image(self.ask, self.asked, build, self.tell, self.gone)
        if status:
            return status
        if self.gone():
            raise Gone()
        network = self.service.own.network(self.run, self.name)
        began = self.asked.get("began")
        took = "" if began is None else f" (the run's start took {time.monotonic() - began:.0f} s)"
        self.tell("out", f"📦 Starting the container {self.name}{took}\n".encode())  # LOG-04, LOG-26
        # What the plugins handed the sandbox (env, mounts, features), and the host's own
        # services at host.docker.internal from inside: the container has a network of its
        # own (NET-05), and nothing it serves is published (dev-server's demo container shows you the checkout).
        # Detached, and there until the run is over: what it prints and how it ends are its log's (RTM-17).
        self._kept("starting")
        self.service.start_agents(self.run, {
            **handed, "name": self.name, "image": image_tag(self.asked["agent"], self.asked["kind"], self.asked["name"]),
            "env": {**(self.asked.get("env") or {}), **handed["env"]}, "networks": [{"name": network}],
            "input": True, "terminal": bool(self.asked.get("terminal")), "host_services": True,
            "reaper": True})  # an init process as its PID 1 reaps orphans (AGT-89)
        self._kept("started")
        return 0

    # --- its output and its input ----------------------------------------------------------------------------------------

    def _attached(self) -> None:
        """Followed to its end; where the runtime goes meanwhile, attached to again from the byte each output had reached (RTM-16)."""
        self._put({"up": True})
        while not self.gone():
            try:
                attachment = self.ask("workload.attach", {"name": self.name, "start": dict(self.counts)})
                with self.changed:
                    self.attachment = attachment
                    self.changed.notify_all()
                if self.gone():
                    attachment.close()
                    raise Gone()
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
                remove_old(self.ask, self.asked, self.tell)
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
                self.changed.wait_for(lambda: self.attachment is not None or self.over.is_set() or self.ended.is_set(), LOOK)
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
            elif self.over.is_set() or self.gone():
                return
        if what == "in":
            self.took += 1
            try:
                self._put({"took": self.took})
            except Gone:
                pass
