"""Layer 3, the sandbox service, host side: an agent's command in a container of its own, made from that agent's image (SBX-57 to SBX-59; ARCHITECTURE.md › An
agent's sign-in): its sign-in and its sign-in check, which a job of the stack's executor asks for, since the agent's program is in no other image (STK-33).

    signing = Signing(service)                 the daemon (daemon.py): its `_ask` is the port's
    signing.events(agent, asked, gone)         a Command, whose events() the op `agent_command` streams
    signing.sweep()                            what a daemon before this one left of them, removed

The container has no mount, no token and nothing of the user's but what is asked for (SEC-132). Its own program, HOLDS, waits for its files, runs the command on its own input
and output, and stays until the login that the command left has been taken: that goes in and out over workload.exec, never by what the program prints, which the
runtime keeps as the container's log.
"""
from __future__ import annotations

import base64
import contextlib
import io
import os
import posixpath
import queue
import secrets
import shlex
import tarfile
import threading

from common.host import Repeated
from orchestration.host.runtime import PortError
from services.interface.wire import Error
from services.sandbox.host import sandbox

LABEL = "claude-sandbox.sign-in"  # a sign-in's container's and network's: of which HOME's service
USER = "node"  # the agent's image's own, not its entrypoint's
PLACE = "/tmp/claude-sandbox"  # in the container
AUTHORITIES = f"{PLACE}/authorities.pem"  # the certificate authorities that this service's container was handed (STK-16)
NAMING = ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE")  # the variables that name them
PROXIES = ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "NO_PROXY")  # what it may be handed of the environment file, in their lower-case names too
LOOK = 0.2  # seconds between two looks at whether who asked is still there
AGAIN = 1.0  # seconds between two tries to remove what is left
LIMIT = 4 << 20  # bytes of a login, in base64

HOLDS = f"""while [ ! -e {PLACE}/ready ]; do sleep 0.1; done
. {PLACE}/command
"$@"
echo $? >{PLACE}/status && mv {PLACE}/status {PLACE}/ended
while [ ! -e {PLACE}/taken ]; do sleep 0.1; done
exit "$(cat {PLACE}/ended)"
"""
PUT = f"""umask 077 && mkdir -p {PLACE} && cd {PLACE} && base64 -d | tar -xf - || exit 1
if [ -e login ]; then mkdir -p "$(dirname "$HOME/$1")" && mv login "$HOME/$1" || exit 1; fi
touch ready
"""
TAKE = f"""while [ ! -e {PLACE}/ended ]; do sleep 0.1; done
if [ -f "$HOME/$1" ]; then base64 <"$HOME/$1"; fi
"""


class Gone(Exception):
    """Who asked went."""


def _asked(command, env, login) -> tuple[list, dict, str, bytes | None]:
    """The op's args, checked: the command, its variables, the login file's place below the container's home, and what it holds."""
    if not command or not all(isinstance(w, str) and "\0" not in w for w in command):
        raise Error("bad_request", "agent_command: command is a list of words")
    if wrong := [n for n in env if n.upper() not in PROXIES]:
        raise Error("bad_request", f"agent_command: env: {wrong[0]!r} is no proxy's variable")
    if not all(isinstance(v, str) for v in env.values()):
        raise Error("bad_request", "agent_command: env is a map of names to texts")
    path, data = login.get("path"), login.get("data")
    if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/") or posixpath.normpath(path) != path or "\0" in path or path == ".":
        raise Error("bad_request", "agent_command: login: path is one below the container's home")
    try:
        return command, env, path, None if data is None else base64.b64decode(data, validate=True)
    except (ValueError, TypeError):
        raise Error("bad_request", "agent_command: login: data is base64") from None  # never repeated (SEC-132)


