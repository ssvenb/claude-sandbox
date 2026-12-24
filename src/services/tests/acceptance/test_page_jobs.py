"""Acceptance tests of a plugin's page commands and page server as jobs of the sandbox service (REQUIREMENTS.md › Services ›
The sandbox service, SBX-22 to SBX-25; MIR-07, PLG-32, SVC-67): asked by the driver of the service's daemon in HOME, of a
run opened there with its executor's command (JOB-02) and the plugin `pages` of a checkout of the test's own.

    page_command {"run", "plugin", "name", "arg"?}    the JSON the command prints
    page_server  {"run", "plugin"}                    where the driver reaches it: {"unix": <path>}
    page_forget  {"run_id", "plugins"}                [] or what failed, a text `<plugin>: why` each; `run_id` the RUN_ID, for
                                                      the run is open no more

A page command finds the run's RUN_ID in WEB_RUN_ID; a server, besides, the socket it is to listen on in WEB_SOCKET and the path
its pages are under in WEB_BASE; one run to remove what it kept, WEB_DELETE=1 and WEB_RUN_ID: as the web UI server handed
them before it had the service run them."""
import http.client
import json
import os
import signal
import socket
import sys
import tempfile
from pathlib import Path

import pytest

from acceptance.checkout import checkout
from acceptance.services import (EXECUTOR, SANDBOX, STATE, Daemon, UsersExecutor, alive, ask, close_run, executor_command, has_executor,
                                 open_run, token, until)

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

RUN_ID = "0a1b2c"
RUN = f"{RUN_ID}-1a2b3c4d"
PLUGIN = '''
def register(api):
    for name in ("who", "fail", "slow", "nojson"):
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
me = {"what": what, "pid": os.getpid(), "sid": os.getsid(0), "chain": chain(), "cwd": os.getcwd(), "env": dict(os.environ),
      "argv": sys.argv[1:], "cmdline": open("/proc/self/cmdline").read()}
with open(%(log)r, "a") as f:
    f.write(json.dumps(me) + "\\n")
if what == "who" or what == "echo":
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
    s = socket.socket(socket.AF_UNIX)
    s.bind(os.environ["WEB_SOCKET"])
    s.listen()
    while True:
        c, _ = s.accept()
        c.recv(65536)
        c.sendall(b"HTTP/1.1 200 OK\\r\\nConnection: close\\r\\n\\r\\n" + str(os.getpid()).encode())
        c.close()
'''


class Pages:
    def __init__(self, home, tmp: Path):
        self.home, self.log_file = home, tmp / "pages.log"
        self.copy = checkout(tmp / "checkout")
        assert has_executor(self.copy.root), f"JOB-01: no job executor ({EXECUTOR})"
        for name in ("pages", "other"):
            folder = self.copy.plugin(name, {"priority": 50, "scope": "project"}, PLUGIN)
            (folder / "page.py").write_text(PAGE % {"python": sys.executable, "log": str(self.log_file)})
            (folder / "page.py").chmod(0o755)
        self.mirror = home / f".agent-workspaces/proj-20261224-{RUN_ID}"
        self.mirror.mkdir(parents=True)
        self.daemon = Daemon(home, name=SANDBOX[1], folder=SANDBOX[0], root=self.copy.root).start()
        self.env = {"PATH": os.environ["PATH"], "HOME": str(home), "RUN_ID": RUN_ID, "RUN_DATE": "20261224", "AGENT": "claude",
                    "ENABLED_PLUGINS": "pages", "OF_THE_RUN": "a value of the run's"}

    def open(self) -> None:
        """The run open with its executor, started with the plugin `pages` alone, its mirror known; its job waits for a `go`."""
        said = open_run(self.home, RUN, self.env, SANDBOX[1], agent="claude", plugins=[{"name": "pages", "sibling": False}],
                        executor=executor_command(self.copy.root))
        assert "ok" in said, said
        said = ask(self.home, "workspace_mirror", {"path": str(self.mirror)}, f"plugin:pages@{RUN}", SANDBOX[1])
        assert "ok" in said, said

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
def pages(home, tmp_path):
    p = Pages(home, tmp_path)
    yield p
    p.close()


def got(path: str) -> str:
    """What the page server at the unix socket `path` answers a request."""
    link = Path(tempfile.mkdtemp(prefix="pg-", dir="/tmp")) / "d"
    link.symlink_to(Path(path).parent)
    conn = http.client.HTTPConnection("localhost", timeout=20)
    try:
        conn.sock = socket.socket(socket.AF_UNIX)
        conn.sock.settimeout(20)
        conn.sock.connect(str(link / Path(path).name))
        conn.request("GET", "/")
        return conn.getresponse().read().decode()
    finally:
        conn.close()
        link.unlink()
        link.parent.rmdir()


# --- SBX-22 ---------------------------------------------------------------------------------------------------------

