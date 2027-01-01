"""Layer 3, the sandbox service, host side: the runs' own containers (SBX-32), which no code of the agent's runs in: the run's, in which its session's
holder and under it the run's process are, its executor's, in which the run's job and its other jobs are, and one for each process of a plugin's that outlives its hook (SBX-38); the secret each is handed, the
networks they are on, and the services beside them there; and of the agent's container, and of each beside it that takes routes, its own network and its token. All of it is one session's, named and labelled by it, so that nothing of a resumed run is
of the session before.

    contained = Contained(service)             the daemon (daemon.py): its `_ask` is the port's
    contained.hand(kind, sid, values)          values ({key: bytes}) put in the secret of the session's container of that kind
    contained.start(kind, sid, run, argv, …)   that container started, on the run's own network; an executor's with a way out besides (NET-01, NET-04)
    contained.process(sid, run, name, argv, …) what the container of a plugin's process is started with (SBX-38, SBX-39), which the daemon ties to the session
    contained.end(cid)                         that container's program told to end (SIGTERM), until it has or ENDS s are over
    contained.agents(sid, run, env)            what the agent's container has of the session: its own network and its token (NET-02, SBX-36)
    contained.siblings(sid, run, kind)         and what one beside it has that takes routes, on its own network of that kind (NET-03, SBX-36)
    contained.network(sid, run, …)             a network of the session's, made where it is not there, the services on it that belong there
    contained.joined(network, name)            that container, which runs, on the session's network too (NET-03)
    contained.said(name)                       the container's last lines (SBX-35)
    contained.kept(sid, name)                  the end of the container's log kept with the session, before it is removed; contained.logs(sid) what those there are have in it (SBX-60)
    contained.clear(sid)                       every container, network and secret of the session gone (SBX-33, NET-07)
    contained.follow()                         as long as the service: the containers there are and what becomes of them (SBX-34), told the service
                                               (found, container_ended); each service's connected to the runs' networks as it starts (NET-06). Of a container
                                               that is neither a run's of this HOME's nor a service's, the runtime is asked nothing (SBX-43)
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import sys
import threading
import time

from common.host import DEBUG_ENV, SANDBOX, Repeated, debug_on
from orchestration.host.image import RUNS
from orchestration.host.runtime import ENV_NAME, PortError
from services.interface import wire
from services.interface.wire import Error

RUN, EXECUTOR, PROCESS = "run", "executor", "plugin"  # the kinds of container
AGENT = "agent"  # and what of a session's is the agent's container's: its secret, its network
SIBLING = "sibling"  # the secret of those beside it that take routes
KIND, SESSION, OF, HOME = "claude-sandbox.kind", "claude-sandbox.session", "claude-sandbox.run", "claude-sandbox.home"  # labels: what it is, whose
SERVICE, SERVICES = "claude-sandbox.service", {KIND: "service"}  # a service's container's, which the compose file gives it: which service's it is, and that it is one's
RELAY, RELAYS = "relay", {KIND: "relay"}  # and that of a driver's container that passes requests on, which is no service's: on the networks of what is `served` (NET-03) it is as one is
ON = "claude-sandbox.services"  # a network's label: the services that are on it, by their names, a comma between two
AT = wire.AT  # where its secret is mounted
# The programs of the runs' image (STK-38) that its containers start: at the same place there as here, and in this service's own image not at all. A session's holder,
# whom the run's process follows, and what lays out what a plugin's process is handed, whom that process's own program follows.
HOLDER, PROGRAM = (SANDBOX / f"src/interfaces/driver/host/{name}.py" for name in ("holder", "process"))
ENDS = 30.0  # seconds a plugin's process has to end after its SIGTERM (SBX-38)
LOG = 1 << 20  # bytes of the end of each container's log that are kept with the session (SBX-60)
LAST = 20  # lines of what a container said that are shown of one that did not come up
LEAVES = 17.0  # seconds an executor's container has to end by itself: what the run's job left has 5 s after its SIGTERM (JOB-11), 10 more to die, and 2 to say so
LOOK = 0.1  # seconds between two looks at whether it has
AGAIN = 1.0  # seconds between two tries to reach the runtime


def container(kind: str, sid: str) -> str:
    return f"claude-sandbox-{kind}-{sid}"


def secret(kind: str, sid: str) -> str:
    return f"sandbox/{sid}-{kind}"


class Contained:
    def __init__(self, service):
        self.service = service
        self.reached = threading.Event()  # the runtime has answered since the service started, which is on the runs' networks since
        self.first = True  # until the runs' containers there are have been heard of once

    def ask(self, op: str, args: dict):
        return self.service._ask(op, args)

    def home(self) -> str:
        return hashlib.sha256(os.path.realpath(self.service.home).encode()).hexdigest()[:16]

    def labels(self, sid: str, run: str) -> dict:
        return {SESSION: sid, OF: run, HOME: self.home()}

    # --- the containers ------------------------------------------------------------------------------------------

    def hand(self, kind: str, sid: str, values: dict) -> None:
        for key, data in values.items():
            self.ask("secret.put", {"name": secret(kind, sid), "key": key, "data": data})

    def start(self, kind: str, sid: str, run: str, argv: list, outbound: bool = False) -> str:
        """The container of that kind started, its program `argv`: its name. Its environment is the image's and what is this service's to say (USR-16)."""
        self.ask("workload.run", self._own(kind, sid, sid, run, argv, outbound))
        return container(kind, sid)

    def _own(self, kind: str, of: str, sid: str, run: str, argv: list, outbound: bool, env: dict | None = None) -> dict:
        """What one of the runs' own containers is started with (SEC-110); `of`: what it and its secret are named after."""
        networks = [{"name": self.network(sid, run, kind="own", services=wire.SERVICES)},
                    *([{"name": self.network(sid, run, kind="own-out", outbound=True)}] if outbound else [])]
        return {
            "name": container(kind, of), "image": RUNS, "labels": {KIND: kind, **self.labels(sid, run)}, "command": argv[0], "args": list(argv[1:]),
            "env": {**(env or {}), "HOME": str(self.service.home), wire.ADDRESSES: wire.named(), wire.HANDED: AT, wire.SESSION: sid, **({DEBUG_ENV: "debug"} if debug_on() else {})},
            "user": f"{os.getuid()}:{os.getgid()}", "unprivileged": True, "reaper": True, "networks": networks, "host_services": outbound,
            "mounts": [{"source": {"secret": secret(kind, of)}, "target": AT, "readonly": True}]}

    def process(self, sid: str, run: str, of: str, argv: list, env: dict, alias: str | None = None) -> dict:
        """What the container of a plugin's process is started with, its program `argv`: beside the executor's, with its way out, and the environment `env`
        of the run's job, but for names that are no variable's to the port (a shell's exported functions); on the agent's network too, as `alias`, where it
        serves the agent (SBX-39)."""
        found = self._own(PROCESS, of, sid, run, [sys.executable, "-I", str(PROGRAM), *argv], True, {k: v for k, v in env.items() if ENV_NAME.fullmatch(k)})
        if alias is not None:
            found["networks"].append({"name": self.network(sid, run, kind=AGENT, services=self._agents_services(env)), "aliases": [alias]})
        return found

    def end(self, cid: str) -> None:
        """Back once the container has ended or ENDS s are over, or where there is none. The port ends no workload gently: the signal goes over an attachment."""
        try:
            attachment = self.ask("workload.attach", {"name": cid, "start": {}})
        except Error as e:
            if e.kind == "not_found":
                return
            raise
        late = threading.Timer(ENDS, attachment.close)
        late.daemon = True
        late.start()
        try:
            attachment.send({"signal": 15})
            for _ in attachment:  # until its end
                pass
        except PortError as e:
            raise Error(e.kind, e.message) from None
        finally:
            late.cancel()
            attachment.close()

    @staticmethod
    def _agents_services(env: dict) -> tuple:
        """Those that the agent's container of a run with the environment `env` may call: the delegation service where the run orchestrates its group (NET-02)."""
        return ("credproxy", *(("delegation",) if env.get("ORCHESTRATES") == "1" else ()))

    def agents(self, sid: str, run: str, env: dict) -> dict:
        """What the agent's container is started with, of a run with the environment `env`: a network of its own with the services it may call, their
        addresses there and its token (SBX-36)."""
        return self._caller(sid, run, AGENT, "container", AGENT, self._agents_services(env))

    def siblings(self, sid: str, run: str, kind: str, served: bool) -> dict:
        """What a container beside the agent's that takes routes is started with: a network of its own, of that kind, with the credential proxy on
        it (NET-03), and where it is `served` the web UI, the proxy's address there and the token of such a container, which the agent's never has (SBX-36, SEC-16)."""
        return self._caller(sid, run, SIBLING, "sibling", kind, ("credproxy",), beside=(RELAY,) if served else ())

    def _caller(self, sid: str, run: str, handed: str, who: str, kind: str, services: tuple, beside: tuple = ()) -> dict:
        """A container of the run that calls these services as `who`@<run>: its token in the session's secret `handed`."""
        self.hand(handed, sid, {"token": self.service.sign(f"{who}@{run}").encode()})
        return {"network": {"name": self.network(sid, run, kind=kind, services=(*services, *beside))}, "env": {wire.ADDRESSES: wire.named(services)},
                "mount": {"source": {"secret": secret(handed, sid)}, "target": AT, "readonly": True}}

    def said(self, name: str) -> str:
        """Its last LAST lines, to be put behind a message; "" where there are none to be had."""
        with contextlib.suppress(Error):
            if lines := self.ask("workload.log", {"name": name, "tail": LAST}).rstrip():
                return f"; the last it said:\n{lines}"
        return ""

    def logs(self, sid: str) -> list[dict]:
        """SBX-60: of each of the session's containers that are there, as STK-11 has them, {"id", "container", "started", "log"}: the end of its log, in bytes, as it is now."""
        there = [c for c in self.ask("workload.list", {"labels": {SESSION: sid, HOME: self.home()}}) if c["labels"].get(KIND) in (RUN, EXECUTOR, PROCESS)]
        found = []
        for c in there:
            with contextlib.suppress(Error):  # it went meanwhile, and what is kept of it says it
                found.append({"id": c["id"], "container": c["name"], "started": c["started"], "log": self.ask("workload.log", {"name": c["id"]}).encode()[-LOG:]})
        return found

    def kept(self, sid: str, name: str) -> None:
        """SBX-60: the end of the log of the container `name`, its name or its ID, kept with the session, unless there is no such container. One that cannot be kept is said, and holds nothing back."""
        try:
            c = self.ask("workload.inspect", {"name": name})
        except Error as e:
            if e.kind == "not_found":
                return
            raise
        try:
            log = self.ask("workload.log", {"name": c["id"]}).encode()[-LOG:]
            self.service.sessions.keep_log(sid, {"id": c["id"], "container": c["name"], "started": c["started"], "log": log})
        except (Error, PortError) as e:
            self.service.log.warning(f"session {sid}: the log of its container {c['name']} cannot be kept: {e.message}; it goes with the container")

    def clear(self, sid: str) -> None:
        """Each tried, whatever becomes of the others; Error, once each was, where one is left. The executor's container ends by itself once its run's job has: it
        is given the time that what the job left has for it (JOB-11)."""
        self._leaves(container(EXECUTOR, sid))
        steps = [lambda n=container(kind, sid): (self.kept(sid, n), self.ask("workload.remove", {"name": n})) for kind in (RUN, EXECUTOR)]
        steps += [lambda k=kind: self.ask("secret.remove", {"name": secret(k, sid)}) for kind in (RUN, EXECUTOR, AGENT, SIBLING)]
        steps.append(lambda: [self.ask("network.remove", {"name": n["name"]}) for n in self.ask("network.list", {"labels": {SESSION: sid, HOME: self.home()}})])
        left = []
        for step in steps:
            try:
                step()
            except Error as e:
                left.append(e.message)
        if left:
            raise Error("failed", "; ".join(left))

    def _leaves(self, name: str) -> None:
        """Back once the container does not run, or LEAVES s are over; Error where this service stops first: the next one goes on with it."""
        until = time.monotonic() + LEAVES
        while time.monotonic() < until:
            try:
                if self.ask("workload.inspect", {"name": name})["state"] != "running":
                    return
            except Error:  # there is none, or nobody says: its removal does
                return
            if self.service.stopping.wait(LOOK):
                raise Error("failed", f"the service stops while {name} ends")

    # --- the networks ------------------------------------------------------------------------------------------------

    def network(self, sid: str, run: str, kind: str, outbound: bool = False, labels: dict | None = None, services=()) -> str:
        """The session's network of that kind; on it is each of `services` that runs, the web UI among them, under its name (NET-01, NET-02, NET-03)."""
        name = f"{sid}-{kind}"
        self.ask("network.create", {"name": name, "outbound": outbound,
                                    "labels": {**self.labels(sid, run), **(labels or {}), **({ON: ",".join(services)} if services else {})}})
        if services:
            self.connect({name: services}, self.services())  # after it is there: a service that starts from now on finds it (_started)
        return name

    def joined(self, network: str, name: str) -> None:
        """It is found there at its name. One that is on it already is let be."""
        if network not in self.ask("workload.inspect", {"name": name})["networks"]:
            self.ask("network.connect", {"network": network, "name": name})

    def services(self) -> list[dict]:
        """The services' containers that run, and the web UI's."""
        return [c for labels in (SERVICES, RELAYS) for c in self.ask("workload.list", {"labels": labels}) if c["state"] == "running" and c["labels"].get(SERVICE)]

    def connect(self, networks: dict, services: list[dict]) -> None:
        """Each of the services' containers on each of the networks ({name: the services that belong on it}) that it belongs on, side by side; Error
        where one is not."""
        failed = []

        def one(network: str, c: dict) -> None:
            try:
                self.ask("network.connect", {"network": network, "name": c["name"], "aliases": [c["labels"][SERVICE]]})
            except Error as e:
                try:
                    if network in self.ask("workload.inspect", {"name": c["name"]})["networks"]:  # by another's asking meanwhile
                        return
                except Error:
                    return  # it is gone: the one that comes in its place is connected as it starts
                failed.append(f"the {c['labels'][SERVICE]} container could not be put on the run's network: {e.message}")
        doing = [threading.Thread(target=one, args=(n, c), daemon=True) for c in services for n, on in networks.items()
                 if c["labels"][SERVICE] in on and n not in c["networks"]]
        for t in doing:
            t.start()
        for t in doing:
            t.join()
        if failed:
            raise Error("failed", failed[0])

    def with_services(self) -> dict:
        """The networks that services are on, {name: which}, of every session that is still wanted."""
        return {n["name"]: n["labels"][ON].split(",") for n in self.ask("network.list", {"labels": {HOME: self.home()}})
                if ON in n["labels"] and self.service.wanted(n["labels"].get(SESSION, ""))}

    # --- what becomes of them ------------------------------------------------------------------------------------------

    def follow(self) -> None:
        """Until the service stops."""
        threading.Thread(target=self._watched, args=("the services' containers", SERVICES, self._services_there, self._service_told), daemon=True,
                         name="services").start()
        threading.Thread(target=self._watched, args=("the relaying driver's container", RELAYS, self._relays_there, self._service_told), daemon=True, name=RELAY).start()
        self.reached.wait()  # NET-06: only once this service is on the runs' networks is anything missed for want of a connection
        self._watched("the runs' containers", {HOME: self.home()}, self._runs_there, self._run_told)

    def _watched(self, what: str, labels: dict, there, told) -> None:
        """The containers with these labels, all of them and then each thing that becomes of one; where the runtime goes meanwhile, or does not answer yet,
        asked again."""
        following = Repeated(self.service.log, f"following {what}")
        while not self.service.stopping.is_set():
            try:
                for event in self.ask("workload.watch", {"labels": labels}):
                    if self.service.stopping.is_set():
                        return
                    there(event) if isinstance(event, list) else told(event)
                    following.succeeded()
            except (Error, PortError) as e:
                following.failed(e.message, "it is asked again")
            except Exception as e:  # noqa: BLE001 - whatever it was: nobody else hears of what becomes of them
                following.failed(f"{type(e).__name__}: {e}", "it is asked again")
            self.service.stopping.wait(AGAIN)

    def _services_there(self, containers: list[dict]) -> None:
        """This service's own first, on the runs' networks once this is over; the others beside that."""
        services = [c for c in containers if c["state"] == "running" and c["labels"].get(SERVICE)]
        self.connect(self.with_services(), [c for c in services if c["labels"][SERVICE] == self.service.name])
        self.reached.set()
        for c in services:
            if c["labels"][SERVICE] != self.service.name:
                self._start_connecting(c)

    def _relays_there(self, containers: list[dict]) -> None:
        for c in containers:
            if c["state"] == "running" and c["labels"].get(SERVICE):
                self._start_connecting(c)

    def _service_told(self, event: dict) -> None:
        if "started" in event and event["started"]["labels"].get(SERVICE):
            self._start_connecting(event["started"])

    def _runs_there(self, containers: list[dict]) -> None:
        first, self.first = self.first, False
        self.service.found(containers, first)

    def _run_told(self, event: dict) -> None:
        if "ended" in event and event["ended"]["labels"].get(KIND) in (RUN, EXECUTOR):
            self.service.container_ended(event["ended"])

    def _start_connecting(self, c: dict) -> None:
        threading.Thread(target=self._started, args=(c,), daemon=True, name=f"connect {c['name']}").start()

    def _started(self, c: dict) -> None:
        failing = Repeated(self.service.log, f"putting the {c['labels'][SERVICE]} container on the runs' networks")
        while not self.service.stopping.is_set():
            try:
                now = self.ask("workload.inspect", {"name": c["name"]})
                if now["id"] == c["id"] and now["state"] == "running":
                    self.connect(self.with_services(), [now])
                failing.succeeded()
                return
            except Error as e:
                if e.kind == "not_found":
                    return
                failing.failed(e.message, "it is tried again")
            self.service.stopping.wait(AGAIN)
