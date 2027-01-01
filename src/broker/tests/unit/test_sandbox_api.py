"""src/broker/sandbox_api.py (#156): the typed requests the broker and LocalDocker take, and the
Docker request both build from them: sandbox.create's body for Docker's API, the other ops' argv."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("sandbox_api", Path(__file__).resolve().parents[2] / "sandbox_api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

# What claude-sandbox sends: the run's sandbox with every plugin's part (vpn, permissions,
# the mounts), a plugin's page server, a plugin's demo, a plugin's cleanup.
SANDBOX = {"name": "sandbox-abc123", "image": "claude-agent:an-agent-1a2b", "interactive": True, "tty": True,
           "remove": True, "host_gateway": True, "features": ["tun", "kvm", "sysbox"],
           "env": {"RUN_ID": "abc123", "NB_SETUP_KEY": "k"},
           "mounts": [{"source": "/home/u/.agent-workspaces/r-abc123", "target": "/workspace"},
                      {"source": "/tmp/sandbox-credentials-x/credentials", "target": "/run/credentials", "readonly": True}]}
VSCODE = {"name": "claude-sandbox-vscode-1000-abc123", "image": "claude-sandbox-vscode", "remove": True, "init": True,
          "user": "1000:1000", "drop_capabilities": True, "env": {"HOME": "/data"},
          "mounts": [{"source": "/home/u/.local/share/claude-sandbox/vscode/abc123/data", "target": "/data"},
                     {"source": "/home/u/.local/share/claude-sandbox/vscode/abc123/settings.json",
                      "target": "/data/data/User/settings.json", "readonly": True}],
          "command": ["python3", "/opt/vscode/vscode.py", "--serve"]}
DEMO = {"name": "sandbox-demo-abc123", "image": "sha256:" + "a" * 64, "remove": True, "networks": [{"name": "abc123-0-demo-out"}],
        "entrypoint": "/opt/plugins/a-plugin/bin/a-tool",
        "mounts": [{"source": "/home/u/m", "target": "/workspace"}]}
CLEANUP = {"name": "sandbox-cleanup-abc123", "image": "b" * 12, "user": "0", "entrypoint": "find",
           "command": ["/mirror", "-mindepth", "1", "-delete"], "remove": True,
           "mounts": [{"source": "/home/u/m", "target": "/mirror"}]}


@pytest.mark.parametrize("request_", [SANDBOX, VSCODE, DEMO, CLEANUP])
def test_what_claude_sandbox_sends_is_accepted(request_):
    api.check("sandbox.create", request_)


@pytest.mark.parametrize("change, why", [
    ({"privileged": True}, "unknown field 'privileged'"),
    ({"network": "bridge"}, "unknown field 'network'"),
    ({"networks": ["bridge"]}, "network is not a map"),
    ({"networks": [{"name": "../x"}]}, "network '../x'"),
    ({"networks": [{"name": "x", "aliases": ["a b"]}]}, "alias 'a b'"),
    ({"networks": [{"name": "x", "ip": "10.0.0.1"}]}, "unknown field 'ip'"),
    ({"pid": "host"}, "unknown field"),
    ({"features": ["sys_admin"]}, "feature 'sys_admin'"),
    ({"image": "ubuntu:latest"}, "image 'ubuntu:latest'"),
    ({"image": "alpine"}, "image"),
    ({"ports": [{"container": 80, "host_ip": "0.0.0.0"}]}, "unknown field 'ports'"),  # RTM-19
    ({"ports": []}, "unknown field 'ports'"),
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
                      ({"v": 1, "op": "network.create", "args": {"name": "x", "internal": False}}, "unknown field 'internal'"),
                      ({"v": 1, "op": "network.create", "args": {"name": "x", "outbound": True, "host_access": False}}, "unknown field 'host_access'"),
                      ({"v": 1, "op": "network.connect", "args": {"network": "x"}}, "id is missing"),
                      *(({"v": 1, "op": "sandbox.attach", "args": {"id": "x", "start": start}}, "start")
                        for start in (0, 7, -1, None, [1, 2], {"out": -1}, {"err": True}, {"out": 1.5}, {"out": 1, "in": 0})),
                      ({"v": 1, "op": "image.prune", "args": {}}, "no operation"),  # image.remove's, of old images alone
                      ({"v": 1, "op": "image.remove", "args": {"ids": ["claude-agent:x"]}}, "image id"),
                      ({"v": 1, "op": "image.remove", "args": {"ids": ["a" * 12], "force": True}}, "unknown field")]:
        with pytest.raises(api.Refused, match=why):
            api.parse_request(data)


def test_a_create_is_a_body_for_dockers_api_owned_by_the_caller():
    full = {**SANDBOX, **VSCODE, "features": sorted(api.FEATURES),
            "workdir": "/w", "entrypoint": "/e", "labels": {"claude-sandbox.run": "abc123"}, "networks": [{"name": "n1", "aliases": ["a"]}, {"name": "n2"}]}
    body = api.create_body(api.check("sandbox.create", full), 1000)
    assert body["Labels"] == {"claude-sandbox.owner": "1000", "claude-sandbox.run": "abc123"}
    assert body["Image"] == "claude-sandbox-vscode" and body["Cmd"] == ["python3", "/opt/vscode/vscode.py", "--serve"]
    assert body["Entrypoint"] == ["/e"] and body["User"] == "1000:1000" and body["WorkingDir"] == "/w"
    assert body["Tty"] and body["OpenStdin"] and body["StdinOnce"] and body["Env"] == ["HOME=/data"]  # as `create -i`
    host = body["HostConfig"]
    # Made on the first of its networks; the others it is connected to before it starts.
    assert body["NetworkingConfig"] == {"EndpointsConfig": {"cs-1000-n1": {"Aliases": ["a"]}}}
    assert host["NetworkMode"] == "cs-1000-n1" and host["AutoRemove"] and host["Init"]
    assert host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
    assert host["ExtraHosts"] == ["host.docker.internal:host-gateway"]
    assert set(host) <= {"NetworkMode", "Binds", "CapAdd", "Devices", "Runtime", "ExtraHosts", "CapDrop",
                         "SecurityOpt", "AutoRemove", "Init", "LogConfig", "Sysctls"}  # never Privileged, PidMode, …


def test_a_plain_create_leaves_dockers_defaults_be():
    body = api.create_body(api.check("sandbox.create", {"name": "x", "image": "claude-agent:c"}), 1)
    assert "Cmd" not in body and "Entrypoint" not in body and "User" not in body
    log = {"Type": "local", "Config": {"max-size": "8000000t", "max-file": "1", "compress": "false", "mode": "blocking"}}  # RTM-16
    assert body["HostConfig"] == {"NetworkMode": "none", "Binds": [], "LogConfig": log} and "NetworkingConfig" not in body


OWN = {"name": "claude-sandbox-run-x", "image": api.RUNS_IMAGE, "user": "7:8", "drop_capabilities": True, "init": True}


@pytest.mark.parametrize("kind", api.OWN_KINDS)
def test_SEC_110_SEC_107_STK_11_a_runs_own_container_is_confined_and_its_log_is_dockers_own_and_has_an_end(kind):
    host = api.create_body(api.check("sandbox.create", {**OWN, "labels": {api.KIND: kind}}), 7)["HostConfig"]
    assert host["ReadonlyRootfs"] is True and host["Tmpfs"] == {"/tmp": ""} and host["CapDrop"] == ["ALL"] and host["SecurityOpt"] == ["no-new-privileges"]
    assert host["Sysctls"] == {"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.rp_filter": "1", "net.ipv4.conf.default.rp_filter": "1"}
    assert host["LogConfig"] == {"Type": "local", "Config": {"max-size": "10m", "max-file": "2", "compress": "false", "mode": "blocking"}}  # one full file at least: 10 MiB


@pytest.mark.parametrize("more", [{}, {"features": ["kvm"], "networks": [{"name": "n1"}, {"name": "n2"}]}, {"features": ["net_admin", "kvm"]}])
def test_SEC_148_a_container_with_the_feature_kvm_forwards_nothing_and_has_nothing_else_of_a_runs_own(more):
    host = api.create_body(api.check("sandbox.create", {**CLEANUP, **more}), 7)["HostConfig"]
    assert host.get("Sysctls") == ({"net.ipv4.ip_forward": "0", "net.ipv4.conf.all.rp_filter": "1", "net.ipv4.conf.default.rp_filter": "1"} if more else None)
    assert "ReadonlyRootfs" not in host and "Tmpfs" not in host and host["LogConfig"] == api.LOG


@pytest.mark.parametrize("feature", sorted(set(api.FEATURES) - {"kvm"}))
def test_SEC_148_a_container_with_another_feature_forwards_as_docker_has_it(feature):
    assert "Sysctls" not in api.create_body(api.check("sandbox.create", {**CLEANUP, "features": [feature]}), 7)["HostConfig"]


def test_the_runs_own_containers_and_the_services_have_the_same_of_the_kernel():
    import yaml
    service = yaml.safe_load(Path(api.__file__).with_name("compose.yml").read_text())["x-container"]
    assert service["sysctls"] == api.CONFINED["Sysctls"] and service["tmpfs"] == list(api.CONFINED["Tmpfs"]) and service["read_only"] is api.CONFINED["ReadonlyRootfs"]


@pytest.mark.parametrize("wrong, said", [({"user": "0:0"}, "runs as you, uid 7"), ({"user": "70"}, "runs as you"), ({"user": "root"}, "runs as you"), ({"user": None}, "runs as you"),
                                         ({"drop_capabilities": False}, "has none"), *(({"features": [f]}, "has none") for f in api.FEATURES)])
@pytest.mark.parametrize("kind", [*api.OWN_KINDS, "project", None])
def test_SEC_110_a_runs_own_container_that_asks_for_more_is_refused_without_a_broker_too_before_docker_is_asked(wrong, said, kind):
    made = []

    class Local(api.Executor):
        owner = 7

        def engine_create(self, name, body):
            made.append(body)
            return "c"
    asked = {**OWN, "labels": {api.KIND: kind} if kind else {}, **wrong}
    if kind in api.OWN_KINDS:
        with pytest.raises(api.Refused, match=said):
            Local().execute("sandbox.create", asked)
        assert made == []
    else:
        Local().execute("sandbox.create", asked)
        assert "ReadonlyRootfs" not in made[0]["HostConfig"]


@pytest.mark.parametrize("kind, recorded", [("run", False), ("executor", False), ("plugin", False), ("project", True), (None, True)])
def test_nobody_attaches_to_a_runs_own_container_so_what_it_prints_is_not_kept(monkeypatch, kind, recorded):
    ran, kept = [], []

    class Local(api.Executor):
        def resolve(self, name, services=False):
            return name

        def docker_inspect(self, cid):
            return {"Config": {"Tty": False, "Labels": {api.KIND: kind} if kind else None}}

        def run(self, argv):
            ran.append(argv)
    monkeypatch.setattr(api, "record", lambda docker, cid, tty, from_start: kept.append((cid, tty, from_start)))
    Local().execute("sandbox.start", {"id": "c"})
    assert ran == [["start", "c"]] and kept == ([("c", False, True)] if recorded else [])


def test_an_inputs_end_is_its_first_clients_but_where_it_is_to_outlast_it():
    for keep in (False, True):
        body = api.create_body(api.check("sandbox.create", {"name": "x", "image": "claude-agent:c", "interactive": True, "keep_input": keep}), 1)
        assert body["OpenStdin"] and body["StdinOnce"] is not keep


def test_features_are_their_host_config():
    a = api.check("sandbox.create", {**CLEANUP, "features": ["tun", "kvm", "sysbox", "net_admin"]})
    host = api.create_body(a, 1)["HostConfig"]
    assert host["CapAdd"] == ["NET_ADMIN"] and host["Runtime"] == "sysbox-runc"
    assert [d["PathOnHost"] for d in host["Devices"]] == ["/dev/net/tun", "/dev/kvm"]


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
             api.start_argv("c"),
             api.stop_argv(api.check("sandbox.stop", {"id": "x", "timeout": 3}), "c"),
             api.remove_argv(api.check("sandbox.remove", {"id": "x", "force": True}), "c"),
             api.logs_argv(api.check("sandbox.logs", {"id": "x", "tail": 5}), "c"),
             api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "build_args": {"A": "1"},
                                                      "labels": {"claude-sandbox.i": "d"}, "target": "t", "pull": True}), 7),
             api.images_argv(api.check("image.list", {"built": True})), api.kill_argv("c", 10), api.disconnect_argv("n", "c"),
             api.network_remove_argv("n"), api.members_argv("n"), api.list_argv(7, api.check("sandbox.list", {"labels": {"claude-sandbox.run": "r"}})),
             api.images_argv(api.check("image.list", {"reference": "claude-agent"}))]
    for argv in argvs:
        options = argv[:argv.index("c")] if "c" in argv else argv  # an exec's command comes after its container
        assert {o for o in options if o.startswith("-") and o != "-"} <= api.FLAGS, argv
    assert "--privileged" not in api.FLAGS and "--env" not in api.FLAGS


def test_the_other_ops_argv():
    assert api.exec_argv(api.check("sandbox.exec", {"id": "x", "command": ["sh"], "user": "0", "interactive": True}),
                         "c") == ["exec", "--user", "0", "--interactive", "c", "sh"]
    assert api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "build_args": {"A": "1"},
                                                    "labels": {"claude-sandbox.inputs": "d"}})) == [
        "build", "--tag", "claude-agent:x", "--label", "claude-sandbox.inputs=d", "--build-arg", "A=1", "-"]
    # INST-133: on the newest base images; the builder's uid its owner, as a container's.
    assert api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "pull": True}), 7) == [
        "build", "--pull", "--tag", "claude-agent:x", "--label", "claude-sandbox.owner=7", "-"]
    assert api.images_argv(api.check("image.list", {"built": True})) == [
        "images", "--all", "--quiet", "--no-trunc", "--filter", "label=claude-sandbox.inputs"]
    assert api.list_argv(7, api.check("sandbox.list", {}))[-2:] == ["--filter", "label=claude-sandbox.owner=7"]


def test_dockers_json_is_cut_down_to_the_api():
    c = api.container({"Id": "c1", "Name": "/sandbox-x", "Image": "sha256:i", "State": {"Status": "running", "Running": True},
                       "Config": {"Labels": {"a": "b"}, "Env": ["SECRET=1"]},
                       "NetworkSettings": {"Networks": {"cs-7-net": {"IPAddress": "10.213.0.2"}, "cs-8-theirs": {"IPAddress": "1.2.3.4"}, "none": None},
                                           "Ports": {"5173/tcp": [{"HostIp": "127.0.0.1", "HostPort": "49153"}], "22/tcp": None}},
                       "Mounts": [{"Source": "/home/u/x", "Destination": "/workspace"}]}, 7)
    assert c == {"id": "c1", "name": "sandbox-x", "image": "sha256:i", "state": "running", "running": True, "started": "", "exit": None,
                 "networks": {"net": "10.213.0.2"},
                 "labels": {"a": "b"}, "mounts": ["/workspace"]}
    ended = api.container({"State": {"Status": "exited", "ExitCode": 7}}, 7)
    assert (ended["exit"], ended["state"]) == (7, "exited")
    said = api.info({"Runtimes": {"runc": {}, "sysbox-runc": {}}, "ServerVersion": "28"})
    assert (said["runtimes"], said["version"], set(said)) == (["runc", "sysbox-runc"], "28", {"runtimes", "version", "tun", "kvm"})


def test_RTM_05_a_device_is_one_only_where_it_is_a_character_device(monkeypatch, tmp_path):
    (tmp_path / "kvm").write_text("")
    assert api.device("/dev/null") is not None and api.device(tmp_path / "kvm") is None and api.device(tmp_path / "none") is None
    monkeypatch.setattr(api, "device", lambda path: SimpleNamespace(st_gid=0) if path == "/dev/kvm" else None)
    said = api.info({})
    assert said["tun"] is False and said["kvm"] == 0 and said["kvm"] is not False  # the group root's is one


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
        "removed": ["sha256:" + "a" * 64, "sha256:" + "b" * 64],
        "kept": [*({"id": n * 12, "reason": "it is not the sandbox's to remove: neither one that its run built for you, nor one without a name that was built for you"} for n in "cd"),
                 {"id": "e" * 12, "reason": "conflict: image is being used by stopped container"}]}  # RTM-20; "f" is gone: in neither
    assert [c for c in r.calls if c[0] == "rmi"] == [["rmi", "sha256:" + n * 64] for n in "abe"]


def test_image_remove_removes_an_image_built_for_the_caller_that_has_lost_its_name():
    """SBX-51: what a plugin had built and may not have. One that has a name still, one of another user's and one built by hand stay."""
    def img(tags=(), **labels):
        return {"Id": "sha256:" + "a" * 64, "RepoTags": list(tags), "Config": {"Labels": labels}}
    mine = {api.OWNER: "7"}
    assert api.removable(img(**mine), 7) is True
    assert [api.removable(i, 7) for i in (img(["claude-sandbox-x:latest"], **mine), img(**{api.OWNER: "8"}), img())] == [False] * 3


