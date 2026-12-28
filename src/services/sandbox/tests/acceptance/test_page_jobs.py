"""Acceptance tests of a plugin's page commands and page server as jobs of the sandbox service (REQUIREMENTS.md › Services ›
The sandbox service, SBX-22 to SBX-24; MIR-07, PLG-32, SVC-67; SECURITY.md: SEC-114): asked by the driver of the service's daemon in HOME, of a
run opened there with its executor's command (JOB-02) and the plugin `pages` of a checkout of the test's own.

    page_command {"run", "plugin", "name", "arg"?}    the JSON the command prints
    page_server  {"run", "plugin"}                    where the driver reaches it: {"host", "port", "secret"}

A page command finds the run's RUN_ID in WEB_RUN_ID; a server, besides, the path its pages are under in WEB_BASE. What the service alone knows of a server
is its job's standard input, {"port", "secret"}, and it says where it listens with a line {"host", "port"} once a connection there is accepted (ARCHITECTURE.md, Part
4.4 ends it). The tests' one listens on a loopback address of its own, so that the port is no other test's, whichever the service picks."""
import base64
import binascii
import http.client
import json
import os
import re
import signal
import sys
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

import pytest

from acceptance.checkout import stood_in
from acceptance.services import (EXECUTOR, SANDBOX, STATE, Daemon, Executor, Hold, alive, ask, close_run,
                                 executor_command, has_executor, open_run, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
RUN = f"{RUN_ID}-1a2b3c4d"
PLUGIN = '''
def register(api):
    for name in ("who", "fail", "slow", "nojson", "leaves"):
        api.command(name, ["./page.py", name])
    api.command("echo", ["./page.py", "echo", "{arg}"])
    api.server(["./page.py", "serve"])
'''
PAGE = '''#!%(python)s
import json, os, socket, subprocess, sys, time

def chain():
    found, pid = [], os.getpid()
    while pid > 1:
        found.append(pid)
        pid = int(open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()[1])
    return found

what = sys.argv[1]
me = {"what": what, "pid": os.getpid(), "sid": os.getsid(0), "chain": chain(), "cwd": os.getcwd(), "listed": os.listdir(), "input": "" if sys.stdin.isatty() else sys.stdin.read(), "env": dict(os.environ),
      "argv": sys.argv[1:], "cmdline": open("/proc/self/cmdline").read()}
with open(%(log)r, "a") as f:
    f.write(json.dumps(me) + "\\n")
if what == "leaves":
    me["open"] = [os.readlink(f"/proc/self/fd/{fd}") for fd in os.listdir("/proc/self/fd") if os.path.lexists(f"/proc/self/fd/{fd}")]
    open("left", "w").write("behind")
if what in ("who", "echo", "leaves"):
    print(json.dumps(me))
elif what == "fail":
    sys.exit("the page is torn")
elif what == "nojson":
    print("no JSON at all")
elif what == "slow":
    time.sleep(600)
elif os.environ.get("WEB_DELETE") == "1":
    if os.path.exists(%(log)r + ".locked"):
        sys.exit("its shelf is locked")
elif os.path.exists(%(log)r + ".broken"):
    print("warming up", file=sys.stderr)
    sys.exit("no engine for the page")
else:
    child = subprocess.Popen([sys.executable, "-c", "import os, time; os.setsid(); time.sleep(600)"])
    with open(%(log)r + ".child", "a") as f:
        f.write(str(child.pid) + "\\n")
    if not me["input"]:
        sys.exit("it was handed no port and no secret on its standard input")
    job = json.loads(me["input"])
    def told(what):
        with open(%(log)r, "a") as f:
            f.write(json.dumps({"what": what, "pid": os.getpid()}) + "\\n")
    print("warming up", flush=True)  # none of these lines says where it listens
    print(json.dumps({"warm": True}), flush=True)
    print("[1]", flush=True)
    print("still warming up", file=sys.stderr, flush=True)
    told("warm")
    while os.path.exists(%(log)r + ".shut"):
        time.sleep(0.02)
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    pid = os.getpid()
    here = f"127.{64 + (pid >> 16 & 63)}.{pid >> 8 & 255}.{pid & 255}"
    s.bind((here, job["port"]))
    s.listen()
    print(json.dumps({"host": here, "port": job["port"]}), flush=True)
    told("listens")
    while True:
        c, _ = s.accept()
        head = b""
        while b"\\r\\n\\r\\n" not in head and (more := c.recv(65536)):
            head += more
        carried = [line.partition(":")[2].strip() for line in head.decode("latin-1").split("\\r\\n") if line.lower().startswith("x-claude-sandbox-page:")]
        c.sendall(b"HTTP/1.1 200 OK\\r\\nConnection: close\\r\\n\\r\\n" + str(pid).encode() if carried == [job["secret"]] else b"HTTP/1.1 403 Forbidden\\r\\nConnection: close\\r\\n\\r\\n")
        c.close()
'''


class Pages:
    def __init__(self, home, tmp: Path, docker: dict):
        self.home, self.log_file = home, tmp / "pages.log"
        self.copy = stood_in(tmp / "checkout")
        assert has_executor(self.copy.root), f"JOB-01: no job executor ({EXECUTOR})"
        for name in ("pages", "other"):
            folder = self.copy.plugin(name, {"priority": 50, "scope": "project"}, PLUGIN)
            (folder / "page.py").write_text(PAGE % {"python": sys.executable, "log": str(self.log_file)})
            (folder / "page.py").chmod(0o755)
        self.mirror = home / f".agent-workspaces/proj-20261224-{RUN_ID}"
        self.mirror.mkdir(parents=True)
        self.daemon = Daemon(home, {**os.environ, "HOME": str(home), **docker}, name=SANDBOX[1], folder=SANDBOX[0], root=self.copy.root).start()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(home), "RUN_ID": RUN_ID, "RUN_DATE": "20261224", "AGENT": "an-agent",
                    "ENABLED_PLUGINS": "pages", "OF_THE_RUN": "a value of the run's"}

    def open(self, run: str = RUN) -> None:
        """The run open with its executor, started with the plugin `pages` alone, its mirror known; its job waits for a `go`."""
        run_id = run.partition("-")[0]
        said = open_run(self.home, run, {**self.env, "RUN_ID": run_id}, SANDBOX[1], agent="an-agent", plugins=[{"name": "pages", "sibling": False}],
                        executor=executor_command(self.copy.root))
        assert "ok" in said, said
        said = ask(self.home, "workspace_mirror", {}, f"plugin:pages@{run}", SANDBOX[1])
        assert said == {"ok": f"workspace/{run_id}"}, f"MIR-08: {said}"  # the directory there is (RTM-13)

    def ask(self, op, **args):
        return ask(self.home, op, args, None, SANDBOX[1])

    def ok(self, op, **args):
        said = self.ask(op, **args)
        assert isinstance(said, dict) and set(said) == {"ok"}, f"{op} {args} answered {said}\n{self.daemon.said()[-2000:]}"
        return said["ok"]

    def error(self, op, kind, **args) -> str:
        said = self.ask(op, **args)
        assert said.get("error", {}).get("kind") == kind, f"{op} {args}: not the kind {kind}: {said}"
        return said["error"]["message"]

    def log(self, what=None) -> list[dict]:
        found = [json.loads(line) for line in self.log_file.read_text().splitlines()] if self.log_file.exists() else []
        return [e for e in found if what in (None, e["what"])]

    def children(self) -> list[int]:
        file = Path(f"{self.log_file}.child")
        return [int(n) for n in file.read_text().split()] if file.exists() else []

    def close(self) -> None:
        self.daemon.stop()
        for pid in [*(e["pid"] for e in self.log()), *self.children()]:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass


