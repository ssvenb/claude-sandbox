"""The broker and its client together (#156): src/broker/broker.py on a socket of its own, and
src/orchestration/host/docker.py (BrokerDocker, the runtime port over it) talking to it, docker itself
a stand-in that keeps its containers in a file and logs every call. Not as root, so the broker
hands docker the checked paths rather than staged mounts (--no-bind). A create goes to Docker's API
(tests/stubs/fake_engine.py, on a socket of its own), which keeps it where the stand-in finds it."""
import io
import json
import os
import pwd
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
BROKER = ROOT / "src/broker/broker.py"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests/stubs"))
import fake_engine  # noqa: E402
from orchestration.host import NotFound, Refused, docker  # noqa: E402
from orchestration.host.docker import api  # noqa: E402
from orchestration.host.runtime import Runtime  # noqa: E402

ME = pwd.getpwuid(os.getuid()).pw_name
CID = "f" * 64

# The stand-in. `ps`
# lists those with the label it is asked for; `inspect` answers them as docker does. `exec`
# says whether it has a terminal, echoes a line of stdin when interactive, and exits 7; `build` keeps its stdin, the context
# (and waits for a signal, with the file `sleep`); `logs` prints on both outputs.
FAKE = f"""#!{sys.executable}
import json, os, signal, sys, time
here = {{here!r}}
with open(here + "/log", "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
state = here + "/containers.json"
cs = json.load(open(state)) if os.path.exists(state) else []
def value(flag):
    return [args[i + 1] for i, a in enumerate(args) if a == flag]
if args[0] == "ps":
    want = [f.split("=", 1)[1] for f in value("--filter")]
    for c in cs:
        if all(c["Config"]["Labels"].get(w.split("=", 1)[0]) == w.split("=", 1)[1] for w in want):
            print(c["Id"])
elif args[:3] == ["inspect", "--type", "container"] or args[:2] == ["inspect", "--format"]:
    found = [c for c in cs if c["Id"] in args[3:] or c["Name"].lstrip("/") in args[3:]]
    if args[1] == "--format":
        print("2026-01-01T00:00:00Z" if found else "")
        sys.exit(0 if found else 1)
    if not found:
        sys.exit("Error response from daemon: No such container: " + args[-1])
    print(json.dumps(found))
elif args[:2] == ["image", "inspect"]:
    print(json.dumps([{{"Id": "sha256:" + "2" * 64, "RepoTags": [args[2]], "Config": {{}}}}]))
elif args[0] == "start":
    pass
elif args[0] == "exec":
    print("tty" if os.isatty(1) else "no tty", flush=True)
    if "--interactive" in args:
        print("read:", sys.stdin.readline().strip(), flush=True)
    sys.exit(7)
elif args[0] == "build":
    signal.signal(signal.SIGTERM, lambda *_: (print("got TERM", flush=True), sys.exit(143)))
    open(here + "/context.tar", "wb").write(sys.stdin.buffer.read())
    print("built", flush=True)
    if os.path.exists(here + "/sleep"):
        time.sleep(30)
elif args[0] == "logs":  # a container's that printed on both outputs in turn, its last line without an end
    for i in range(100):
        os.write(1, b"out %d\\n" % i)
        os.write(2, b"err %d\\n" % i)
    os.write(1, b"the end")
elif args[0] == "rm":
    json.dump([c for c in cs if c["Id"] != args[-1]], open(state, "w"))
elif args[0] == "info":
    print(json.dumps({{"Runtimes": {{"runc": {{}}, "sysbox-runc": {{}}}}, "ServerVersion": "28.0.4"}}))
"""


def engine(here):
    """Docker's API: a create kept as the stand-in keeps its containers, and logged in `api`."""
    def create(name, body):
        with open(here / "api", "a") as f:
            f.write(json.dumps([name, body]) + "\n")
        state = here / "containers.json"
        cs = json.loads(state.read_text()) if state.exists() else []
        cid = CID[:-len(str(len(cs)))] + str(len(cs))
        cs.append({"Id": cid, "Name": "/" + name, "Image": "sha256:" + "1" * 64,
                   "Config": {"Tty": body["Tty"], "Labels": body["Labels"]}, "State": {"Status": "created"}})
        state.write_text(json.dumps(cs))
        return cid
    return fake_engine.serve(create)