def test_SEC_92_a_refused_environment_value_is_not_repeated():
    """SEC-92: a container's environment is secret: the refusal names the variable, never its value."""
    with pytest.raises(api.Refused) as refused:
        api.check("sandbox.create", {"name": "x", "image": "claude-agent", "env": {"TOKEN": "hunter2\0"}})
    assert "TOKEN" in str(refused.value) and "hunter2" not in str(refused.value)


# --- networks (SEC-105, SEC-106) -----------------------------------------------------------------------------

class Engine(api.Executor):
    """An executor whose Docker is this: `.networks` {id: as its API has one}; `made(body)` changes what a create makes."""

    def __init__(self, cidr="10.0.0.0/27", owner=7):
        self.owner, self.range, self.networks_, self.argv, self.made, self.refuses = owner, cidr, {}, [], lambda n: n, []

    def network_range(self):
        return api.network_range(self.range)

    def run(self, argv):
        self.argv.append(argv)
        if argv[:2] == ["network", "rm"]:
            del self.networks_[argv[2]]
        return ""

    def engine(self, method, path, body=None, timeout=300):
        if path == "/networks":
            return 200, list(self.networks_.values())
        if path == "/networks/create":
            if self.refuses:
                return 403, {"message": self.refuses.pop(0)}
            nid = f"{len(self.argv) + len(self.networks_):064x}"
            self.networks_[nid] = self.made({**json.loads(json.dumps(body)), "Id": nid})
            return 201, {"Id": nid}
        found = next((n for n in self.networks_.values() if path == f"/networks/{n['Id']}" or path == f"/networks/{n['Name']}"), None)
        return (200, found) if found else (404, {"message": "not found"})

    def create(self, name="n", **kind):
        return self.execute("network.create", {"name": name, **kind})

    def blocks(self):
        return [n["IPAM"]["Config"][0]["Subnet"] for n in self.networks_.values()]


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(api, "host_addresses", lambda nid: [])
    return Engine()