@pytest.fixture
def pages(home, tmp_path, docker_env):
    p = Pages(home, tmp_path, docker_env)
    yield p
    p.close()


def got(where: dict, secret: str | None = None) -> str:
    """What the page server at `where`, as the service answered it, says to a request with its secret (or `secret`)."""
    conn = http.client.HTTPConnection(where["host"], where["port"], timeout=20)
    try:
        conn.request("GET", "/", headers={"X-Claude-Sandbox-Page": secret or where["secret"]})
        return conn.getresponse().read().decode()
    finally:
        conn.close()


def serves(where: dict) -> bool:
    try:
        return bool(got(where))
    except OSError:
        return False


def decoded(secret: str) -> bytes:
    """A secret's bytes, written in hex or in base64, as a header takes them."""
    if re.fullmatch(r"(?:[0-9a-fA-F]{2})+", secret):
        return bytes.fromhex(secret)
    try:
        return base64.urlsafe_b64decode(secret + "=" * (-len(secret) % 4)) if re.fullmatch(r"[\w-]+=*", secret) else base64.b64decode(secret, validate=True)
    except binascii.Error:
        raise AssertionError(f"SEC-114: neither hex nor base64: {secret!r}") from None


# --- SBX-22 ---------------------------------------------------------------------------------------------------------

