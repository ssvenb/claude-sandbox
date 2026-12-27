"""What install.sh does of the services' stack, and in which order (REQUIREMENTS.md › Services › The services' containers: STK-05, STK-06, STK-09, STK-12, STK-13, STK-15, STK-17, STK-19, STK-20, STK-21, STK-23, STK-25, STK-26; ›
Service daemons: SVC-04, SVC-05; › Image build: INST-135; › Jobs: JOB-03), for parts 4.3a and 4.3b2 of stage 4, over a host of stand-ins (installers.py) whose Docker broker and services are
stack_stub.py's: every request the broker had is known there, so what is done before it stops is too. The same on a real Docker: test_stack.py, and the update that ends the sessions, from real earlier versions: test_stack_update.py."""
import json
import os
import re
import shutil
import socket
import threading
import time

import pytest

from support.harness import REPO

from acceptance.installers import EXECUTOR_UNIT, calls, drivers, tree
from acceptance.services import SANDBOX_UNIT, where_to_look
from acceptance.stack_stub import ADOPTS, IN_THE_STACK, Service, template_version

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
OLD_UNITS = [f"claude-sandbox-{n}.service" for n in IN_THE_STACK]  # an earlier version's (STK-12), the sandbox service's among them
CHANGES = ("image.build", "image.remove", "stack.up", "stack.restart")
STATE, WORKSPACES, DATA = ".local/state/claude-sandbox", ".agent-workspaces", ".local/share/claude-sandbox"


@pytest.fixture
def user(host):
    """The host with a user session of systemd, a broker and a stack; `.root` a checkout whose src/ and plugins/ are its own; `.go(**env)` install.sh run there."""
    host.session()
    host.root_ = drivers(host)
    for name in ("src", "agents", "plugins", "Dockerfile", ".dockerignore"):
        (host.root_ / name).unlink()
    ignore = shutil.ignore_patterns("tests", "__pycache__", "node_modules", "web")
    shutil.copytree(REPO / "src", host.root_ / "src", ignore=ignore)
    for name in ("agents", "plugins"):
        shutil.copytree(REPO / name, host.root_ / name, ignore=ignore)
    for name in ("Dockerfile", ".dockerignore"):
        shutil.copy2(REPO / name, host.root_ / name)
    host.stack.template = template_version(host.root_) or 1

    def go(**env):
        host.stack.asked.clear()
        host.stack.built.clear()
        return host.install(root=host.root_, env=env)
    host.go = go
    return host


def built(user) -> dict:
    """The one image the last install.sh had the broker build."""
    found = user.stack.built
    assert len(found) == 1 and found[0]["args"]["tag"].partition(":")[0] == "claude-sandbox-host", f"STK-05: install.sh had {len(found)} images built: {[b['args'] for b in found]}"
    return found[0]


def ok(done):
    assert done.returncode == 0, f"exit status {done.returncode}\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    return done


def stops(done, *named) -> str:
    """install.sh stopped with exit status 1 and one message that names all of `named`."""
    assert done.returncode == 1, f"exit status {done.returncode}, not 1\n{done.stdout[-1500:]}{done.stderr[-2500:]}"
    _, mark, said = done.stderr.rpartition("❌ install.sh: ")
    assert mark and all(n in said for n in named), f"no message naming {named}:\n{done.stderr[-2500:]}"
    return said


# --- STK-05, STK-06, STK-12: the order ----------------------------------------------------------------------------------------------------------------

def test_STK_06_STK_05_install_sh_builds_the_host_image_then_brings_the_stack_up(user):
    """STK-05, STK-06: with no host image yet: the broker is asked for one build, of `claude-sandbox-host`, from a context whose recipe is its Dockerfile, and then for `stack.up`, with nothing of the
    caller's in it (SEC-108), the stack's volume having its content; what the services keep is in that, so in the home install.sh makes the service key and the two tokens and nothing else of it (STK-21). No image of the agent's is built or removed."""
    ok(user.go())
    asked = [a for a in user.stack.asked if a["op"] in CHANGES]
    assert [a["op"] for a in asked] == ["image.build", "stack.up"], f"STK-06: {[a['op'] for a in asked]}"
    assert asked[0]["args"]["tag"].partition(":")[0] == "claude-sandbox-host" and asked[1]["args"] == {}, asked
    context = built(user)["context"]
    assert "Dockerfile" in context, context[:20]
    there = sorted(p.name for p in (user.home / STATE).rglob("*"))
    assert there == ["driver.token", "executor.token", "service.key"] and not (user.home / WORKSPACES).exists() and not (user.home / DATA).exists(), f"STK-21: made in the home: {there}"


