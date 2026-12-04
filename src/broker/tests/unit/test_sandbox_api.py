"""src/broker/sandbox_api.py (#156): the typed requests the broker and LocalDocker take, and the
`docker` argv both build from them."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("sandbox_api", Path(__file__).resolve().parents[2] / "sandbox_api.py")
api = importlib.util.module_from_spec(spec)
spec.loader.exec_module(api)

# What claude-sandbox sends: the run's sandbox with every plugin's part (netbird, permissions,
# the mounts), VS Code's container, dev-server's demo, vs-code's cleanup.
SANDBOX = {"name": "sandbox-abc123", "image": "claude-agent:claude-1a2b", "interactive": True, "tty": True,
           "remove": True, "host_gateway": True, "features": ["tun", "kvm", "sysbox"],
           "env": {"RUN_ID": "abc123", "NB_SETUP_KEY": "k"},
           "mounts": [{"source": "/home/u/.agent-workspaces/r-abc123", "target": "/workspace"},
                      {"source": "/tmp/sandbox-credentials-x/credentials", "target": "/run/credentials", "readonly": True}]}
VSCODE = {"name": "claude-sandbox-vscode-1000", "image": "claude-sandbox-vscode", "remove": True, "init": True,
          "user": "1000:1000", "drop_capabilities": True, "env": {"HOME": "/data"},
          "mounts": [{"source": "/home/u/.local/share/claude-sandbox/vscode", "target": "/data"}],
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
                      ({"v": 1, "op": "image.prune", "args": {"all": True}}, "unknown field")]:
        with pytest.raises(api.Refused, match=why):
            api.parse_request(data)


def test_a_create_argv_carries_only_flags_of_the_fixed_list_and_the_owner():
    full = {**SANDBOX, **VSCODE, "features": sorted(api.FEATURES), "ports": [{"container": 1, "host_port": 2000}],
            "workdir": "/w", "entrypoint": "/e", "labels": {"claude-sandbox.run": "abc123"}}
    argv = api.create_argv(api.check("sandbox.create", full), 1000)
    options = argv[1:argv.index("--")]
    flags = [o.split("=")[0] for o in options if o.startswith("-")]
    assert set(flags) <= api.FLAGS and "--privileged" not in api.FLAGS
    assert argv[1:5] == ["--label", "claude-sandbox.owner=1000", "--pull", "never"]
    assert argv[argv.index("--") + 1:] == ["claude-sandbox-vscode", "python3", "/opt/vscode/vscode.py", "--serve"]


def test_a_value_never_becomes_a_flag_of_its_own():
    """Every value goes as one argument after its flag, or after `--`: a command or an env value
    that looks like a flag stays a value."""
    a = api.check("sandbox.create", {**CLEANUP, "env": {"HTTP_PROXY": "--privileged"}, "command": ["--privileged"]})
    argv = api.create_argv(a, 1)
    assert argv[argv.index("--env") + 1] == "HTTP_PROXY=--privileged" and argv[-1] == "--privileged"
    assert argv.index("--privileged") > argv.index("--")


def test_features_are_their_flags():
    a = api.check("sandbox.create", {**CLEANUP, "features": ["tun", "kvm", "sysbox", "net_admin"]})
    argv = api.create_argv(a, 1)
    assert argv.count("--cap-add=NET_ADMIN") == 2 and "--device=/dev/net/tun" in argv
    assert "--device=/dev/kvm" in argv and "--runtime=sysbox-runc" in argv


def test_staged_sources_stand_in_for_the_requested_ones():
    a = api.check("sandbox.create", SANDBOX)
    argv = api.create_argv(a, 1, sources=["/run/b/1", "/run/b/2"])
    assert "/run/b/1:/workspace:rw" in argv and "/run/b/2:/run/credentials:ro" in argv
    assert not any("agent-workspaces" in x for x in argv)


def test_the_other_ops_argv():
    assert api.exec_argv(api.check("sandbox.exec", {"id": "x", "command": ["sh"], "user": "0", "interactive": True}),
                         "c") == ["exec", "--user", "0", "--interactive", "c", "sh"]
    assert api.start_argv(api.check("sandbox.start", {"id": "x", "attach": True, "interactive": True}), "c") == [
        "start", "--attach", "--interactive", "c"]
    assert api.build_argv(api.check("image.build", {"tag": "claude-agent:x", "build_args": {"A": "1"},
                                                    "labels": {"claude-sandbox.inputs": "d"}})) == [
        "build", "--tag", "claude-agent:x", "--label", "claude-sandbox.inputs=d", "--build-arg", "A=1", "-"]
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


# --- env values off docker's command line (#84) ----------------------------------------------------

def test_an_env_value_goes_in_dockers_environment_not_on_its_command_line():
    env = {"GITHUB_TOKEN": "ghp_secret", "SSH_PRIVATE_KEY": "-----BEGIN\nkey\n-----END\n", "GOOGLE_API_KEY": "g"}
    for argv in (api.create_argv(api.check("sandbox.create", {**CLEANUP, "env": env}), 1),
                 api.exec_argv(api.check("sandbox.exec", {"id": "x", "command": ["sh"], "env": env}), "c")):
        assert [argv[i + 1] for i, a in enumerate(argv) if a == "--env"] == list(env)
        assert not any("secret" in a or "BEGIN" in a for a in argv)
    assert api.hidden_env(env) == env


@pytest.mark.parametrize("name", [
    "PATH", "HOME", "LD_PRELOAD", "LD_LIBRARY_PATH", "ld_preload", "DOCKER_HOST", "DOCKER_CONFIG", "BUILDX_BUILDER",
    "HTTPS_PROXY", "no_proxy", "GODEBUG", "GOMAXPROCS", "LANG", "LC_ALL", "TMPDIR", "SSL_CERT_FILE", "MALLOC_ARENA_MAX",
    "GLIBC_TUNABLES", "GCONV_PATH", "XDG_CONFIG_HOME", "OTEL_EXPORTER_OTLP_ENDPOINT", "TZ"])
def test_a_name_docker_itself_reads_stays_on_the_command_line(name):
    """Never docker's own (in the broker: root's) environment, so a request cannot preload a library
    into it or point it at another daemon."""
    a = api.check("sandbox.create", {**CLEANUP, "env": {name: "/tmp/x", "TOKEN": "t"}})
    assert api.hidden_env(a["env"]) == {"TOKEN": "t"}
    argv = api.create_argv(a, 1)
    assert [argv[i + 1] for i, x in enumerate(argv) if x == "--env"] == [f"{name}=/tmp/x", "TOKEN"]


def test_the_executor_hands_docker_the_values_it_left_off():
    seen = []

    class Fake(api.Executor):
        def run(self, argv, env=None):
            seen.append((argv[0], env))
            return "c" * 64

        def stream(self, argv, tty, interactive, started=None, env=None):
            seen.append((argv[0], env))
            return 0

    Fake().execute("sandbox.create", {**CLEANUP, "env": {"TOKEN": "t", "PATH": "/p"}})
    Fake().execute("sandbox.exec", {"id": "x", "command": ["sh"], "env": {"TOKEN": "u"}})
    assert seen == [("create", {"TOKEN": "t"}), ("exec", {"TOKEN": "u"})]