def test_SBX_22_SVC_67_a_page_command_runs_under_the_runs_executor_in_an_empty_directory_with_its_environment(pages):
    """SBX-22, MIR-07: the command the plugin's register(api) declared runs with WEB_RUN_ID the run's, and the
    JSON it prints is the answer; JOB-01: under the run's executor, not the service nor this process, in a session of its
    own; SVC-44: with the run's environment (OF_THE_RUN), not the server's; SVC-67, SVC-32: with the token of
    plugin:pages@<run> in it, never on its command line."""
    pages.open()
    said = pages.ok("page_command", run=RUN, plugin="pages", name="who")
    assert said["listed"] == [], f"MIR-07: its directory, {said['cwd']}, is not empty: {said['listed']}"
    env = said["env"]
    assert env.get("WEB_RUN_ID") == RUN_ID and env.get("OF_THE_RUN") == "a value of the run's", env
    mine = token(pages.home, f"plugin:pages@{RUN}")
    assert env.get("SANDBOX_SERVICE_TOKEN") == mine and mine not in said["cmdline"], "SVC-67, SVC-32"
    lineage = b"".join(Path(f"/proc/{p}/cmdline").read_bytes() for p in said["chain"][1:] if Path(f"/proc/{p}").exists())
    assert os.getpid() not in said["chain"][1:2] and EXECUTOR.encode() in lineage, f"JOB-01: not of the run's executor: {lineage}"
    assert said["sid"] != os.getsid(pages.daemon.proc.pid), "JOB-01: in the service's session"


def test_MIR_07_a_page_command_is_told_nothing_of_where_the_mirror_is(pages):
    """MIR-07, SBX-22 (MIR-08): neither its directory, its environment, its command line, its input nor what it has open names the run's mirror or a place in it, nor does the job the service sends the run's executor; the directory it
    runs in is none of the mirror's, the checkout's or the user's home, and what it leaves there is not there for the next command. Each of two at once has its own."""
    (pages.mirror / "of-the-agent").write_text("planted")
    pages.open()
    places = {str(pages.mirror), os.path.realpath(pages.mirror), str(pages.home / ".agent-workspaces"), ".agent-workspaces"}
    seen = []
    with ThreadPoolExecutor(2) as two:
        for said in two.map(lambda _: pages.ok("page_command", run=RUN, plugin="pages", name="leaves"), range(4)):
            told = json.dumps({**said, "chain": None})
            assert not [p for p in places if p in told], f"MIR-07: it is told of the mirror: {[p for p in places if p in told]} in {told[:1500]}"
            assert said["listed"] == [], f"MIR-07: its directory has {said['listed']}"
            where = Path(os.path.realpath(said["cwd"]))
            assert not [p for p in (pages.mirror, pages.copy.root, pages.home) if where.is_relative_to(os.path.realpath(p)) and not where.is_relative_to(pages.home / STATE)], f"MIR-07: it runs in {where}"
            seen.append(said)
    assert not (pages.mirror / "left").exists()


def test_MIR_07_the_job_the_service_sends_for_a_page_command_names_no_path(home, tmp_path, docker_env):
    """MIR-07, SBX-22: what goes to the run's executor (ARCHITECTURE.md: `page-command PLUGIN NAME [ARG]`): these three words, and nothing of the mirror's place in its input, its environment or anywhere else of it."""
    p = Pages(home, tmp_path, docker_env)
    try:
        said = open_run(home, RUN, p.env, SANDBOX[1], agent="an-agent", plugins=[{"name": "pages", "sibling": False}])
        assert "ok" in said, said
        assert ask(home, "workspace_mirror", {}, f"plugin:pages@{RUN}", SANDBOX[1]) == {"ok": f"workspace/{RUN_ID}"}
        with Executor(home, SANDBOX[1], f"executor@{RUN}") as executor, ThreadPoolExecutor(1) as one:
            asked = one.submit(p.ask, "page_command", run=RUN, plugin="pages", name="echo", arg="x")
            job = executor.job()
            executor.answer(job, {"ok": {"said": 1}})
            assert asked.result(30) == {"ok": {"said": 1}}
        assert (job["kind"], job["args"]) == ("page-command", ["pages", "echo", "x"]), job
        assert ".agent-workspaces" not in json.dumps(job), f"MIR-07: the job names the mirror's place: {job}"
    finally:
        p.close()