def wait_for(path):
    for _ in range(200):
        if path.exists():
            return
        time.sleep(0.05)
    raise AssertionError(f"{path} never came")


@pytest.fixture
def box(short_tmp):
    class Box:
        tmp = short_tmp
        sock = short_tmp / "b.sock"

        def calls(self):
            log = self.tmp / "log"
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

        def ran(self, verb):
            return [c for c in self.calls() if c[0] == verb]

        def created(self):
            """Each create Docker's API got: [name, body]."""
            api = self.tmp / "api"
            return [json.loads(line) for line in api.read_text().splitlines()] if api.exists() else []

    b = Box()
    bin_dir = short_tmp / "bin"
    bin_dir.mkdir()
    (bin_dir / "docker").write_text(FAKE.replace("{here!r}", repr(str(short_tmp))))
    (bin_dir / "docker").chmod(0o755)
    b.bin = bin_dir
    docker_host = engine(short_tmp)
    b.env = {"PATH": os.environ["PATH"], "CLAUDE_SANDBOX_BROKER": str(b.sock), "HOME": str(short_tmp),
             "DOCKER_HOST": docker_host}  # LocalDocker's, in the tests that use it
    proc = subprocess.Popen([sys.executable, "-I", str(BROKER), "--user", ME, "--socket", str(b.sock),
                             "--docker", str(bin_dir / "docker"), "--docker-socket", docker_host.removeprefix("unix://"), "--stage-dir", str(short_tmp / "stage"),
                             "--allow-root", str(short_tmp), "--no-bind"])
    wait_for(b.sock)
    b.op = lambda op, args=None, **io: docker.BrokerDocker(str(b.sock)).op(op, args or {}, **io)
    b.runtime = Runtime(b.env)
    yield b
    proc.terminate()
    proc.wait(10)


def test_a_sandbox_is_created_owned_started_and_streams_its_stdio(box):
    (box.tmp / "w").mkdir()
    cid = box.op("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:an-agent", "interactive": True, "env": {"A": "1"},
                                    "mounts": [{"source": f"{box.tmp}/w", "target": "/workspace"}]})["id"]
    [(name, body)] = box.created()
    assert name == "sandbox-abc123" and body["Labels"] == {"claude-sandbox.owner": str(os.getuid())}
    assert (body["Image"], body["Env"], body["OpenStdin"]) == ("sha256:" + "2" * 64, ["A=1"], True)
    assert body["HostConfig"] == {"NetworkMode": "none", "Binds": [f"{box.tmp}/w:/workspace:rw"], "LogConfig": api.LOG}
    assert box.op("sandbox.start", {"id": cid}) == {} and box.ran("start") == [["start", cid]]
    out = box.tmp / "out"
    with open(out, "wb") as f:
        code = box.op("sandbox.exec", {"id": cid, "command": ["sh"], "interactive": True}, stdin=b"typed\n", stdout=f.fileno())
    assert code == 7 and out.read_text() == "no tty\nread: typed\n"  # the command's own status


def test_STK_11_SBX_60_a_containers_log_has_the_lines_of_both_outputs_in_the_order_of_dockers_log(box):
    """Regression: each output came through a pipe of its own, so that their order was lost, and a line without an end ran into the next."""
    box.op("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:an-agent"})
    said = box.runtime.ask("workload.log", {"name": "sandbox-abc123"})
    assert said.splitlines() == [*(f"{which} {i}" for i in range(100) for which in ("out", "err")), "the end"]


def test_a_terminal_asked_for_is_a_pty_of_the_brokers(box):
    cid = box.op("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:an-agent", "tty": True})["id"]
    out = box.tmp / "out"
    with open(out, "wb") as f:
        assert box.op("sandbox.exec", {"id": cid, "command": ["sh"], "tty": True}, stdout=f.fileno()) == 7
    assert out.read_text().replace("\r", "") == "tty\n"


