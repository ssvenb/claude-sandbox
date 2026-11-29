"""src/broker/broker.py (#154): what the broker runs for the service user, and what it refuses.
Docker itself is stood in for: each test sees the argv the broker would hand it."""
import importlib.util
import os
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "broker.py"
spec = importlib.util.spec_from_file_location("broker", SRC)
broker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(broker)

ME = os.getuid()
CID = "c" * 64


class Recorded(broker.Request):
    """A request whose docker calls are recorded, not run. `containers`: what `ps` lists as ours."""

    def __init__(self, argv, roots, env=None, containers=None):
        devnull = os.open(os.devnull, os.O_RDWR)
        b = broker.Broker({ME}, broker.Sources(roots), docker="docker", stage_dir="/nonexistent", binding=False)
        super().__init__(b, None, ME, argv, env or {}, (devnull, devnull, devnull))
        self.calls, self.containers = [], containers or {}

    def capture(self, args):  # the broker's own lookups, not what it runs for the caller
        if args[0] == "ps":
            return "".join(f"{cid} {name}\n" for name, cid in self.containers.items())
        return ""

    def call(self, args, stdin=None, stdout=None, started=None):
        self.calls.append(args)
        if args[0] == "create":
            os.write(stdout, f"{CID}\n".encode())
        return 0

    def check(self):
        try:
            return self.dispatch()
        finally:
            os.close(self.stdin)


def run(argv, tmp_path, **kw):
    r = Recorded(argv, [str(tmp_path)], **kw)
    code = r.check()
    return code, r.calls


def refused(argv, tmp_path, match=None, **kw):
    with pytest.raises(broker.Refused, match=match):
        Recorded(argv, [str(tmp_path)], **kw).check()


# --- run: what passes ---------------------------------------------------------------------------

def test_run_is_create_and_start_labelled_with_the_callers_uid(tmp_path):
    (tmp_path / "w").mkdir()
    code, calls = run(["run", "-it", "--rm", "-e", "A=1", "-v", f"{tmp_path}/w:/workspace", "--name", "sandbox-abc123",
                       "--add-host=host.docker.internal:host-gateway", "claude-agent:claude-x", "sh", "-c", "--privileged"],
                      tmp_path)
    assert code == 0
    assert calls == [
        ["create", "--interactive", "--tty", "--rm", "--env=A=1", f"--volume={tmp_path}/w:/workspace:rw",
         "--name=sandbox-abc123", "--add-host=host.docker.internal:host-gateway",
         "--label", f"claude-sandbox.owner={ME}", "claude-agent:claude-x", "sh", "-c", "--privileged"],
        ["start", "--attach", "--interactive", CID]]


def test_the_plugins_capabilities_pass(tmp_path):
    # netbird's tun, permissions' kvm and Sysbox, VS Code's hardening, agent-workspace's cleanup.
    code, calls = run(["run", "--cap-add=NET_ADMIN", "--device=/dev/net/tun", "--device", "/dev/kvm",
                       "--runtime=sysbox-runc", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                       "--network", "none", "--pull", "never", "--user", "0", "--entrypoint", "find", "--init",
                       "-p", "127.0.0.1::3000", "img"], tmp_path)
    assert code == 0 and calls[0][:-3] == [
        "create", "--cap-add=NET_ADMIN", "--device=/dev/net/tun", "--device=/dev/kvm", "--runtime=sysbox-runc",
        "--cap-drop=ALL", "--security-opt=no-new-privileges", "--network=none", "--pull=never", "--user=0",
        "--entrypoint=find", "--init", "--publish=127.0.0.1::3000"]


def test_a_bare_env_name_is_the_callers_value_and_an_unset_one_is_left_out(tmp_path):
    _, calls = run(["run", "-e", "WEB_SOCKET", "-e", "UNSET", "img"], tmp_path, env={"WEB_SOCKET": "/s/sock"})
    assert calls[0][1] == "--env=WEB_SOCKET=/s/sock" and not any("UNSET" in a for a in calls[0])


def test_detached_run_starts_it_and_prints_its_id(tmp_path):
    r = Recorded(["run", "-d", "--rm", "img"], [str(tmp_path)])
    rd, wr = os.pipe()
    r.stdout = wr
    assert r.check() == 0
    os.close(wr)
    assert os.read(rd, 100).decode() == f"{CID}\n"
    assert [c for c in r.calls] == [["create", "--rm", "--label", f"claude-sandbox.owner={ME}", "img"], ["start", CID]]