def test_STK_05_the_image_is_built_from_the_checkout_less_what_no_image_is_to_have(user):
    """STK-05, STK-16: the build context has the checkout's code, the environment's lock and the host's certificates; nothing of .git, no tests of a plugin's, no file of variables, no private key, though they lie in the checkout."""
    (user.root_ / ".git").mkdir()
    (user.root_ / ".git/config").write_text("of-the-repository")
    for name in (".env", "plugins/github/.env.local", "plugins/github/app.private-key.pem"):
        (user.root_ / name).write_text("SECRET=of-the-user")
    (user.root_ / "plugins/github/tests").mkdir()
    (user.root_ / "plugins/github/tests/test_x.py").write_text("SECRET")
    ok(user.go())
    texts = {n: t for n, t in built(user)["files"].items() if t is not None}
    assert [n for n in texts if n.endswith("src/services/agent/host/daemon.py")] and [n for n in texts if n.endswith("uv.lock")], f"STK-05: {sorted(texts)[:20]}"
    assert not [n for n, t in texts.items() if b"of-the-user" in t or b"of-the-repository" in t or n.endswith("tests/test_x.py")], "STK-05: a secret, .git or the tests are in the context"
    [store] = [p for p in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem") if os.path.isfile(p)][:1]
    with open(store, "rb") as f:
        assert f.read() in texts.values(), f"STK-16: the host's certificates, {store}, are not in the context"


def test_STK_05_an_image_of_the_same_inputs_is_kept_and_one_of_others_is_not(user):
    """STK-05, STK-06, INST-25: run again with nothing changed: no build, though the files are newer; a file of the code, a plugin's `hostPackages` or the environment's lock changed: one build each time; a file the image has nothing of
    (a test, the web UI) changed: none. Each run brings the stack up: only root's program knows what of it is to be made anew."""
    ok(user.go())
    assert len(user.stack.built) == 1
    for f in (user.root_ / "src").rglob("*.py"):
        os.utime(f)
    ok(user.go())
    assert user.stack.built == [] and user.stack.ops("stack.up") == ["stack.up"], f"STK-05: built again though nothing changed: {user.stack.ops()}"
    lock = user.root_ / "uv.lock"
    text = lock.read_text()
    lock.unlink()  # a link to the repository's: a copy, for the last step to change
    lock.write_text(text)
    manifest = user.root_ / "plugins/vpn/plugin.json"

    def package():
        found = json.loads(manifest.read_text())
        manifest.write_text(json.dumps({**found, "hostPackages": [*found.get("hostPackages", []), "hello"]}))
    for what, change in (("a service's code", lambda: (user.root_ / "src/services/agent/host/daemon.py").open("a").write("\n# changed\n")),
                         ("a plugin's hostPackages", package), ("the environment's lock", lambda: lock.write_text(text + "\n# changed\n"))):
        change()
        ok(user.go())
        assert len(user.stack.built) == 1, f"STK-05: {what} changed, and {len(user.stack.built)} images were built"
    for name in ("src/services/tests/unit/test_new.py", "plugins/vpn/tests/unit/test_new.py", "web/new.ts"):
        (user.root_ / name).parent.mkdir(parents=True, exist_ok=True)
        (user.root_ / name).write_text("x")
    ok(user.go())
    assert user.stack.built == [], "STK-05: built again for a file it has nothing of"


def test_STK_05_every_manifests_host_packages_are_named_in_the_images_recipe(user):
    """STK-05: each Debian package a plugin's or an agent's manifest names in `hostPackages` is installed by the image's recipe: openssh-client (gcp-vm), openconnect (vpn), openssl (ca-certs), and one of an agent's."""
    declared = {}
    for file in [*sorted(user.root_.glob("plugins/*/plugin.json")), *sorted(user.root_.glob("agents/*/agent.json"))]:
        declared[file.parent.name] = json.loads(file.read_text()).get("hostPackages", [])
    assert "openssh-client" in declared["gcp-vm"] and "openconnect" in declared["vpn"] and "openssl" in declared["ca-certs"], f"STK-05: {declared}"
    agent = user.root_ / "agents/deepseek/agent.json"
    agent.write_text(json.dumps({**json.loads(agent.read_text()), "hostPackages": ["package-of-an-agent"]}))
    ok(user.go())
    image = built(user)
    recipe = image["files"]["Dockerfile"].decode() + json.dumps(image["args"].get("build_args", {}))
    missing = [p for ps in [*declared.values(), ["package-of-an-agent"]] for p in ps if p not in recipe]
    assert not missing, f"STK-05: the recipe installs no {missing}"


def test_STK_12_JOB_03_an_earlier_versions_units_are_removed_before_the_stack_comes_up(user):
    """STK-12, JOB-03, STK-01: the seven services' user units of an earlier version, none of which has a session that runs, are stopped, disabled and removed, before `stack.up`, since they have the ports; the services' directories stay as they are; no service's unit is registered or started, and the user's
    executor's is; of sessions nothing is said."""
    units = with_units(user)
    kept = user.home / STATE / "agent/homes"
    kept.mkdir(parents=True)
    for folder in (kept.parent, kept.parent.parent):
        folder.chmod(0o700)
    (kept / "file").write_text("kept")
    there = []
    answer = user.stack._answer
    user.stack._answer = lambda op, *a: (there.append([u for u in OLD_UNITS if (units / u).exists()]) if op == "stack.up" else None) or answer(op, *a)
    done = ok(user.go())
    assert there == [[]], f"STK-12: as the stack was brought up, these were there still: {there}"
    assert not [p for p in units.rglob("*") if p.name in OLD_UNITS], "STK-12: a unit's file or link is left"
    for unit in OLD_UNITS:
        ended = [c for c in calls(done, "systemctl --user disable", "systemctl --user stop") if unit in c]
        assert [c for c in ended if "stop" in c or "--now" in c] and [c for c in ended if "disable" in c], f"STK-12: {unit}: {ended}"
        assert not [c for c in calls(done, "systemctl --user enable", "systemctl --user restart", "systemctl --user start") if unit in c], f"STK-01: {unit} was registered or started"
    assert (kept / "file").read_text() == "kept"
    assert (units / EXECUTOR_UNIT).is_file() and f"systemctl --user enable --now {EXECUTOR_UNIT}" in done.log, f"JOB-03: {EXECUTOR_UNIT} is not registered: {calls(done, 'systemctl --user enable')}"
    assert "/workspace" not in done.stdout + done.stderr, "STK-20: it speaks of sessions it ends, and there is none"


# --- STK-19, STK-20, STK-12: the sessions of before ------------------------------------------------------------------------------------------------------------

def with_units(user, *names: str):
    """The user units of an earlier version, there: of the services named, else of each; their folder."""
    units = user.user_units()
    units.mkdir(parents=True, exist_ok=True)
    for unit in names or OLD_UNITS:
        (units / unit).write_text("[Service]\nExecStart=/of/an/earlier/version\n")
    return units


class OfBefore:
    """The sandbox service of before part 4.3b2, played: it answers `list` and `stop` as it does, in version 2 of the wire at its address, or, as one of before stage 3 (`version=1`), a request of version 1 a connection, without a token, on `sessions/daemon.sock`, with nobody at its address until the stack is
    brought up. `live`: how many sessions run beside one that has ended. A session that is told to stop ends `takes` seconds later (None: never), and the record of its run goes half as long after that, as its hooks have run. `.log` what happened, in its order: ("stop", id), ("over", run) and what the broker and
    systemctl were asked by then."""

    def __init__(self, user, version: int, live: int = 2, takes: float | None = 1.0):
        self.user, self.takes, self.log, self.lock = user, takes, [], threading.Lock()
        self.sessions = {f"{n:08x}": {"id": f"{n:08x}", "ui": "chat", "run_id": f"{n:06x}", "key": f"widget/{n:06x}", "meta": {"project": f"widget-{n}", "kind": "run", "role": "", "branch": ""}, "started": 1.0, "exit": 0 if n == 0 else None, "status": "idle",
                                          "ready": True, "title": f"the title of {n}", "tool": None, "said": "", "cost": None, "context": None, "waiting": 0, "todos": [], "info": {}, "lost": False, "events": 1} for n in range(live + 1)}
        self.folder = user.home / STATE / "sessions"
        self.folder.mkdir(parents=True)
        (user.home / STATE).chmod(0o700), self.folder.chmod(0o700)
        for s in self.sessions.values():
            if s["exit"] is None:
                self.record(s).mkdir(parents=True)
                (self.record(s) / "run.json").write_text(json.dumps({"id": self.record(s).name, "args": {"env": {}}}))
        user.stack.answering.pop("sandbox").__exit__()
        self.threads, answer = [], user.stack._answer
        service = Service(user.home, "sandbox", {"hello": OP, "ping": OP, "list": OP, "stop": {**OP, "args": {"id": {"type": "string", "required": True}}}, "remove": {**OP, "args": {"id": {"type": "string", "required": True}}}}, answer=self.answer)
        if version == 2:
            user.stack.answering["sandbox"] = service.__enter__()
        else:
            self.server = socket.socket(socket.AF_UNIX)
            self.server.bind(str(self.folder / "daemon.sock"))
            self.server.listen(8)
            threading.Thread(target=self.version_1, daemon=True).start()

        def answered(op, *a):
            if op in CHANGES:
                self.note(op, "")
                if op == "stack.up" and "sandbox" not in user.stack.answering:
                    user.stack.answering["sandbox"] = service.__enter__()  # the new one, in its container
            return answer(op, *a)
        user.stack._answer = answered

    def record(self, s: dict):
        return self.folder / "runs" / f"{s['run_id']}-1a2b3c4d"

    def note(self, what: str, of: str) -> None:
        """What happened, and which units of the services' had been ended by then."""
        with self.lock:
            asked = [ln for ln in self.user.logfile.read_text().splitlines() if ln.startswith("systemctl --user") and {"stop", "disable", "--now", "kill"} & set(ln.split()) and any(u in ln for u in OLD_UNITS) and "enable" not in ln.split()]
            self.log.append((what, of, asked))

    def answer(self, request: dict):
        op, args = request.get("op"), request.get("args") or {}
        if op == "list":
            return {"ok": list(self.sessions.values())}
        if op == "stop":
            self.note("stop", args["id"])
            if self.takes is not None:
                self.threads.append(threading.Thread(target=self.ends, args=(self.sessions[args["id"]],), daemon=True))
                self.threads[-1].start()
            return {"ok": {}}
        return {"ok": None}

    def ends(self, s: dict) -> None:
        time.sleep(self.takes)
        s["exit"] = 0
        time.sleep(self.takes / 2)
        self.note("over", s["id"])
        (self.record(s) / "run.json").unlink()

    def version_1(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn, conn.makefile("rwb") as f:
                for line in f:
                    request = json.loads(line)
                    said = {"ok": {"service": "claude-sandbox-sandbox.service", "v": 1, "ops": {}}} if request["op"] == "hello" else self.answer(request) if request.get("v") == 1 and "token" not in request else \
                        {"error": {"kind": "bad_request", "message": "of another version"}}
                    f.write(json.dumps(said).encode() + b"\n")
                    f.flush()

    def did(self, what: str) -> list[int]:
        return [i for i, (w, _, _) in enumerate(self.log) if w == what]


OP = {"args": {}, "stream": False, "callers": ["driver"]}


@pytest.fixture
def before(host, short_tmp, request):
    """The host `user` has, its HOME's path short, as a user's is: a socket's address has room for 107 bytes."""
    host.home = short_tmp / "home"
    host.home.mkdir()
    return request.getfixturevalue("user")


@pytest.mark.parametrize("version", [2, 1], ids=["version 2 of the wire", "version 1, before stage 3"])
def test_STK_19_STK_20_STK_12_the_sessions_of_before_are_stopped_all_at_once_before_a_service_ends(before, version):
    """STK-19, STK-20, STK-12: two sessions run on the sandbox service of before, a third has ended: once the host image is built install.sh has it stop the two, both before the first has ended, and none twice; not before each has ended and its run's record is gone does it stop a service's unit or bring the stack up;
    it asks nothing. It prints one line that says that two sessions end and that what is not pushed from /workspace is lost, and after it each of the two by its id, project and title, and that it can be resumed; of the ended one nothing."""
    units, old = with_units(before), OfBefore(before, version)
    done = ok(before.go())
    order = [(what, of) for what, of, _ in old.log]
    assert sorted(of for what, of in order if what == "stop") == ["00000001", "00000002"], f"STK-19: told to stop were {order}"
    assert order[0][0] == "image.build" and max(old.did("stop")) < min(old.did("over")), f"STK-19: not once the image is built, or not all at once: {order}"
    assert len(old.did("over")) == 2 and max(old.did("over")) < min(old.did("stack.up")), f"STK-19: the stack was brought up while a run was ending: {order}"
    ended = {(what, of): asked for what, of, asked in old.log if what in ("stop", "over") and asked}
    assert not ended, f"STK-12, STK-19: a service's unit was ended while a session's hooks may ask it: {ended}"
    assert not [u for u in OLD_UNITS if (units / u).exists()], "STK-12: a unit of before is there still"
    lines = done.stdout.splitlines()
    [said] = [i for i, line in enumerate(lines) if "/workspace" in line] or [None]
    assert said is not None and re.search(r"\b2\b", lines[said]) and "lost" in lines[said], f"STK-20: {done.stdout[-2500:]}"
    for n in (1, 2):
        named = [i for i, line in enumerate(lines) if all(word in line for word in (f"0000000{n}", f"widget-{n}", f"the title of {n}"))]
        assert named and named[0] > said, f"STK-20: the session {n} is not named after that by its id, project and title:\n{done.stdout[-2500:]}"
    assert "resume" in done.stdout[done.stdout.index("/workspace"):] and "the title of 0" not in done.stdout, f"STK-20: {done.stdout[-2500:]}"


def test_STK_19_a_session_that_does_not_end_is_waited_for_120_s_and_no_longer(before):
    """STK-19: one session never ends: install.sh goes on 120 s after it asked: the units of before are ended and the stack is brought up, by whose sandbox service the rest is done (SBX-49); exit status 0."""
    units, old = with_units(before), OfBefore(before, 2, live=1, takes=None)
    asked, answer = [], old.answer
    before.stack.answering["sandbox"].reply = lambda r: (asked.append(time.monotonic()) if r.get("op") == "stop" else None) or answer(r)
    up, stack = [], before.stack._answer
    before.stack._answer = lambda op, *a: (up.append(time.monotonic()) if op == "stack.up" else None) or stack(op, *a)
    ok(before.go())
    assert asked and up, f"STK-19: told to stop: {len(asked)}, brought up: {len(up)}"
    assert up[0] - asked[0] >= 115, f"STK-19: it waited {up[0] - asked[0]:.0f} s"
    assert not [u for u in OLD_UNITS if (units / u).exists()], "STK-12: a unit of before is there still"


def test_STK_19_an_old_service_that_does_not_answer_holds_nothing_up(before):
    """STK-19 ("and that service answers"), STK-12: the sandbox service's unit of before is there, and nothing answers, at its address or on its socket: install.sh ends the units and brings the stack up, whose sandbox service ends what is left (SBX-49); exit status 0."""
    units = with_units(before)
    old = OfBefore(before, 1)
    old.server.close()
    (old.folder / "daemon.sock").unlink()
    ok(before.go())
    assert not old.did("stop") and old.did("stack.up") and not [u for u in OLD_UNITS if (units / u).exists()], old.log


def test_STK_19_an_install_after_the_update_ends_no_session(before):
    """STK-19, STK-12 ("when install.sh is to remove the sandbox service's systemd user unit"), SVC-38: no unit of the sandbox service's is there: the service that answers is the stack's: install.sh, with a new image to build, stops no session and speaks of none."""
    old = OfBefore(before, 2)
    done = ok(before.go())
    assert old.did("image.build") and old.did("stack.up") and not old.did("stop"), f"STK-19: an update ended sessions: {old.log}"
    assert "/workspace" not in done.stdout, done.stdout[-1500:]


def held(home, size: int = 12_000_000) -> None:
    """What an earlier version kept in the three directories, `size` bytes of it, in each a third."""
    for at in (f"{STATE}/agent/homes/claude/0a1b2c", f"{WORKSPACES}/widget-20261201-0a1b2c", f"{DATA}/data/widget"):
        (home / at).mkdir(parents=True, exist_ok=True)
        (home / at / "file").write_bytes(os.urandom(size // 3))
    for folder in (home / STATE, home / WORKSPACES, home / DATA):
        folder.chmod(0o700)


def too_little(user) -> None:
    held(user.home)
    user.stack.volume.update(complete=False, free=3_000_000)


STOPS = {"too little free space for the stack's volume": too_little, "no Docker broker": lambda u: u.stack.env.update(CLAUDE_SANDBOX_BROKER=str(u.tmp / "none.sock")), "no compose file": lambda u: setattr(u.stack, "template", None),
         "a compose file of before": lambda u: setattr(u.stack, "template", u.stack.template - 1), "an older engine": lambda u: setattr(u.stack, "engine", "27.5.1"),
         "a build that fails": lambda u: u.stack.fails.update({"image.build": {"exit": 1}}), "no lingering": lambda u: u.linger("no")}


@pytest.mark.parametrize("why", STOPS)
def test_STK_19_an_install_that_stops_before_the_image_is_built_ends_no_session(before, why):
    """STK-19 ("once the host image is built"), STK-09 ("before it ends a session"), STK-15, STK-05, STK-25, SVC-04: install.sh stops, for each reason it may have before there is a new image: exit status 1, no session was told to stop, and the sandbox service's unit of before is as it was."""
    units, old = with_units(before), OfBefore(before, 2)
    STOPS[why](before)
    done = before.go()
    assert done.returncode == 1, f"the check itself: with {why}: exit status {done.returncode}\n{done.stderr[-1500:]}"
    assert not old.did("stop"), f"STK-19: with {why} the sessions were ended for nothing: {old.log}"
    assert (units / SANDBOX_UNIT).exists() and not [c for c in calls(done, "systemctl --user stop", "systemctl --user disable") if SANDBOX_UNIT in c], f"STK-12: with {why} the unit was ended"


# --- STK-23, STK-25, STK-26: the stack's volume ----------------------------------------------------------------------------------------------------------------

UNITS = {"": 1, "b": 1, "bytes": 1, "byte": 1, **{f"{p}{b}": of ** n for n, p in enumerate("kmgt", 1) for b, of in (("", 1024), ("b", 1000), ("ib", 1024))}}


def sizes(text: str) -> list[float]:
    """The sizes a text names, in bytes: a number with a unit."""
    return [float(n.replace(",", "")) * UNITS[unit.lower()] for n, unit in re.findall(r"(?<![\w./-])(\d[\d,]*(?:\.\d+)?)\s?(bytes?|[KMGTkmgt]i?B?|B)\b", text)]


def about(size: float, text: str) -> bool:
    """Whether the text names that size: rounded, by whichever unit."""
    return any(abs(one - size) <= size * 0.12 for one in sizes(text))


def test_STK_25_too_little_free_space_stops_it_naming_both_sizes_before_the_stack_or_a_unit_changes(user):
    """STK-25: the stack's volume has not its content yet, the home holds 12 MB and 3 MB are free where Docker keeps its volumes: exit status 1 and a message that names both sizes; the units of before are as they were and no `stack.up` was asked for, nor anything of the home changed. With enough free, or with the content there already,
    however little is free, it goes on."""
    too_little(user)
    units = with_units(user)
    before = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    done = user.go()
    said = stops(done)
    assert about(12_000_000, said) and about(3_000_000, said), f"STK-25: it names {sizes(said)}, and there are 12 MB, and 3 MB free:\n{said}"
    assert "stack.up" not in user.stack.ops() and "stack.restart" not in user.stack.ops(), f"STK-25: {user.stack.ops()}"
    assert all((units / u).exists() for u in OLD_UNITS) and not [c for c in calls(done, "systemctl --user stop", "systemctl --user disable") if any(u in c for u in OLD_UNITS)], "STK-25: a unit was ended"
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == before, "STK-25: something in the home is another"
    user.stack.volume["free"] = 50_000_000
    ok(user.go())
    user.stack.volume.update(complete=True, free=1000)
    ok(user.go())


def test_STK_23_install_sh_has_the_home_copied_while_the_volume_has_not_its_content_and_never_after(user):
    """STK-23, STK-12 (ARCHITECTURE.md, The stack's options: `adopt`): the volume has not its content yet: install.sh asks for `stack.up` with `adopt`, once, with the units of before gone by then; run again, the volume complete, it asks for `stack.up` and does not say so. It copies nothing itself: what the home holds is as it was."""
    held(user.home, 3000)
    units, there, answer = with_units(user), [], user.stack._answer
    user.stack.volume["complete"] = False
    before = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    user.stack._answer = lambda op, *a: (there.append([u for u in OLD_UNITS if (units / u).exists()]) if op == "stack.up" else None) or answer(op, *a)
    ok(user.go())
    ups = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(ups) == 1 and ups[0] in ADOPTS and there == [[]], f"STK-23: asked for were {ups}, with these units there: {there}"
    ok(user.go())
    ups = [a["args"] for a in user.stack.asked if a["op"] == "stack.up"]
    assert len(ups) == 1 and "adopt" not in json.dumps(ups).replace("false", ""), f"STK-23: with the content there it asked for {ups}"
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == before, "STK-24, STK-26: something in the home is another"


def test_STK_24_a_copy_that_fails_is_what_install_sh_stops_with(user):
    """STK-24: the broker answers `stack.up` with why the copy failed: install.sh stops with that and exit status 1, and the home is as it was; it says of nothing that it may be removed."""
    held(user.home, 3000)
    user.stack.volume["complete"] = False
    before = tree(user.home / WORKSPACES) | tree(user.home / DATA)
    user.stack.fails["stack.up"] = {"error": "the copy ended early: of-the-test"}
    done = user.go()
    stops(done, "of-the-test")
    assert tree(user.home / WORKSPACES) | tree(user.home / DATA) == before and "rm -rf" not in done.stdout + done.stderr, f"STK-24, STK-26: {done.stdout[-1500:]}"


def test_STK_26_the_old_directories_are_named_with_their_size_and_how_to_remove_them_for_as_long_as_they_are_there(user):
    """STK-26: the content copied, install.sh prints one line with the paths of the three directories, their size and `sudo rm -rf` with each path, in that run and the next, and leaves all in them as it is, the service key and the tokens, which the processes of the host go by until step 5.11, among it; with two of the three gone, those are not
    named."""
    ok(user.go())
    held(user.home)
    user.stack.volume["complete"] = False
    before = tree(user.home / STATE) | tree(user.home / WORKSPACES) | tree(user.home / DATA)
    for when in ("the run that copied", "the next"):
        done = ok(user.go())
        lines = [line for line in (done.stdout + done.stderr).splitlines() if "sudo rm -rf" in line]
        assert len(lines) == 1, f"STK-26: {when}: not one line with the command: {lines}"
        command = lines[0].partition("sudo rm -rf")[2]
        assert all(str(user.home / at) in command for at in (STATE, WORKSPACES, DATA)), f"STK-26: {when}: the command does not name each: {lines[0]}"
        assert about(12_000_000, lines[0]), f"STK-26: {when}: they hold 12 MB: {lines[0]}"
        assert tree(user.home / STATE) | tree(user.home / WORKSPACES) | tree(user.home / DATA) == before, f"STK-26: {when} changed something in them"
    shutil.rmtree(user.home / WORKSPACES), shutil.rmtree(user.home / DATA)
    [line] = [line for line in ok(user.go()).stdout.splitlines() if "sudo rm -rf" in line] or [""]
    assert str(user.home / STATE) in line and str(user.home / WORKSPACES) not in line and str(user.home / DATA) not in line, f"STK-26: named is what is gone: {line!r}"


def test_STK_13_INST_135_earlier_host_images_go_but_one_that_is_used_and_no_other_image(user):
    """STK-13, INST-135: after a new host image is built, each earlier one of the user's that no container uses is removed; one a container of the user's uses stays, and so do the agents' images and one built by hand."""
    user.stack.image(None, **{"claude-sandbox.inputs": "hand"})  # an old one of the run's, untagged
    agents = user.stack.image("claude-agent:claude-1", **{"claude-sandbox.inputs": "1"})
    ok(user.go())
    first = next(i["id"] for i in user.stack.images if "claude-sandbox-host:latest" in i["tags"])
    others = {i["id"] for i in user.stack.images} - {first}
    source = user.root_ / "src/services/agent/host/daemon.py"
    source.write_text(source.read_text() + "\n# one\n")
    ok(user.go())
    second = next(i["id"] for i in user.stack.images if "claude-sandbox-host:latest" in i["tags"])
    there = {i["id"] for i in user.stack.images}
    assert second != first and first not in there, "STK-13: the image of before is there still"
    assert others <= there and agents in there, "INST-135: install.sh removed an image that is no host image"
    user.stack.containers.append({"id": "c1", "name": "x", "image": second})
    source.write_text(source.read_text() + "\n# two\n")
    ok(user.go())
    assert second in {i["id"] for i in user.stack.images}, "STK-13: an image a container uses was removed"


# --- what stops it: STK-09, STK-15, STK-17, STK-06, SVC-04, SVC-05 -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("how", ["no-broker", "no-compose-file", "an-older-template", "a-newer-template"])
def test_STK_09_without_a_broker_or_a_compose_file_of_this_checkouts_it_stops_with_the_command_to_run(user, how):
    """STK-09: no Docker broker, no compose file, or one whose template has another version than this checkout's: exit status 1, a message with `sudo DIR/install-host.sh --user NAME`, before an image is built or the stack changed, and
    before the units of an earlier version, whose services still serve, are touched."""
    units = user.user_units()
    units.mkdir(parents=True)
    (units / OLD_UNITS[0]).write_text("[Service]\n")
    if how == "no-broker":
        user.stack.env["CLAUDE_SANDBOX_BROKER"] = str(user.tmp / "none.sock")
    else:
        user.stack.template = {"no-compose-file": None, "an-older-template": user.stack.template - 1, "a-newer-template": user.stack.template + 1}[how]
    done = user.go()
    stops(done, f"sudo {user.root_}/install-host.sh --user ")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-09: {user.stack.ops()}"
    assert (units / OLD_UNITS[0]).exists() and not [c for c in calls(done, "systemctl --user") if OLD_UNITS[0] in c], "STK-09: a service of before was ended"


@pytest.mark.parametrize("version", ["27.5.1", "20.10.24"])
def test_STK_15_an_older_engine_stops_it_naming_both_versions_before_anything_is_built(user, version):
    """STK-15: Docker's version as the broker says it is older than 28.0: exit status 1, naming it and the one needed; nothing built, the stack as it was."""
    user.stack.engine = version
    stops(user.go(), version, "28.0")
    assert not [op for op in user.stack.ops() if op in CHANGES], f"STK-15: {user.stack.ops()}"


def test_STK_17_what_the_broker_says_of_a_taken_port_is_what_install_sh_stops_with(user):
    """STK-17: `stack.up` fails, naming a port and its service: install.sh stops with that message and exit status 1."""
    user.stack.fails["stack.up"] = {"error": "port 17813 of 127.0.0.1, the plugin-data service's, is taken by another program"}
    stops(user.go(), "17813", "plugin-data")


def test_STK_05_a_build_that_fails_stops_it_and_leaves_the_stack(user):
    """STK-05, STK-06: the host image's build ends with another status than 0: exit status 1, and `stack.up` is not asked for: the services run on with the image of before."""
    user.stack.fails["image.build"] = {"exit": 1}
    stops(user.go())
    assert "stack.up" not in user.stack.ops()


def test_STK_06_SVC_08_services_that_do_not_answer_within_60_s_are_each_named(user):
    """STK-06: the stack is up, and two services answer no `ping`: after 60 s install.sh stops with exit status 1 and a message that names both, with the commands that say more of each, and no other service."""
    for name in ("poll", "plugin-data"):
        user.stack.silent(name)
    began = time.monotonic()
    said = stops(user.go(), *where_to_look("poll"), *where_to_look("plugin-data"))
    took = time.monotonic() - began
    assert "claude-sandbox-agent" not in said and "claude-sandbox-credentials" not in said, f"STK-06: {said}"
    assert 55 <= took < 150, f"STK-06: it waited {took:.0f} s"


def test_SVC_04_without_lingering_it_stops_before_any_unit_and_the_stack(user):
    """SVC-04: lingering is not on for the user: exit status 1, naming the command; no unit registered, nothing built, the stack as it was."""
    user.linger("no")
    done = user.go()
    stops(done, "sudo loginctl enable-linger")
    assert not [op for op in user.stack.ops() if op in CHANGES] and not calls(done, "systemctl --user enable"), f"SVC-04: {user.stack.ops()} {done.log}"


def test_SVC_05_without_systemd_nothing_of_the_stack_is_touched_and_it_goes_on(user):
    """SVC-05, STK-05, STK-06: systemd does not run: no image is built and no stack brought up, it says that the services need systemd and no run will start without them; exit status 0."""
    user.no_systemd()
    done = ok(user.go())
    said = (done.stdout + done.stderr).lower()
    assert not [op for op in user.stack.ops() if op in CHANGES], f"SVC-05: {user.stack.ops()}"
    assert "no run" in said and [ln for ln in said.splitlines() if "systemd" in ln and "services" in ln], f"SVC-05: {said[-1500:]}"


def test_STK_05_help_builds_nothing(user):
    """INST-103: `./install.sh --help` asks the broker for nothing."""
    before = tree(user.home)
    assert user.run(user.root_ / "install.sh", "--help").returncode == 0
    assert user.stack.ops() == [] and tree(user.home) == before


def test_STK_09_the_command_names_the_checkout_and_the_user(user):
    """STK-09, INST-21: the command's DIR is the checkout's absolute path and its NAME the user running install.sh."""
    user.stack.template = None
    said = stops(user.go())
    found = re.search(r"sudo (\S+)/install-host\.sh --user (\S+)", said)
    assert found and found[1] == str(user.root_) and found[2].strip("`'.,") == user.run("-c", "id -un").stdout.strip(), f"STK-09: {said}"