@pytest.mark.parametrize("kind, internal, modes", [({}, True, {"isolated"}), ({"outbound": True}, False, set())])
def test_SEC_105_a_network_is_a_name_labels_and_a_kind_the_rest_the_sandboxs(engine, kind, internal, modes):
    engine.create(labels={"claude-sandbox.run": "r"}, **kind)
    [n] = engine.networks_.values()
    assert (n["Name"], n["Internal"], n["EnableIPv6"], n["Driver"]) == ("cs-7-n", internal, False, "bridge")
    assert set(n["Options"].values()) == modes and (not modes or len(n["Options"]) == 2)
    assert n["Labels"] == {"claude-sandbox.run": "r", api.OWNER: "7"} and engine.blocks() == ["10.0.0.0/28"]
    [listed] = engine.execute("network.list", {})
    assert listed == {"name": "n", "labels": {"claude-sandbox.run": "r"}, "outbound": kind == {"outbound": True}, "members": []}


def test_each_network_has_a_block_no_other_network_of_the_machine_overlaps_until_the_range_is_used_up(engine):
    engine.networks_["x"] = {"Id": "x", "Name": "somebodys", "IPAM": {"Config": [{"Subnet": "10.0.0.8/29"}, {"Subnet": "fd00::/64"}]}}
    engine.create("a")
    assert engine.blocks()[-1] == "10.0.0.16/28"
    with pytest.raises(api.DockerFailed, match="the address range 10.0.0.0/27 has no free /28 left"):
        engine.create("b")
    engine.execute("network.remove", {"network": "a"})
    engine.create("b")
    assert engine.blocks()[-1] == "10.0.0.16/28"