def test_a_read_only_source_is_mounted_read_only_whatever_was_asked(tmp_path):
    certs = tmp_path / "certs"
    certs.mkdir()
    r = Recorded(["run", "-v", f"{certs}:/opt/ca-certs", "img"], [])
    r.broker.sources = broker.Sources([], read_only=[str(certs)])
    r.check()
    assert f"--volume={certs}:/opt/ca-certs:ro" in r.calls[0]


# --- run: what is refused -----------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ["--privileged"], ["--network", "host"], ["--net=host"], ["--network=container:x"], ["--pid", "host"],
    ["--ipc=host"], ["--uts", "host"], ["--userns", "host"], ["--cgroupns", "host"],
    ["--security-opt", "seccomp=unconfined"], ["--security-opt", "apparmor=unconfined"],
    ["--security-opt", "label=disable"], ["--runtime", "io.containerd.runc.v2"], ["--cap-add", "SYS_ADMIN"],
    ["--cap-add=ALL"], ["--device", "/dev/sda"], ["--device=/dev/kvm:/dev/kvm"], ["--mount", "type=bind,src=/,dst=/h"],
    ["--volumes-from", "other"], ["-v", "named:/data"], ["--label", "claude-sandbox.owner=0"], ["--env-file", "/etc/x"],
    ["-p", "0.0.0.0:80:80"], ["-p", "22:22"], ["--group-add", "0"], ["--sysctl", "kernel.x=1"], ["--add-host=x:$(id)"],
    ["--name", "../x"], ["-e", "-x=1"], ["--rm=false"], ["-H", "tcp://x"],
])
def test_run_refuses_what_could_reach_the_host(tmp_path, args):
    refused(["run", *args, "img"], tmp_path)


def test_global_options_and_unknown_commands_are_refused(tmp_path):
    refused(["-H", "unix:///x", "ps"], tmp_path, "docker -H")
    for verb in (["cp", "x:/", "/"], ["volume", "create"], ["network", "create", "x"], ["commit", "x"],
                 ["image", "rm", "x"], ["load"], ["plugin", "install", "x"], ["__init__"], ["image", "__class__"]):
        refused(verb, tmp_path, "docker")


def test_a_mount_from_outside_the_roots_is_refused(tmp_path):
    refused(["run", "-v", "/etc:/etc", "img"], tmp_path, "outside the directories")
    refused(["run", "-v", "/:/host", "img"], tmp_path, "outside the directories")


@pytest.mark.parametrize("source", ["w/../w", "./w", "w//x", "w/."])
def test_a_relative_or_unnormalized_source_is_refused(tmp_path, source):
    (tmp_path / "w/x").mkdir(parents=True)
    path = source if source.startswith(".") else f"{tmp_path}/{source}"
    refused(["run", "-v", f"{path}:/w", "img"], tmp_path)


def test_a_symlinked_source_or_a_symlink_on_its_way_is_refused(tmp_path):
    (tmp_path / "real/sub").mkdir(parents=True)
    (tmp_path / "link").symlink_to(tmp_path / "real")
    (tmp_path / "etc").symlink_to("/etc")
    refused(["run", "-v", f"{tmp_path}/link:/w", "img"], tmp_path, "symlink")
    refused(["run", "-v", f"{tmp_path}/link/sub:/w", "img"], tmp_path, "symlink")
    refused(["run", "-v", f"{tmp_path}/etc:/w", "img"], tmp_path, "symlink")


def test_a_source_not_the_callers_is_refused(tmp_path):
    # The roots themselves are root's: /tmp is, and so is what root owns under it.
    r = Recorded(["run", "-v", "/tmp:/w", "img"], ["/tmp"])
    if os.stat("/tmp").st_uid == ME:
        pytest.skip("this user owns /tmp")
    with pytest.raises(broker.Refused, match="not yours"):
        r.check()


def test_a_missing_source_is_refused(tmp_path):
    refused(["run", "-v", f"{tmp_path}/nope:/w", "img"], tmp_path, "No such file")