def test_SBX_22_MIR_09_a_run_without_a_mirror_runs_no_page_command(home, tmp_path, docker_env):
    """SBX-22, MIR-09: a run whose hooks asked for no mirror: `not_found`, and nothing run, though its plugin declares the command."""
    p = Pages(home, tmp_path, docker_env)
    try:
        said = open_run(home, RUN, p.env, SANDBOX[1], agent="an-agent", plugins=[{"name": "pages", "sibling": False}], executor=executor_command(p.copy.root))
        assert "ok" in said, said
        p.error("page_command", "not_found", run=RUN, plugin="pages", name="who")
        assert p.log() == []
    finally:
        p.close()


def test_SBX_22_the_pages_argument_is_the_last_one_as_data(pages):
    """SBX-22, MIR-07: the argument takes the place of a last `{arg}`, one argument, as it came."""
    pages.open()
    for arg in ("--help", "a b; touch pwned", "$(touch pwned)"):
        assert pages.ok("page_command", run=RUN, plugin="pages", name="echo", arg=arg)["argv"] == ["echo", arg]
    assert not (pages.mirror / "pwned").exists()


def test_SBX_22_a_run_a_plugin_or_a_command_there_is_not_is_not_found_and_runs_nothing(pages):
    """SBX-22: the run not open, a plugin the run did not start with (`other`, of the same checkout), one there is not, and a
    command the plugin did not declare: the kind `not_found`, nothing run."""
    pages.error("page_command", "not_found", run=RUN, plugin="pages", name="who")
    pages.open()
    for plugin, name in (("other", "who"), ("no-such", "who"), ("pages", "undeclared"), ("pages", "serve")):
        pages.error("page_command", "not_found", run=RUN, plugin=plugin, name=name)
    pages.error("page_server", "not_found", run=RUN, plugin="other")
    assert pages.log() == [], f"SBX-22: run all the same: {pages.log()}"


def test_SBX_22_SVC_42_SVC_46_a_command_that_fails_prints_no_json_or_runs_on_is_an_error(pages):
    """SBX-22, SVC-46: a command that exits with status 1 or prints no JSON: `failed`, with the first line it wrote to its
    standard error; SVC-42, MIR-12: one still running after 20 s: `timeout`, and it is killed."""
    pages.open()
    assert "the page is torn" in pages.error("page_command", "failed", run=RUN, plugin="pages", name="fail")
    pages.error("page_command", "failed", run=RUN, plugin="pages", name="nojson")
    pages.error("page_command", "timeout", run=RUN, plugin="pages", name="slow")
    [slow] = pages.log("slow")
    assert until(lambda: not alive(slow["pid"]), 15), "SVC-42: the command runs on"


# --- SBX-23, SBX-24 ---------------------------------------------------------------------------------------------------