def test_NET_07_a_network_that_is_removed_is_left_first_by_each_container_that_does_not_run_too(engine, monkeypatch):
    """Regression: Docker removes it from beside one that has ended or is about to start, which then never starts again ("network … not found"): a driver's, after a boot, and any service's."""
    engine.create("a")
    [nid] = engine.networks_
    engine.networks_[nid]["Containers"] = {"runs": {}}
    real = engine.run
    monkeypatch.setattr(engine, "run", lambda argv: real(argv) or ("runs\nstopped\n" if argv[0] == "ps" else ""))
    engine.execute("network.remove", {"network": "a"})
    assert ["ps", "--all", "--quiet", "--no-trunc", "--filter", f"network={nid}"] in engine.argv
    assert [argv[-1] for argv in engine.argv if argv[:2] == ["network", "disconnect"]] == ["runs", "stopped"] and engine.argv[-1][:2] == ["network", "rm"]


def test_a_block_another_process_took_meanwhile_is_passed_over_and_any_other_no_is_said(engine):
    engine.refuses = ["invalid pool request: Pool overlaps with other one on this address space"]
    engine.create("a")
    assert engine.blocks() == ["10.0.0.16/28"]
    engine.range, engine.refuses = "10.1.0.0/24", ["permission denied"]
    with pytest.raises(api.DockerFailed, match="permission denied"):
        engine.create("b")