class Signing:
    def __init__(self, service):
        self.service = service
        self.mine: set[str] = set()  # the containers of this daemon's own

    def ask(self, op: str, args: dict, **how):
        return self.service._ask(op, args, **how)

    def labels(self) -> dict:
        return {LABEL: self.service.contained.home()}

    def command(self, agent: str, command: list, env: dict, login: dict, build: bool, gone) -> "Command":
        """Error where it cannot be, before anything is made: no image, and none to be built (SBX-59)."""
        asked = _asked(command, env, login)
        if not build and sandbox.of_agent(self.ask, agent) is None:
            raise Error("failed", f"there is no image of the agent {agent} yet: its first session, or its sign-in, builds one")
        return Command(self, agent, *asked, build, gone)

    def remove(self, name: str) -> None:
        """The container and its network gone, tried until they are; or this service stops, and the next one finds them."""
        failing = Repeated(self.service.log, f"removing {name}")
        while True:
            try:
                self.ask("workload.remove", {"name": name})
                self.ask("network.remove", {"name": network(name)})
                failing.succeeded()
                return
            except Error as e:
                failing.failed(e.message, "it is tried again")
            if self.service.stopping.wait(AGAIN):
                return

    def sweep(self) -> None:
        """SBX-57: each container and network of a sign-in that a daemon before this one left."""
        failing = Repeated(self.service.log, "looking for what is left of sign-ins")
        while not self.service.stopping.is_set():
            try:
                for name in {*(c["name"] for c in self.ask("workload.list", {"labels": self.labels()})),
                             *(container(n["name"]) for n in self.ask("network.list", {"labels": self.labels()}))} - self.mine:
                    self.remove(name)
                failing.succeeded()
                return
            except Error as e:
                failing.failed(e.message, "it is tried again")
            self.service.stopping.wait(AGAIN)


def network(name: str) -> str:
    return name.removeprefix("claude-sandbox-")


def container(name: str) -> str:
    return f"claude-sandbox-{name}"