def test_SBX_23_JOB_08_a_page_server_is_one_a_run_reached_where_the_service_says_and_outlives_its_restart(pages):
    """SBX-23, SEC-114: the server the plugin declared is started on the first ask, handed its port and its secret on its standard input, and answers where the service says ({"host", "port", "secret"}); asked again,
    the same one; JOB-08, WEB-110: the service's daemon killed and started again, the server runs on and is the answer still, with the same secret, none other started."""
    pages.open()
    where = pages.ok("page_server", run=RUN, plugin="pages")
    assert set(where) == {"host", "port", "secret"}, f"SBX-23: {where}"
    first = got(where)
    [server] = pages.log("serve")
    assert str(server["pid"]) == first and server["env"].get("WEB_RUN_ID") == RUN_ID, server
    assert json.loads(server["input"]) == {"port": where["port"], "secret": where["secret"]}, "SEC-114: the server was handed another port or secret than the driver"
    assert server["env"].get("OF_THE_RUN") and server["env"].get("WEB_BASE") == f"/plugins/pages/{RUN_ID}", server["env"]
    assert server["env"].get("SANDBOX_SERVICE_TOKEN") == token(pages.home, f"plugin:pages@{RUN}"), "SVC-67"
    assert pages.ok("page_server", run=RUN, plugin="pages") == where and got(where) == first
    pages.daemon.kill()
    assert got(where) == first, "JOB-08: the page server went with the service"
    pages.daemon.start()
    held = Hold(pages.home, RUN, SANDBOX[1]).ok()
    try:
        assert pages.ok("page_server", run=RUN, plugin="pages") == where and got(where) == first
        assert len(pages.log("serve")) == 1, "SBX-23: a second server of the run's"
    finally:
        held.let_go()


def test_SBX_23_the_answer_comes_once_the_server_accepts_connections_and_not_before(pages):
    """SBX-23: a server that has started and printed some lines, none of which says where it listens, is not answered; once it listens, whoever asked is answered, all with the same, and the first connection there
    is accepted."""
    pages.open()
    shut = Path(f"{pages.log_file}.shut")
    shut.touch()
    with ThreadPoolExecutor(2) as two:
        asked = [two.submit(pages.ok, "page_server", run=RUN, plugin="pages") for _ in range(2)]
        try:
            assert until(lambda: pages.log("warm") or any(a.done() for a in asked), 60), "the server was not started"
            early = wait(asked, timeout=1, return_when=FIRST_COMPLETED).done
            assert not early, f"SBX-23: answered before the server listens: {[a.result() for a in early]}"
        finally:
            shut.unlink()
        one, other = (a.result(60) for a in asked)
    assert got(one) == str(pages.log("serve")[0]["pid"]) and one == other, f"SBX-23: {one}, {other}"
    assert len(pages.log("serve")) == 1, "SBX-23: a second server of the run's"


@pytest.mark.parametrize("listens", ["while the service is away", "once the service is back"])
def test_SBX_23_JOB_08_a_server_that_was_starting_as_the_service_went_is_answered_once_it_is_back(pages, listens):
    """SBX-23, JOB-08: the service is killed while the server has not said yet where it listens, and started again: asked then, it answers where that server listens, with the secret it was handed, and starts no other,
    also where the server said so while nobody was there to hear it."""
    pages.open()
    shut = Path(f"{pages.log_file}.shut")
    shut.touch()
    with ThreadPoolExecutor(1) as one:
        asked = one.submit(pages.ask, "page_server", run=RUN, plugin="pages")
        try:
            assert until(lambda: pages.log("warm") or asked.done(), 60) and not asked.done(), f"SBX-23: {asked.result()}"
        finally:
            pages.daemon.kill()
            wait([asked], timeout=60)
            if listens == "while the service is away" or not pages.log("warm"):
                shut.unlink()
    if listens == "while the service is away":
        assert until(lambda: pages.log("listens"), 60), "JOB-08: the server went with the service"
    pages.daemon.start()
    held = Hold(pages.home, RUN, SANDBOX[1]).ok()
    try:
        shut.unlink(missing_ok=True)
        where = pages.ok("page_server", run=RUN, plugin="pages")
        [server] = pages.log("serve")
        assert got(where) == str(server["pid"]), f"SBX-23: not the server that was starting, or not its secret: {where}"
    finally:
        held.let_go()


