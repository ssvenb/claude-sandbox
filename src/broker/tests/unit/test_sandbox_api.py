"""src/broker/sandbox_api.py (#156): the typed requests the broker and LocalDocker take, and the
Docker request both build from them: sandbox.create's body for Docker's API, the other ops' argv."""
import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("sandbox_api", Path(__file__).resolve().parents[2] / "sandbox_api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

# What claude-sandbox sends: the run's sandbox with every plugin's part (vpn, permissions,
# the mounts), VS Code's container, dev-server's demo, vs-code's cleanup.
SANDBOX = {"name": "sandbox-abc123", "image": "claude-agent:claude-1a2b", "interactive": True, "tty": True,
           "remove": True, "host_gateway": True, "features": ["tun", "kvm", "sysbox"],
           "env": {"RUN_ID": "abc123", "NB_SETUP_KEY": "k"},
           "mounts": [{"source": "/home/u/.agent-workspaces/r-abc123", "target": "/workspace"},
                      {"source": "/tmp/sandbox-credentials-x/credentials", "target": "/run/credentials", "readonly": True}]}
VSCODE = {"name": "claude-sandbox-vscode-1000-abc123", "image": "claude-sandbox-vscode", "remove": True, "init": True,
          "user": "1000:1000", "drop_capabilities": True, "env": {"HOME": "/data"}, "network": "none",
          "mounts": [{"source": "/home/u/.local/share/claude-sandbox/vscode/abc123/data", "target": "/data"},
                     {"source": "/home/u/.local/share/claude-sandbox/vscode/abc123/settings.json",
                      "target": "/data/data/User/settings.json", "readonly": True}],
          "command": ["python3", "/opt/vscode/vscode.py", "--serve"]}
DEMO = {"name": "sandbox-demo-abc123", "image": "sha256:" + "a" * 64, "remove": True,
        "entrypoint": "/opt/plugins/dev-server/bin/demo-server", "ports": [{"container": 5173, "host_ip": "0.0.0.0"}],
        "mounts": [{"source": "/home/u/m", "target": "/workspace"}]}
CLEANUP = {"name": "sandbox-cleanup-abc123", "image": "b" * 12, "network": "none", "user": "0", "entrypoint": "find",
           "command": ["/mirror", "-mindepth", "1", "-delete"], "remove": True,
           "mounts": [{"source": "/home/u/m", "target": "/mirror"}]}


@pytest.mark.parametrize("request_", [SANDBOX, VSCODE, DEMO, CLEANUP])
def test_what_claude_sandbox_sends_is_accepted(request_):
    api.check("sandbox.create", request_)


@pytest.mark.parametrize("change, why", [
    ({"privileged": True}, "unknown field 'privileged'"),
    ({"network": "host"}, "network 'host'"),
    ({"pid": "host"}, "unknown field"),
    ({"features": ["sys_admin"]}, "feature 'sys_admin'"),
    ({"image": "ubuntu:latest"}, "image 'ubuntu:latest'"),
    ({"image": "alpine"}, "image"),
    ({"ports": [{"container": 80, "host_port": 80}]}, "host port 80"),
    ({"ports": [{"container": 80, "host_ip": "0.0.0.0", "extra": 1}]}, "unknown field 'extra'"),
    ({"mounts": [{"source": "relative", "target": "/x"}]}, "path 'relative'"),
    ({"mounts": [{"source": "/a:/b", "target": "/x"}]}, "without ':'"),
    ({"mounts": [{"source": "/a", "target": "/x", "propagation": "shared"}]}, "unknown field"),
    ({"labels": {"com.example": "x"}}, "only claude-sandbox"),
    ({"labels": {"claude-sandbox.owner": "0"}}, "the broker's own"),
    ({"env": {"-e": "x"}}, "environment variable '-e'"),
    ({"env": {"A": 1}}, "the value of A"),
    ({"name": "--privileged"}, "name"),
    ({"user": "0 --privileged"}, "user"),
    ({"command": "sh -c x"}, "not a list"),
    ({"interactive": "yes"}, "not true or false"),
])
def test_what_could_reach_the_host_is_refused(change, why):
    with pytest.raises(api.Refused, match=why):
        api.check("sandbox.create", {**SANDBOX, **change})


def test_unknown_ops_versions_and_fields_are_refused():
    for data, why in [({"v": 1, "op": "volume.create", "args": {}}, "no operation"),
                      ({"v": 2, "op": "host.info", "args": {}}, "API version 2"),
                      ({"v": 1, "op": "host.info", "args": {}, "argv": ["run"]}, "not a request"),
                      ({"v": 1, "op": "sandbox.exec", "args": {"id": "x", "command": ["sh"], "privileged": True}},
                       "unknown field 'privileged'"),
                      ({"v": 1, "op": "image.build", "args": {"tag": "nginx"}}, "image tag 'nginx'"),
                      ({"v": 1, "op": "image.build", "args": {"tag": "claude-agent:x", "allow": ["security.insecure"]}},
                       "unknown field 'allow'"),
                      ({"v": 1, "op": "image.prune", "args": {}}, "no operation"),  # image.remove's, of old images alone
                      ({"v": 1, "op": "image.remove", "args": {"ids": ["claude-agent:x"]}}, "image id"),
                      ({"v": 1, "op": "image.remove", "args": {"ids": ["a" * 12], "force": True}}, "unknown field")]:
        with pytest.raises(api.Refused, match=why):
            api.parse_request(data)


def test_a_create_is_a_body_for_dockers_api_owned_by_the_caller():
    full = {**SANDBOX, **VSCODE, "features": sorted(api.FEATURES), "ports": [{"container": 1, "host_port": 2000}],
            "workdir": "/w", "entrypoint": "/e", "labels": {"claude-sandbox.run": "abc123"}, "network": "bridge"}
    body = api.create_body(api.check("sandbox.create", full), 1000)
    assert body["Labels"] == {"claude-sandbox.owner": "1000", "claude-sandbox.run": "abc123"}
    assert body["Image"] == "claude-sandbox-vscode" and body["Cmd"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert body["Entrypoint"] == ["/e"] and body["User"] == "1000:1000" and body["WorkingDir"] == "/w"
    assert body["Tty"] and body["OpenStdin"] and body["StdinOnce"] and body["Env"] == ["HOME=/data"]  # as `create -i`
    host = body["HostConfig"]
    assert host["NetworkMode"] == "bridge" and host["AutoRemove"] and host["Init"]
    assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
    assert host["ExtraHosts"] == ["host.docker.internal:host-gateway"]
    assert body["ExposedPorts"] == {"1/tcp": {}} and host["PortBindings"] == {"1/tcp": [{"HostIp": "127.0.0.1", "HostPort": "2000"}]}
    assert set(host) <= {"NetworkMode", "Binds", "PortBindings", "CapAdd", "Devices", "Runtime", "ExtraHosts", "CapDrop",
                         "SecurityOpt", "AutoRemove", "Init"}  # never Privileged, PidMode, …


def test_a_plain_create_leaves_dockers_defaults_be():
    body = api.create_body(api.check("sandbox.create", {"name": "x", "image": "claude-agent:c"}), 1)
    assert "Cmd" not in body and "Entrypoint" not in body and "User" not in body
    assert body["HostConfig"] == {"NetworkMode": "bridge", "Binds": [], "PortBindings": {}}


def test_env_values_go_in_the_body_as_they_are():
    """#84: no argv, so a value is never a flag and a multi-line one (an SSH key) stays whole."""
    a = api.check("sandbox.create", {**CLEANUP, "env": {"X": "--privileged", "K": "-----BEGIN\nkey\n"}})
    assert api.create_body(a, 1)["Env"] == ["X=--privileged", "K=-----BEGIN\nkey\n"]


def test_features_are_their_host_config():
    a = api.check("sandbox.create", {**CLEANUP, "features": ["tun", "kvm", "sysbox", "net_admin"]})
    host = api.create_body(a, 1)["HostConfig"]
    assert host["CapAdd"] == ["NET_ADMIN"] and host["Runtime"] == "sysbox-runc"
    assert [d["PathOnHost"] for d in host["Devices"]] == ["/dev/net/tun", "/dev/kvm"]


def test_an_ipv6_port_and_one_docker_picks():
    a = api.check("sandbox.create", {**DEMO, "ports": [{"container": 5173, "host_ip": "::1"}]})
    assert api.create_body(a, 1)["HostConfig"]["PortBindings"] == {"5173/tcp": [{"HostIp": "::1", "HostPort": ""}]}


def test_staged_sources_stand_in_for_the_requested_ones():
    a = api.check("sandbox.create", SANDBOX)
    binds = api.create_body(a, 1, sources=["/run/b/1", "/run/b/2"])["HostConfig"]["Binds"]
    assert binds == ["/run/b/1:/workspace:rw", "/run/b/2:/run/credentials:ro"]


def test_an_exec_takes_no_env():
    """It would be a `docker exec --env NAME=VALUE` argv, there for every user to read (#84)."""
    with pytest.raises(api.Refused, match="unknown field 'env'"):
        api.check("sandbox.exec", {"id": "x", "command": ["sh"], "env": {"A": "1"}})


def test_only_a_unix_socket_is_dockers_api():
    assert api.unix_socket("unix:///run/user/1000/docker.sock") == "/run/user/1000/docker.sock"
    with pytest.raises(api.DockerFailed, match="unix socket"):
        api.unix_socket("tcp://10.0.0.1:2376")


def test_the_engine_answers_an_id_or_its_message(short_tmp):
    import json
    import socket
    import threading
    sock = str(short_tmp / "d.sock")
    server = socket.socket(socket.AF_UNIX)
    server.bind(sock)
    server.listen()
    got = []

    def answer(status, payload):
        c, _ = server.accept()
        data = b""
        while b"\r\n\r\n" not in data:
            data += c.recv(65536)
        head, _, rest = data.partition(b"\r\n\r\n")
        length = int(next(it.split(b":")[1] for it in head.split(b"\r\n") if it.lower().startswith(b"content-length")))
        while len(rest) < length:
            rest += c.recv(65536)
        got.append((head.split(b"\r\n")[0].decode(), json.loads(rest)))
        body = json.dumps(payload).encode()
        c.sendall(f"HTTP/1.1 {status} X\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body)
        c.close()

    t = threading.Thread(target=lambda: (answer(201, {"Id": "c1", "Warnings": []}),
                                         answer(404, {"message": "No such image: claude-agent:x"})))
    t.start()
    assert api.engine_create(sock, "sandbox-x", {"Env": ["A=1"]}) == "c1"
    with pytest.raises(api.DockerFailed, match="No such image"):
        api.engine_create(sock, "sandbox-y", {})
    t.join()
    assert got[0] == ("POST /v1.41/containers/create?name=sandbox-x HTTP/1.1", {"Env": ["A=1"]})
    with pytest.raises(api.DockerFailed, match="does not answer"):
        api.engine_create(str(short_tmp / "none.sock"), "x", {})


def test_the_other_ops_argv_carry_only_flags_of_the_fixed_list():
    argvs = [api.exec_argv(api.check("sandbox.exec", {"id": "x", "command": ["sh", "--privileged"], "user": "0",
                                                      "workdir": "/w", "interactive": True, "tty": True}), "c"),
             api.start_argv(api.check("sandbox.start", {"id": "x", "attach": True, "interactive": True}), "c"),
             api.stop_argv(api.check("sandbox.stop", {"id": "x", "timeout": 3}), "c"),
             api.remove_argv(api.check("sandbox.remove", {"id": "x", "force": True}), "c"),
             api.logs_argv(api.check("sandbox.logs", {"id": "x", "follow": True, "tail": 5}), "c"),
             api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "build_args": {"A": "1"}, "quiet": True,
                                                      "labels": {"claude-sandbox.i": "d"}, "target": "t", "pull": True}), 7),
             api.images_argv(api.check("image.list", {"built": True})),
             api.list_argv(7, api.check("sandbox.list", {"labels": {"claude-sandbox.run": "r"}})),
             api.images_argv(api.check("image.list", {"reference": "claude-agent"}))]
    for argv in argvs:
        options = argv[:argv.index("c")] if "c" in argv else argv  # an exec's command comes after its container
        assert {o for o in options if o.startswith("-") and o != "-"} <= api.FLAGS, argv
    assert "--privileged" not in api.FLAGS and "--env" not in api.FLAGS


