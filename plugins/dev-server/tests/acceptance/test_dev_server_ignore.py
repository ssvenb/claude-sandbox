"""Acceptance tests of REQUIREMENTS.md's Plugins › dev-server: which changes do not restart the demo
(DEV-57, DEV-105, DEV-106, DEV-107, DEV-108). Through the interfaces they name: the plugin's host stage
(plugin.py: the run it refuses, the demo container it asks Docker for) and that container's entrypoint
(bin/demo-server), run as a process with the environment the host stage gave the container, whatever it
holds, on a checkout of the test's standing for /workspace.

A file of its own beside test_dev_server.py: these tests wait on the watch loop, and CI's workers take a
file each."""
import os
import signal
import subprocess
import time

import pytest
from common.host import Die
from support.harness import REPO, git

PLUGIN = REPO / "plugins/dev-server"
COMMAND = "npm run dev -- --host 0.0.0.0 --port 5173"
PORTS = {"5173/tcp": [{"HostIp": "127.0.0.1", "HostPort": "49153"}]}
SETTING = '.plugins["dev-server"].ignore'
LOOKS = 3.5  # seconds in which the loop, which looks every 2, has looked and would have restarted


def until(done, what, seconds=20):
    for _ in range(int(seconds * 10)):
        if done():
            return
        time.sleep(0.1)
    raise AssertionError(f"{what} never happened")


@pytest.fixture
def docker(sb):
    """Docker with the run's own container (sandbox-abc123) running."""
    fake = sb.docker(ports=PORTS)
    fake.running("sandbox-abc123")
    return fake


@pytest.fixture
def run(sb, hosted, docker):
    """`run(settings, demo=True)`: the dev-server host stage on the project's dev-server `settings`, for
    a run whose role has `demo` on or off."""
    def go(settings, demo=True):
        sb.config({"plugins": {"dev-server": settings}})
        return hosted("dev-server", SANDBOX_DEMO="1" if demo else "0")
    return go


# --- DEV-105: what `ignore` may be ------------------------------------------------------------------

CONTEXTS = {  # the dev-server settings besides ignore, and whether the run's role has a demo
    "with a demo": ({"command": COMMAND, "port": 5173}, True),
    "without a demo": ({"command": COMMAND, "port": 5173}, False),
    "without a port": ({"command": COMMAND}, True),
    "without a command": ({"port": 5173}, True),
    "with run false": ({"command": COMMAND, "port": 5173, "run": False}, True),
}
MALFORMED = {"string": ".next", "null": None, "true": True, "object": {"0": ".next"}, "number in it": [".next", 1],
             "null in it": [".next", None], "list in it": [[".next"]], "empty entry": [".next", ""],
             "slash": ["web/.next"], "slash at the end": [".next/"]}


@pytest.mark.parametrize("context", CONTEXTS)
@pytest.mark.parametrize("ignore", MALFORMED.values(), ids=MALFORMED)
def test_DEV_105_a_malformed_ignore_refuses_every_run(run, capfd, context, ignore):
    """DEV-105: ignore anything but a list of strings (null included), or with an entry that is empty or
    holds a /: the host stage refuses the run, naming .plugins["dev-server"].ignore, demo or not."""
    settings, demo = CONTEXTS[context]
    capfd.readouterr()
    with pytest.raises(Die):
        run({**settings, "ignore": ignore}, demo=demo)
    err = capfd.readouterr().err
    assert SETTING in err, err


@pytest.mark.parametrize("more", [{}, {"ignore": []}, {"ignore": [".next", "next-env.d.ts", "*.tsbuildinfo", "out[0-9]?"]}],
                         ids=["unset", "empty", "patterns"])
def test_DEV_105_an_ignore_of_the_right_kind_is_taken(run, docker, more):
    """DEV-105's other side: ignore unset, an empty list or a list of name patterns: the run goes on
    and gets its demo container."""
    stage = run({"command": COMMAND, "port": 5173, **more})
    until(docker.created, "the demo container")
    stage.finish()


# --- DEV-57, DEV-106, DEV-107, DEV-108: the watch loop ----------------------------------------------

class Demo:
    """The project's demo on `work`, a git checkout: its server says each of its starts in a log."""

    def __init__(self, sb, run, docker):
        self.sb, self.run, self.docker = sb, run, docker
        self.work, self.log, self.out = sb.tmp / "checkout", sb.tmp / "starts", sb.tmp / "demo.out"
        self.process = None
        self.work.mkdir()
        git("init", "-q", cwd=self.work)
        self.commit("src/app.py", "gone.py")
        (self.work / "gone.py").unlink()  # the agent deleted a tracked file: git still lists it

    def write(self, *paths):
        for path in paths:
            file = self.work / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(str(time.time_ns()))

    def commit(self, *paths):
        self.write(*paths)
        git("add", "-f", "--", *paths, cwd=self.work)
        git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x", cwd=self.work)

    def start(self, does="true", **settings):
        """The host stage on these settings, then the entrypoint (its part as node) in the environment
        it gave the demo container; the server command does `does` at each start."""
        stage = self.run({"command": f"echo start >>{self.log}; {does}; exec sleep 60", "port": 5173, **settings})
        until(self.docker.created, "the demo container")
        given = dict(e.split("=", 1) for e in self.docker.created()[0]["Env"])
        stage.finish()
        env = self.sb._env({**given, "HOME": self.sb.home, "DEMO_SERVER_DIR": self.work, "DEMO_SERVER_PLUGINS": "",
                            "CREDENTIAL_PROXY_ROOT": self.sb.tmp / "no-proxy", "SANDBOX_LIB": REPO / "src",
                            "PLUGIN_ROOT": REPO / "plugins"})
        with open(self.out, "w") as out:
            self.process = subprocess.Popen([PLUGIN / "bin/demo-server", "watch"], start_new_session=True, env=env,
                                            stdout=out, stderr=subprocess.STDOUT)
        until(lambda: self.starts() == 1, "the server's start")

    def starts(self) -> int:
        return len(self.log.read_text().splitlines()) if self.log.exists() else 0

    def keeps_on(self, *paths):
        """Changes of these files, all at once, do not restart the server."""
        before = self.starts()
        time.sleep(0.2)
        self.write(*paths)
        time.sleep(LOOKS)
        assert self.starts() == before, f"restarted for one of {paths}\n{self.out.read_text()}"

    def restarts_on(self, *paths):
        """A change of each of these files, one after the other, restarts the server."""
        for path in paths:
            before = self.starts()
            time.sleep(0.2)
            self.write(path)
            until(lambda n=before: self.starts() > n, f"the server's restart for {path}", 8)