def test_what_could_reach_the_host_is_refused_and_never_reaches_docker(box):
    import socket as so
    for request in ({"v": 1, "op": "sandbox.create", "args": {"name": "x", "image": "claude-agent:c", "privileged": True}},
                    {"v": 1, "op": "sandbox.create", "args": {"name": "x", "image": "claude-agent:c",
                                                              "mounts": [{"source": "/etc", "target": "/h"}]}},
                    {"v": 1, "op": "sandbox.create", "args": {"name": "x", "image": "alpine"}},
                    {"v": 1, "op": "docker", "args": {"argv": ["run", "--privileged", "alpine"]}},
                    {"argv": ["run", "--privileged"]}):
        c = so.socket(so.AF_UNIX)
        c.connect(str(box.sock))
        c.sendall((json.dumps(request) + "\n").encode())
        answer = json.loads(c.makefile().readline())
        c.close()
        assert answer.get("refused") and answer["error"].startswith("refused"), request
    assert box.calls() == [["image", "inspect", "claude-agent:c"]] and box.created() == [], "but for the look at the image of the one with the mount (SEC-119)"


def test_a_workloads_env_is_on_no_command_line_through_the_broker_or_local_docker(box):
    """#84, SEC-92: `docker create --env NAME=VALUE` put the run's secrets in /proc/<pid>/cmdline (the root
    broker's docker, or your own), which every user on the host may read."""
    secrets = {"NB_SETUP_KEY": "s3cret-key", "SSH_PRIVATE_KEY": "-----BEGIN KEY-----\nabc\n-----END KEY-----\n"}
    for runtime, name in ((box.runtime, "sandbox-abc123"), (local(box), "sandbox-def456")):
        assert runtime.ask("workload.run", {"name": name, "image": "claude-agent:an-agent", "env": secrets}) == name
    assert [body["Env"] for _, body in box.created()] == [[f"{k}={v}" for k, v in secrets.items()]] * 2
    assert box.calls() and not any("s3cret" in a or "BEGIN" in a for argv in box.calls() for a in argv)


def local(box):
    """The runtime port on this user's own docker."""
    return Runtime({**box.env, "PATH": f"{box.bin}:{os.environ['PATH']}", "CLAUDE_SANDBOX_BROKER": ""})


def test_another_users_container_is_not_there(box):
    theirs = docker.LocalDocker({**box.env, "PATH": f"{box.bin}:{os.environ['PATH']}"})
    theirs.owner = 0  # as if another user made it
    theirs.op("sandbox.create", {"name": "sandbox-def456", "image": "claude-agent:an-agent"})
    mine = box.op("sandbox.create", {"name": "sandbox-abc123", "image": "claude-agent:an-agent"})["id"]
    assert box.runtime.ask("workload.remove", {"name": "sandbox-def456"}) is False
    with pytest.raises(NotFound):
        box.runtime.ask("workload.exec", {"name": "sandbox-def456", "command": ["sh"]})
    assert [w["name"] for w in box.runtime.ask("workload.list")] == ["sandbox-abc123"]
    assert box.runtime.ask("workload.remove", {"name": "sandbox-abc123"}) is True
    assert box.ran("rm") == [["rm", "--force", mine]]


BUILDS = """
import json, sys
sys.path.insert(0, sys.argv[1])
from orchestration.host.runtime import Runtime
sys.exit(Runtime().attached("image.build", json.loads(sys.argv[2])))
"""


def test_a_signal_to_who_builds_an_image_reaches_the_docker_that_builds_it(box):
    (box.tmp / "sleep").write_text("")
    p = subprocess.Popen([sys.executable, "-c", BUILDS, str(ROOT / "src"),
                          json.dumps({"name": "claude-agent:an-agent-x", "recipe": "FROM scratch\n"})],
                         env=box.env, stdout=subprocess.PIPE, text=True)
    assert p.stdout.readline() == "built\n"
    p.send_signal(signal.SIGTERM)
    out, _ = p.communicate(timeout=20)
    assert p.returncode == 143 and out == "got TERM\n"