def test_the_source_checked_is_the_one_staged_whatever_is_swapped_in_after(tmp_path):
    """open_nofollow's descriptor is the directory that was checked: renamed away and replaced by
    a symlink to /etc, it is still that directory."""
    (tmp_path / "w").mkdir()
    (tmp_path / "w/mine").write_text("mine")
    fd, _ = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", ME)
    try:
        os.rename(tmp_path / "w", tmp_path / "away")
        (tmp_path / "w").symlink_to("/etc")
        assert os.listdir(f"/proc/self/fd/{fd}") == ["mine"]
    finally:
        os.close(fd)


# --- on the caller's own containers -------------------------------------------------------------

def test_exec_rm_inspect_port_and_logs_act_on_the_callers_own_containers_by_id(tmp_path):
    mine = {"sandbox-abc123": "a" * 64}
    for argv, expected in [
        (["exec", "-i", "-u", "1000:1000", "-w", "/workspace", "sandbox-abc123", "python3", "-"],
         ["exec", "--interactive", "--user=1000:1000", "--workdir=/workspace", "a" * 64, "python3", "-"]),
        (["rm", "-f", "sandbox-abc123"], ["rm", "--force", "a" * 64]),
        (["inspect", "-f", "{{.Image}}", "sandbox-abc123"], ["inspect", "--type=container", "--format={{.Image}}", "a" * 64]),
        (["port", "sandbox-abc123", "3000/tcp"], ["port", "a" * 64, "3000/tcp"]),
        (["logs", "-f", "sandbox-abc123"], ["logs", "--follow", "a" * 64]),
        (["stop", "aaaaaaaa"], ["stop", "a" * 64]),
    ]:
        code, calls = run(argv, tmp_path, containers=mine)
        assert (code, calls) == (0, [expected]), argv


def test_another_users_container_is_no_such_container(tmp_path):
    for argv in (["exec", "other", "sh"], ["inspect", "other"], ["port", "other"], ["logs", "other"], ["stop", "other"]):
        with pytest.raises(broker.NoSuchContainer):
            Recorded(argv, [str(tmp_path)], containers={"sandbox-abc123": "a" * 64}).check()
    code, calls = run(["rm", "-f", "other", "sandbox-abc123"], tmp_path, containers={"sandbox-abc123": "a" * 64})
    assert code == 1 and calls == [["rm", "--force", "a" * 64]]


def test_exec_refuses_privileged(tmp_path):
    refused(["exec", "--privileged", "sandbox-abc123", "sh"], tmp_path, "--privileged",
            containers={"sandbox-abc123": "a" * 64})


def test_ps_lists_the_callers_own_containers_alone(tmp_path):
    _, calls = run(["ps", "-q", "--filter", "name=x"], tmp_path)
    assert calls == [["ps", "--quiet", "--filter=name=x", f"--filter=label=claude-sandbox.owner={ME}"]]


# --- build and images ---------------------------------------------------------------------------

def test_build_takes_its_context_on_stdin_with_our_tags_and_labels(tmp_path):
    code, calls = run(["build", "-q", "-t", "claude-agent:claude-1a2b", "--label", "claude-sandbox.inputs=d",
                       "--build-arg", "AGENT=claude", "--build-arg", "X", "-"], tmp_path, env={"X": "1"})
    assert code == 0 and calls == [["build", "--quiet", "--tag=claude-agent:claude-1a2b",
                                    "--label=claude-sandbox.inputs=d", "--build-arg=AGENT=claude", "--build-arg=X=1", "-"]]
    assert run(["build", "-t", "claude-sandbox-vscode", "-"], tmp_path)[0] == 0


@pytest.mark.parametrize("args", [
    ["--allow", "security.insecure", "-"], ["--allow=network.host", "-"], ["--network", "host", "-"],
    ["--security-opt", "seccomp=unconfined", "-"], ["-f", "/etc/shadow", "-"], ["--secret", "id=x,src=/root/x", "-"],
    ["--ssh", "default", "-"], ["-t", "ubuntu:latest", "-"], ["-t", "nginx", "-"], ["."], ["/"], [],
    ["--output", "type=local,dest=/etc", "-"], ["--build-context", "x=/", "-"], ["-t", "x", "--iidfile", "/etc/x", "-"],
])
def test_build_refuses_entitlements_paths_and_other_images_tags(tmp_path, args):
    refused(["build", *args], tmp_path)