def test_SEC_114_each_page_server_has_a_secret_of_32_random_bytes_of_its_own(pages):
    """SEC-114: the secret is 32 bytes; another run's server has another, and so has the run's own once it was started anew (its first one having ended, SBX-23); it is on no command line, which every local user
    may read."""
    other = "0d1e2f-1a2b3c4d"
    pages.open()
    pages.open(other)
    where = [pages.ok("page_server", run=run, plugin="pages") for run in (RUN, other)]
    first = next(e for e in pages.log("serve") if str(e["pid"]) == got(where[0]))
    os.kill(first["pid"], signal.SIGKILL)

    def anew() -> dict | None:
        said = pages.ok("page_server", run=RUN, plugin="pages")
        return said if said["secret"] != where[0]["secret"] else None
    where.append(until(anew, 60) or pages.ok("page_server", run=RUN, plugin="pages"))
    assert got(where[2]) not in ("", str(first["pid"])), "SBX-23: the server that ended was not started anew"
    secrets = [w["secret"] for w in where]
    assert len(set(secrets)) == 3, f"SEC-114: {len(set(secrets))} secrets for three starts"
    assert [len(decoded(s)) for s in secrets] == [32] * 3, f"SEC-114: not 32 bytes: {[len(decoded(s)) for s in secrets]}"
    lines = {name: b" ".join((p / "cmdline").read_bytes() for p in Path("/proc").iterdir() if p.name.isdigit() and int(p.name) in e["chain"] and (p / "cmdline").exists())
             for e in pages.log("serve") for name in [str(e["pid"])]}
    assert not [name for name, line in lines.items() if any(s.encode() in line for s in secrets)], "SEC-114: the secret is on a command line"


def test_SBX_23_the_job_the_service_sends_for_a_page_server_and_the_line_it_goes_by(home, tmp_path, docker_env):
    """SBX-23, SEC-114: what goes to the run's executor (ARCHITECTURE.md: `page-server PLUGIN`): its input JSON with the port and the secret and nothing else, no path of the host in it; what the server prints comes in
    parts, as output does: the service answers once it has the whole line, with the address and the port of that line."""
    p = Pages(home, tmp_path, docker_env)
    try:
        said = open_run(home, RUN, p.env, SANDBOX[1], agent="an-agent", plugins=[{"name": "pages", "sibling": False}])
        assert "ok" in said, said
        with Executor(home, SANDBOX[1], f"executor@{RUN}") as executor, ThreadPoolExecutor(1) as one:
            asked = one.submit(p.ask, "page_server", run=RUN, plugin="pages")
            job = executor.job()
            try:
                assert (job["kind"], job["args"]) == ("page-server", ["pages"]), job
                given = json.loads(job["input"])
                assert set(given) == {"port", "secret"}, f"SEC-114: the job's input has {sorted(given)}"
                assert type(given["port"]) is int and 0 < given["port"] < 65536 and len(decoded(given["secret"])) == 32, given
                line = json.dumps({"host": "127.9.8.7", "port": given["port"]}) + "\n"
                for part in ("an image is built\n", line[:9]):
                    executor.tell(job, out=base64.b64encode(part.encode()).decode())
                assert not wait([asked], timeout=1).done, f"SBX-23: answered on half a line: {asked.result()}"
                executor.tell(job, out=base64.b64encode(line[9:].encode()).decode())
                assert asked.result(30) == {"ok": {"host": "127.9.8.7", **given}}, f"SBX-23: {asked.result()}"
            finally:
                executor.tell(job, exit=1, last=True)
    finally:
        p.close()


def test_SBX_23_a_server_that_ends_before_it_listens_is_failed_with_its_last_line(pages):
    """SBX-23: `failed`, with the last line it printed; asked again once it can start, it is started."""
    pages.open()
    broken = Path(f"{pages.log_file}.broken")
    broken.touch()
    message = pages.error("page_server", "failed", run=RUN, plugin="pages")
    assert "no engine for the page" in message and "warming up" not in message, f"SBX-23: {message}"
    broken.unlink()
    assert got(pages.ok("page_server", run=RUN, plugin="pages"))


def test_SBX_24_JOB_02_a_run_that_closes_takes_its_page_server_and_all_it_started_along(pages):
    """SBX-24: close_run: the server and a process it started in a session of its own are gone, and nobody listens where it did; JOB-02: the run's executor too."""
    pages.open()
    where = pages.ok("page_server", run=RUN, plugin="pages")
    assert serves(where), "the check itself: nobody listens there"
    [server], children = pages.log("serve"), pages.children()
    executors = [p for p in server["chain"] if EXECUTOR.encode() in Path(f"/proc/{p}/cmdline").read_bytes()]
    assert children and executors
    assert "ok" in close_run(pages.home, RUN, SANDBOX[1])
    assert until(lambda: not [p for p in (server["pid"], *children, *executors) if alive(p)], 30), "SBX-24, JOB-02"
    assert not serves(where), f"SBX-24: somebody listens at {where['host']} still"