@pytest.mark.parametrize("wrong, said", [({"Internal": False}, "not internal"), ({"EnableIPv6": True}, "IPv6"), ({"Labels": {}}, "owner"),
                                         ({"Options": {api.GATEWAY_MODES[0]: "isolated"}}, "gateway modes"), ({"Driver": "macvlan"}, "not internal"),
                                         ({"IPAM": {"Config": [{"Subnet": "10.0.0.0/8"}]}}, "addresses are not")])
def test_RTM_09_a_network_made_otherwise_is_removed_and_said(engine, wrong, said):
    engine.made = lambda n: {**n, **wrong}
    with pytest.raises(api.DockerFailed, match=said):
        engine.create()
    assert engine.networks_ == {}


def test_RTM_08_an_isolated_network_this_machine_has_an_address_on_is_removed(engine, monkeypatch):
    import ipaddress
    monkeypatch.setattr(api, "host_addresses", lambda nid: [ipaddress.ip_address("10.0.0.1")])
    with pytest.raises(api.DockerFailed, match="has the address 10.0.0.1 on it"):
        engine.create()
    engine.create(outbound=True)  # which is to have one
    assert len(engine.networks_) == 1


def test_one_that_cannot_be_read_back_is_removed(engine, monkeypatch):
    monkeypatch.setattr(api, "host_addresses", lambda nid: (_ for _ in ()).throw(OSError("no such file")))
    with pytest.raises(api.DockerFailed, match="cannot be read back"):
        engine.create()
    assert engine.networks_ == {}