class Command:
    """One command of an agent's in its container. events(), as the op `agent_command` streams them:

        {"build": base64}                   what the build of the agent's image prints, where there was none (SBX-58); an empty one says that it is there
        {"out": base64}                     what the command prints
        {"exit": status, "login"?: base64}  it has ended, with the login file as it left it: the last

    or Error; and of its client it takes {"in": base64} (heard())."""

    def __init__(self, signing: Signing, agent: str, command: list, env: dict, path: str, data: bytes | None, build: bool, gone):
        self.signing, self.agent, self.command, self.env, self.path, self.data, self.build = signing, agent, command, env, path, data, build
        self.went = gone
        self.over = threading.Event()  # no more is wanted of it
        self.name = container(f"sign-in-s{secrets.token_hex(6)}")  # the letter: Docker Compose gives a container of the stack's own `sign-in` a number
        self.events_: queue.Queue = queue.Queue(64)
        self.typed: queue.Queue = queue.Queue()

    def gone(self) -> bool:
        return self.over.is_set() or self.went()

    def ask(self, op: str, args: dict, **how):
        return self.signing.ask(op, args, **how)

    def heard(self, message) -> None:
        if isinstance(message, dict) and isinstance(message.get("in"), str):
            with contextlib.suppress(ValueError):
                self.typed.put(base64.b64decode(message["in"]))

    def events(self):
        threading.Thread(target=self._work, daemon=True, name=self.name).start()
        try:
            while not self.gone():
                try:
                    event = self.events_.get(timeout=LOOK)
                except queue.Empty:
                    continue
                if isinstance(event, Error):
                    raise event
                yield event
                if "exit" in event:
                    return
        finally:
            self.over.set()
            self.typed.put(None)

    def _put(self, event) -> None:
        while not self.gone():
            with contextlib.suppress(queue.Full):
                self.events_.put(event, timeout=LOOK)
                return
        raise Gone()

    def _work(self) -> None:
        try:
            last = self._done()
        except (Gone, sandbox.Gone):
            return
        except Error as e:
            last = e
        except Exception as e:  # noqa: BLE001 - whatever it was, who asked hears of it
            self.signing.service.log.debug("an agent's command failed", exc_info=True)  # LOG-06
            last = Error("failed", f"the agent's command: {type(e).__name__}")
        with contextlib.suppress(Gone):
            self._put(last)

    def _done(self) -> dict:
        def told(data: bytes) -> None:
            self._put({"build": base64.b64encode(data).decode()})
        image = sandbox.for_sign_in(self.ask, self.agent, told, self.gone) if self.build else sandbox.of_agent(self.ask, self.agent)
        if image is None:
            raise Error("failed", f"the image of the agent {self.agent} is gone")
        if self.gone():
            raise Gone()
        self.signing.mine.add(self.name)
        try:
            return self._run(image)
        finally:
            threading.Thread(target=self._removed, daemon=True, name=f"remove {self.name}").start()  # who waits for the answer does not wait for this

    def _removed(self) -> None:
        self.signing.remove(self.name)
        self.signing.mine.discard(self.name)

    def _run(self, image: str) -> dict:
        authorities = self._authorities()
        labels = self.signing.labels()
        self.ask("network.create", {"name": network(self.name), "outbound": True, "labels": labels})
        self.ask("workload.run", {"name": self.name, "image": image, "labels": labels, "command": "sh", "args": ["-c", HOLDS],
                                  "env": dict.fromkeys(NAMING, AUTHORITIES) if authorities else {}, "user": USER, "unprivileged": True, "reaper": True,
                                  "networks": [{"name": network(self.name)}], "host_services": True, "input": True})
        attachment = self.ask("workload.attach", {"name": self.name, "start": {}})
        ended: dict = {}
        reading = threading.Thread(target=self._read, args=(attachment, ended), daemon=True, name=f"read {self.name}")
        typing = threading.Thread(target=self._type, args=(attachment,), daemon=True, name=f"type {self.name}")
        try:
            reading.start()
            typing.start()
            self._exec(PUT, input=base64.b64encode(self._files(authorities)).decode())
            login = self._exec(TAKE)
            self._exec(f"touch {PLACE}/taken")
            reading.join()  # all it printed has been told, and how it ended
        finally:
            attachment.close()
        if "exit" not in ended:
            raise ended.get("error") or Error("failed", "the agent's command went before it ended")
        return {"exit": ended["exit"], **({"login": "".join(login.split())} if login.strip() else {})}

    @staticmethod
    def _authorities() -> bytes | None:
        """Those of the image this service runs from (STK-16); None in a process that is in no container of it (a test's)."""
        file = os.environ.get("SSL_CERT_FILE")
        try:
            with open(file or "", "rb") as f:
                return f.read()
        except OSError:
            return None

    def _files(self, authorities: bytes | None) -> bytes:
        """A tar of what the container is handed: the command with its variables, for HOLDS to read, so that neither is on a command line or in the container's definition,
        which has a proxy's password else (INST-95); the authorities; the login."""
        command = "".join(f"export {name}={shlex.quote(value)}\n" for name, value in self.env.items()) + f"set -- {shlex.join(self.command)}\n"
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            for name, data in (("command", command.encode()), (os.path.basename(AUTHORITIES), authorities), ("login", self.data)):
                if data is not None:
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), 0o600
                    tar.addfile(info, io.BytesIO(data))
        return out.getvalue()

    def _exec(self, script: str, **more) -> str:
        """What the script prints in the container, as its user."""
        try:
            done = self.ask("workload.exec", {"name": self.name, "command": ["sh", "-c", script, "sh", self.path], "user": USER, **more}, limit=LIMIT, gone=self.gone)
        except Error:
            if self.gone():
                raise Gone() from None
            raise
        if done["exit"]:
            raise Error("failed", f"the agent's container did not do what it is for (exit status {done['exit']}): {done['stderr'].strip()[-300:]}")
        return done["stdout"]

    def _read(self, attachment, ended: dict) -> None:
        try:
            for event in attachment:
                if "exit" in event:
                    ended["exit"] = event["exit"]
                    return
                for data in event.values():
                    self._put({"out": base64.b64encode(data).decode()})
        except Gone:
            pass
        except PortError as e:
            ended["error"] = Error(e.kind, e.message)

    def _type(self, attachment) -> None:
        while (data := self.typed.get()) is not None:
            try:
                attachment.send({"in": data})
            except PortError:
                return  # it has ended