def test_images_inspect_prune_info_and_version_pass(tmp_path):
    for argv, expected in [
        (["images", "-q", "claude-agent"], ["images", "--quiet", "claude-agent"]),
        (["image", "inspect", "--format", "{{.Id}}", "claude-agent:x"], ["image", "inspect", "--format={{.Id}}", "claude-agent:x"]),
        (["image", "prune", "-f"], ["image", "prune", "--force"]),
        (["info", "--format", "{{.Runtimes}}"], ["info", "--format={{.Runtimes}}"]),
        (["version"], ["version"]),
    ]:
        assert run(argv, tmp_path) == (0, [expected]), argv
    refused(["image", "prune", "-a", "-f"], tmp_path)


# --- the stage directory ------------------------------------------------------------------------

def test_the_stage_directory_is_made_root_only_and_emptied(tmp_path):
    stage = tmp_path / "stage"
    (stage / "old").mkdir(parents=True)
    stage.chmod(0o755)
    broker.Broker({ME}, broker.Sources([]), stage_dir=str(stage)).prepare()
    assert os.listdir(stage) == [] and stage.stat().st_mode & 0o777 == 0o700


def test_a_mount_that_would_not_go_is_left_there_never_emptied(tmp_path, monkeypatch):
    """Should unmounting fail, the staged path is still the caller's directory: removing it as a
    tree would delete their files through it. Only empty directories and files are removed."""
    stage = tmp_path / "stage"
    (stage / "req/1").mkdir(parents=True)
    (stage / "req/1/the-users-file").write_text("keep me")  # as if 1 were still their directory, mounted
    (stage / "req/2").mkdir()
    monkeypatch.setattr(broker, "unbind", lambda target: None)  # the unmount failing
    broker.release(str(stage / "req"))
    assert (stage / "req/1/the-users-file").read_text() == "keep me"
    assert not (stage / "req/2").exists()


def test_releasing_twice_at_once_is_harmless(tmp_path):
    st = broker.Stage(str(tmp_path))
    st.dir = str(tmp_path / "req")
    os.mkdir(st.dir)
    st.release()
    st.release()
    assert os.listdir(tmp_path) == []


@pytest.mark.skipif(os.getuid() != 0, reason="bind mounts need root")
def test_a_staged_mount_is_the_checked_directory_and_goes_with_the_request(tmp_path):
    (tmp_path / "w").mkdir()
    (tmp_path / "w/mine").write_text("mine")
    stage = broker.Stage(str(tmp_path / "stage"))
    os.mkdir(tmp_path / "stage", 0o700)
    fd, _ = broker.Sources([str(tmp_path)]).open(f"{tmp_path}/w", 0)
    target = stage.add(fd, f"{tmp_path}/w")
    os.close(fd)
    assert os.listdir(target) == ["mine"]
    stage.release()
    assert os.listdir(tmp_path / "stage") == []


# --- what claude-sandbox itself asks for ---------------------------------------------------------

def test_vs_codes_container_passes_as_agent_workspace_starts_it(tmp_path, monkeypatch):
    """plugins/agent-workspace/host/vscode.py's `docker run`, as it is: its mounts, its hardening,
    the variables it passes by name."""
    vscode_spec = importlib.util.spec_from_file_location(
        "vscode", SRC.parents[2] / "plugins/agent-workspace/host/vscode.py")
    vscode = importlib.util.module_from_spec(vscode_spec)
    vscode_spec.loader.exec_module(vscode)
    for d in ("mirrors", "store", "sockets"):
        (tmp_path / d).mkdir()
    env = {"WEB_SOCKET": f"{tmp_path}/sockets/socket", "WEB_BASE": "/plugins/agent-workspace"}
    monkeypatch.setattr(os, "environ", {**os.environ, **env})
    argv = vscode.run(str(tmp_path / "mirrors"), str(tmp_path / "store"))[1:]
    r = Recorded(argv, [str(tmp_path), str(vscode.HERE.parents[2])], env=env)
    if os.stat(vscode.HERE).st_uid != ME:
        pytest.skip("this checkout is not this user's")
    assert r.check() == 0
    assert f"--env=WEB_SOCKET={tmp_path}/sockets/socket" in r.calls[0] and "--cap-drop=ALL" in r.calls[0]