def test_RTM_09_a_name_that_is_there_is_kept_of_its_kind_and_not_answered_as_another(engine):
    engine.create(outbound=True)
    engine.create(outbound=True)
    with pytest.raises(api.Refused, match="another kind"):
        engine.create()
    [n] = engine.networks_.values()
    n["Labels"] = {api.OWNER: "8"}
    with pytest.raises(api.DockerFailed, match="name is taken"):
        engine.create(outbound=True)


def test_SEC_105_a_caller_has_at_most_so_many_networks(engine, monkeypatch):
    monkeypatch.setattr(api, "NETWORKS", 1)
    engine.networks_["x"] = {"Id": "x", "Name": "cs-8-x", "Labels": {api.OWNER: "8"}}
    engine.create("a")
    with pytest.raises(api.Refused, match="you have 1 networks"):
        engine.create("b")


@pytest.mark.parametrize("name", ["theirs", "nobodys", "bridge", "none-there"])
def test_SEC_106_a_network_that_is_not_the_callers_is_as_if_there_were_none(engine, name):
    engine.networks_ = {"1": {"Id": "1", "Name": "cs-7-theirs", "Labels": {api.OWNER: "8"}}, "2": {"Id": "2", "Name": "cs-7-nobodys", "Labels": None},
                        "3": {"Id": "3", "Name": "bridge"}}
    for op, args in (("network.connect", {"id": "c"}), ("network.disconnect", {"id": "c"}), ("network.remove", {})):
        with pytest.raises(api.NoSuchNetwork, match=f"^no such network: {name}$"):
            engine.execute(op, {"network": name, **args})
    with pytest.raises(api.NoSuchNetwork):
        engine.execute("sandbox.create", {"name": "x", "image": "claude-agent:c", "networks": [{"name": name}]})
    assert engine.argv == [] and engine.execute("network.list", {}) == []