def test_a_build_context_is_packed_by_the_client_as_dockerignore_says(box):
    ctx = box.tmp / "ctx"
    (ctx / "pages/node_modules").mkdir(parents=True)
    (ctx / "src").mkdir()
    (ctx / "Dockerfile").write_text("FROM scratch\n")
    (ctx / ".dockerignore").write_text("pages/\n**/*.pem\n")
    (ctx / "src/app.py").write_text("print(1)\n")
    (ctx / "src/key.pem").write_text("secret\n")
    (ctx / "src/etc").symlink_to("/etc")
    assert box.runtime.ask("image.build", {"name": "claude-agent:an-agent-x", "context": str(ctx), "args": {"AGENT": "an-agent"}})["exit"] == 0
    # The broker labels the image its caller's (claude-sandbox.owner), as a container it creates.
    [build] = box.ran("build")
    assert build[:4] == ["build", "--tag", "claude-agent:an-agent-x", "--label"]
    assert build[4].startswith("claude-sandbox.owner=") and build[5:] == ["--build-arg", "AGENT=an-agent", "-"]
    with tarfile.open(fileobj=io.BytesIO((box.tmp / "context.tar").read_bytes())) as tar:
        members = {m.name: m for m in tar.getmembers()}
    assert set(members) == {".dockerignore", "Dockerfile", "src", "src/app.py", "src/etc"}
    assert members["src/etc"].issym()  # a link, never what it points to


def test_the_port_answers_over_the_broker_and_says_its_refusals(box):
    assert box.runtime.ask("runtime.info")["nested_containers"] is True
    with pytest.raises(NotFound, match="no such container"):
        box.runtime.ask("workload.inspect", {"name": "nobody"})
    with pytest.raises(Refused, match="claude-sandbox.service"):  # the broker's own refusal
        box.runtime.ask("workload.run", {"name": "x", "image": "claude-agent:c", "labels": {"claude-sandbox.service": "agent"}})


def test_the_broker_and_local_docker_send_docker_the_same(box):
    """The same workload, through the broker and as this user's own docker: one create, but that the broker names the image it looked at by its ID (SEC-119)."""
    workload = {"name": "sandbox-abc123", "image": "claude-agent:an-agent", "features": ["tun", "kvm"],
                "env": {"A": "1"}, "cleanup": True, "host_services": True}
    for runtime in (box.runtime, local(box)):
        runtime.ask("workload.run", workload)
    via_broker, via_local = box.created()
    assert (via_broker[1].pop("Image"), via_local[1].pop("Image")) == ("sha256:" + "2" * 64, "claude-agent:an-agent")
    assert via_broker == via_local and via_broker[1]["Env"] == ["A=1"]


def test_a_user_the_broker_is_not_for_is_turned_away(short_tmp):
    if os.getuid() == 0:
        pytest.skip("root is the broker's user here")
    sock = short_tmp / "root.sock"
    proc = subprocess.Popen([sys.executable, "-I", str(BROKER), "--user", "root", "--socket", str(sock),
                             "--docker", "/bin/false", "--stage-dir", str(short_tmp / "stage"), "--no-bind"])
    try:
        wait_for(sock)
        with pytest.raises(docker.DockerFailed, match="refused this user"):
            docker.BrokerDocker(str(sock)).op("host.info", {})
    finally:
        proc.terminate()
        proc.wait(10)


def test_connect_picks_the_broker_where_its_socket_is_and_says_so(box, tmp_path):
    assert docker.connect(box.env).describe() == f"the broker at {box.sock}"
    assert isinstance(docker.connect({**box.env, "CLAUDE_SANDBOX_BROKER": ""}), docker.LocalDocker)
    assert isinstance(docker.connect({"CLAUDE_SANDBOX_BROKER": str(tmp_path / "none")}), docker.LocalDocker)