def test_the_other_ops_argv():
    assert api.exec_argv(api.check("sandbox.exec", {"id": "x", "command": ["sh"], "user": "0", "interactive": True}),
                         "c") == ["exec", "--user", "0", "--interactive", "c", "sh"]
    assert api.start_argv(api.check("sandbox.start", {"id": "x", "attach": True, "interactive": True}), "c") == [
        "start", "--attach", "--interactive", "c"]
    assert api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "build_args": {"A": "1"},
                                                    "labels": {"claude-sandbox.inputs": "d"}})) == [
        "build", "--tag", "claude-agent:x", "--label", "claude-sandbox.inputs=d", "--build-arg", "A=1", "-"]
    # INST-133: on the newest base images; the builder's uid its owner, as a container's.
    assert api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "pull": True}), 7) == [
        "build", "--pull", "--tag", "claude-agent:x", "--label", "claude-sandbox.owner=7", "-"]
    assert api.images_argv(api.check("image.list", {"built": True})) == [
        "images", "--quiet", "--no-trunc", "--filter", "label=claude-sandbox.inputs"]
    assert api.list_argv(7, api.check("sandbox.list", {}))[-2:] == ["--filter", "label=claude-sandbox.owner=7"]


def test_dockers_json_is_cut_down_to_the_api():
    c = api.container({"Id": "c1", "Name": "/sandbox-x", "Image": "sha256:i", "State": {"Status": "running", "Running": True},
                       "Config": {"Labels": {"a": "b"}, "Env": ["SECRET=1"]},
                       "NetworkSettings": {"Ports": {"5173/tcp": [{"HostIp": "127.0.0.1", "HostPort": "49153"}], "22/tcp": None}},
                       "Mounts": [{"Source": "/home/u/x", "Destination": "/workspace"}]})
    assert c == {"id": "c1", "name": "sandbox-x", "image": "sha256:i", "state": "running", "running": True, "started": "",
                 "labels": {"a": "b"}, "mounts": ["/workspace"],
                 "ports": [{"container": 5173, "proto": "tcp", "host_ip": "127.0.0.1", "host_port": 49153}]}
    assert api.info({"Runtimes": {"runc": {}, "sysbox-runc": {}}, "ServerVersion": "27"}) == {
        "runtimes": ["runc", "sysbox-runc"], "version": "27"}