@pytest.mark.parametrize("cidr", ["10.0.0.0/29", "fd00::/64", "10.0.0.1/16", "nonsense"])
def test_a_range_no_block_fits_in_is_none(cidr):
    with pytest.raises(ValueError):
        api.network_range(cidr)


def test_containers_that_go_while_they_are_looked_at_fail_no_list():
    class Going(api.Executor):
        owner = 7

        def run(self, argv):
            if argv[0] == "ps":
                return "a b"
            if "b" in argv:
                raise api.NoSuchContainer("No such container: b")
            return json.dumps([{"Id": "a", "Name": "/a"}])
    assert [c["name"] for c in Going().execute("sandbox.list", {})] == ["a"]


NO_IMAGE = "Error response from daemon: No such image: sha256:b"


@pytest.mark.parametrize("ids, there", [("a b c", ["a", "c"]), ("b", [])])
def test_images_that_go_while_they_are_looked_at_fail_no_list(ids, there):
    """Regression: a run whose container ended warned that old images were not removed (INST-137), as another session's had gone between the two looks."""
    class Going(api.Executor):
        def run(self, argv):
            if argv[0] == "images":
                return ids
            if "b" in argv:
                raise api.failed(argv, NO_IMAGE)
            return json.dumps([{"Id": i} for i in argv[2:]])
    assert [i["id"] for i in Going().execute("image.list", {"built": True})] == there


def test_images_that_docker_cannot_look_at_fail_the_list():
    """Only one that is gone is left out: what else Docker says is told."""
    class Failing(api.Executor):
        def run(self, argv):
            if argv[0] == "images":
                return "a b"
            raise api.failed(argv, NO_IMAGE if len(argv) > 3 else "Cannot connect to the Docker daemon")
    with pytest.raises(api.DockerFailed, match="Cannot connect"):
        Failing().execute("image.list", {"built": True})