@pytest.fixture
def demo(sb, run, docker):
    d = Demo(sb, run, docker)
    yield d
    if d.process:
        # The server is a session of its own (setsid): the loop's child, killed with it.
        children = subprocess.run(["pgrep", "-P", str(d.process.pid)], capture_output=True, text=True).stdout.split()
        for pid in [d.process.pid, *map(int, children)]:
            try:
                os.killpg(pid, signal.SIGKILL)
            except OSError:
                pass


@pytest.mark.parametrize("how", ["named by ignore", "ignored by git"])
def test_DEV_106_DEV_107_a_server_that_writes_a_file_at_each_start_is_started_once(demo, how):
    """DEV-106, DEV-107 (issue #522): a server command that writes .vinext/dev/lock.json as it starts is
    started once, not again and again, where ignore names .vinext or git ignores it; an edit of a source
    file restarts it, once."""
    settings = {"ignore": [".vinext"]}
    if how == "ignored by git":
        settings = {}
        (demo.work / ".gitignore").write_text(".vinext\n")
    demo.start("mkdir -p .vinext/dev; date +%N >.vinext/dev/lock.json", **settings)
    time.sleep(LOOKS)
    assert demo.starts() == 1, "the server's own .vinext/dev/lock.json restarted it"
    demo.restarts_on("next.config.ts")
    time.sleep(LOOKS)
    assert demo.starts() == 2


@pytest.mark.parametrize("ignore, kept, restarting", [
    # Folders and files, at any depth, by their whole name; and nothing else.
    ([".next", "next-env.d.ts"],
     [".next/x", "web/.next/deep/x", "next-env.d.ts", "web/next-env.d.ts"],
     [".nextish/x", "src/app.py"]),
    # Shell patterns (*, ?, [...]), whatever files of the checkout's root they match; no regular
    # expressions; names a shell or a command could take for something else.
    (["*.tsbuildinfo", "gen-?.ts", "out[0-9]", "a.b", "my cache", "it's", "-gen"],
     ["root.tsbuildinfo", "web/other.tsbuildinfo", "web/gen-1.ts", "out7/x", "a.b", "my cache/x", "it's", "web/-gen"],
     ["gen-12.ts", "outx/x", "axb"]),
    # * and ? also match a leading dot; /workspace itself is no name to match.
    (["*cache", ".*", "?", "checkout"],
     [".mycache/x", "web/.env", "a/x"],
     ["src/app.py"]),
], ids=["names", "patterns", "dots"])
def test_DEV_106_a_change_of_what_ignore_matches_does_not_restart_the_demo(demo, ignore, kept, restarting):
    """DEV-106: a file whose name, or that of a directory it is under in /workspace, at any depth, matches
    an entry of ignore does not restart the demo, tracked by git or not; DEV-57: any other does."""
    demo.commit(kept[0])  # the first is tracked, the others are not
    demo.start(ignore=ignore)
    demo.keeps_on(*kept)
    demo.restarts_on(*restarting)


def test_DEV_107_a_change_of_a_file_git_ignores_does_not_restart_the_demo(demo):
    """DEV-107: untracked files git's standard rules ignore (.gitignore at the root and deeper,
    .git/info/exclude) do not restart the demo, with no setting; DEV-57: a tracked file a rule matches,
    a new file no rule matches and one a rule excepts (!) do."""
    (demo.work / ".gitignore").write_text(".env\n*.log\n!kept.log\n/build/\n")
    (demo.work / "web").mkdir()
    (demo.work / "web/.gitignore").write_text("generated\n")
    (demo.work / ".git/info").mkdir(exist_ok=True)
    (demo.work / ".git/info/exclude").write_text("scratch\n")
    demo.commit("tracked.log")
    demo.start()
    demo.keeps_on(".env", "src/é a.log", "build/x", "web/generated/deep/x", "scratch/x")
    demo.restarts_on("tracked.log", "src/new é.py", "kept.log", "web/build/x")


@pytest.mark.parametrize("broken", ["no repository", "a broken index"])
def test_DEV_108_where_git_cannot_say_what_it_ignores_only_ignore_keeps_the_demo(demo, broken):
    """DEV-108: git fails in the checkout (its .git is no repository, its index is broken): a file its
    rules match restarts the demo, as any other; what ignore names still does not (DEV-106)."""
    (demo.work / ".gitignore").write_text("*.log\n")
    if broken == "no repository":
        (demo.work / ".git").rename(demo.work.parent / "was.git")
        (demo.work / ".git").mkdir()
    else:
        (demo.work / ".git/index").write_text("no index")
    said = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=demo.work, env=demo.sb._env({}),
                          capture_output=True)
    assert said.returncode != 0, "the test's own checkout: git was to fail in it"
    demo.start(ignore=[".next"])
    demo.restarts_on("x.log", "src/app.py")
    demo.keeps_on(".next/x", "node_modules/x")