def test_image_remove_removes_only_images_the_sandboxs_run_built_the_callers_or_no_ones():
    """INST-135, INST-136: never one built by hand or another user's; never forced, so never one a
    container uses (docker refuses it); one that fails stops none of the others."""
    def img(n, **labels):
        return {"Id": f"sha256:{n * 64}", "Config": {"Labels": labels}}
    images = {"a" * 12: img("a", **{api.INPUTS: "d", api.OWNER: "7"}),          # the caller's
              "b" * 12: img("b", **{api.INPUTS: "d"}),                          # no one's: an earlier build's
              "c" * 12: img("c", **{api.INPUTS: "d", api.OWNER: "8"}),          # another user's
              "d" * 12: img("d"),                                               # built by hand
              "e" * 12: img("e", **{api.INPUTS: "d", api.OWNER: "7"})}          # a container uses it

    class Recorded(api.Executor):
        owner, calls = 7, []

        def run(self, argv):
            self.calls.append(argv)
            if argv[:2] == ["image", "inspect"]:
                if argv[2] not in images:
                    raise api.DockerFailed("No such image")
                return json.dumps([images[argv[2]]])
            if argv == ["rmi", "sha256:" + "e" * 64]:
                raise api.DockerFailed("conflict: image is being used by stopped container")
            return ""
    r = Recorded()
    assert r.execute("image.remove", {"ids": ["a" * 12, "b" * 12, "c" * 12, "d" * 12, "e" * 12, "f" * 12]}) == {
        "removed": ["sha256:" + "a" * 64, "sha256:" + "b" * 64]}
    assert [c for c in r.calls if c[0] == "rmi"] == [["rmi", "sha256:" + n * 64] for n in "abe"]


def test_SEC_92_a_refused_environment_value_is_not_repeated():
    """SEC-92: a container's environment is secret: the refusal names the variable, never its value."""
    with pytest.raises(api.Refused) as refused:
        api.check("sandbox.create", {"name": "x", "image": "claude-agent", "env": {"TOKEN": "hunter2\0"}})
    assert "TOKEN" in str(refused.value) and "hunter2" not in str(refused.value)