def test_SBX_22_SVC_67_a_page_command_runs_under_the_runs_executor_in_its_mirror_with_its_environment(pages):
    """SBX-22, MIR-07: the command the plugin's register(api) declared runs in the run's mirror, WEB_RUN_ID the run's, and the
    JSON it prints is the answer; JOB-01: under the run's executor, not the service nor this process, in a session of its
    own; SVC-44: with the run's environment (OF_THE_RUN), not the server's; SVC-67, SVC-32: with the token of
    plugin:pages@<run> in it, never on its command line."""
    pages.open()
    said = pages.ok("page_command", run=RUN, plugin="pages", name="who")
    assert said["cwd"] == str(pages.mirror), f"MIR-07: {said['cwd']}"
    env = said["env"]
    assert env.get("WEB_RUN_ID") == RUN_ID and env.get("OF_THE_RUN") == "a value of the run's", env
    mine = token(pages.home, f"plugin:pages@{RUN}")
    assert env.get("SANDBOX_SERVICE_TOKEN") == mine and mine not in said["cmdline"], "SVC-67, SVC-32"
    lineage = b"".join(Path(f"/proc/{p}/cmdline").read_bytes() for p in said["chain"][1:] if Path(f"/proc/{p}").exists())
    assert os.getpid() not in said["chain"][1:2] and EXECUTOR.encode() in lineage, f"JOB-01: not of the run's executor: {lineage}"
    assert said["sid"] != os.getsid(pages.daemon.proc.pid), "JOB-01: in the service's session"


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
    """SBX-23: the server the plugin declared is started on the first ask and answers where the service says ({"unix": a path
    in a directory of the run's in the service's own, 0700}); asked again, the same one; JOB-08, WEB-110: the service's daemon
    killed and started again, the server runs on and is the answer still, none other started."""
    pages.open()
    where = pages.ok("page_server", run=RUN, plugin="pages")
    assert set(where) == {"unix"}, f"SBX-23: {where}"
    path = Path(where["unix"])
    assert (pages.home / STATE / "sessions/runs" / RUN) in path.parents, f"SBX-23: {path}"
    assert not path.parent.stat().st_mode & 0o077, oct(path.parent.stat().st_mode)
    first = got(where["unix"])
    [server] = pages.log("serve")
    assert str(server["pid"]) == first and server["env"].get("WEB_RUN_ID") == RUN_ID, server
    assert server["env"].get("OF_THE_RUN") and server["env"].get("WEB_BASE") == f"/plugins/pages/{RUN_ID}", server["env"]
    assert server["env"].get("SANDBOX_SERVICE_TOKEN") == token(pages.home, f"plugin:pages@{RUN}"), "SVC-67"
    assert pages.ok("page_server", run=RUN, plugin="pages") == where and got(where["unix"]) == first
    pages.daemon.kill()
    assert got(where["unix"]) == first, "JOB-08: the page server went with the service"
    pages.daemon.start()
    from acceptance.services import Hold
    held = Hold(pages.home, RUN, SANDBOX[1]).ok()
    try:
        assert pages.ok("page_server", run=RUN, plugin="pages") == where and got(where["unix"]) == first
        assert len(pages.log("serve")) == 1, "SBX-23: a second server of the run's"
    finally:
        held.let_go()


def test_SBX_23_a_server_that_ends_before_it_listens_is_failed_with_its_last_line(pages):
    """SBX-23: `failed`, with the last line it printed; asked again once it can start, it is started."""
    pages.open()
    broken = Path(f"{pages.log_file}.broken")
    broken.touch()
    message = pages.error("page_server", "failed", run=RUN, plugin="pages")
    assert "no engine for the page" in message and "warming up" not in message, f"SBX-23: {message}"
    broken.unlink()
    assert got(pages.ok("page_server", run=RUN, plugin="pages")["unix"])


def test_SBX_24_JOB_02_a_run_that_closes_takes_its_page_server_and_all_it_started_along(pages):
    """SBX-24: close_run: the server and a process it started in a session of its own are gone, and the directory of its
    socket; JOB-02: the run's executor too."""
    pages.open()
    where = Path(pages.ok("page_server", run=RUN, plugin="pages")["unix"])
    [server], children = pages.log("serve"), pages.children()
    executors = [p for p in server["chain"] if EXECUTOR.encode() in Path(f"/proc/{p}/cmdline").read_bytes()]
    assert children and executors
    assert "ok" in close_run(pages.home, RUN, SANDBOX[1])
    assert until(lambda: not [p for p in (server["pid"], *children, *executors) if alive(p)], 30), "SBX-24, JOB-02"
    assert until(lambda: not where.exists(), 10), f"SBX-24: {where} is still there"


# --- SBX-25 -----------------------------------------------------------------------------------------------------------

def test_SBX_25_WEB_112_each_plugins_server_command_is_run_once_to_forget_the_run(pages):
    """SBX-25: a run deleted, open no more: the server command of each plugin named is run once by the user's executor, as
    `plugin:<name>`, with WEB_DELETE=1 and the run's RUN_ID; what failed is answered, naming the plugin and why, and nothing
    where nothing did."""
    executor = UsersExecutor(pages.home, {"PATH": os.environ["PATH"]}, root=pages.copy.root).start()
    try:
        assert pages.ok("page_forget", run_id=RUN_ID, plugins=["pages", "other"]) == []
        ran = pages.log("serve")
        assert len(ran) == 2, f"SBX-25: {len(ran)} runs"
        assert {e["env"].get("SANDBOX_SERVICE_TOKEN") for e in ran} == {token(pages.home, f"plugin:{n}") for n in ("pages", "other")}
        for e in ran:
            assert e["env"].get("WEB_DELETE") == "1" and e["env"].get("WEB_RUN_ID") == RUN_ID, e["env"]
            assert executor.proc.pid in e["chain"], f"JOB-01: not of the user's executor ({executor.proc.pid}): {e['chain']}"
        Path(f"{pages.log_file}.locked").touch()
        [failed] = pages.ok("page_forget", run_id=RUN_ID, plugins=["pages"])
        assert failed.startswith("pages: ") and "its shelf is locked" in failed, f"SBX-25: {failed}"
    finally:
        executor.stop()
