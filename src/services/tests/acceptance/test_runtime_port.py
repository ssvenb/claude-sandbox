"""REQUIREMENTS.md › Runtime port (RTM-01..RTM-05), › Services › The sandbox service (SBX-11, SBX-12, SBX-40, SBX-41; whose containers: SBX-43 in test_own_containers.py)
and SECURITY.md › Runtime port (SEC-92): the operations, fields, answers and errors of the port's
vocabulary (ARCHITECTURE.md › The runtime port), asked as a plugin of a run asks them (runtime.py: the
sandbox service's `runtime`), over a stand-in docker or a stand-in Docker broker, whose side of each
operation the tests read back."""
import json
import os
import stat
import time

import pytest

from support.harness import load

from acceptance.services import alive, until

rt = load("src/services/tests/acceptance/runtime.py")

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

IMAGE = "claude-sandbox-probe"  # an image's name the sandbox may use
OWN = "sandbox-0a1b2c"  # the agent container of the open run (rt.RUN), one of the two kinds its plugins may name (SBX-43)
WORKLOAD = {"id", "name", "image", "state", "exit", "started", "labels", "networks", "mounts"}
BUILT = {"claude-sandbox.inputs": "d1"}  # what an image the sandbox's run built carries


@pytest.fixture
def make(tmp_path):
    """`make(**docker)`: a Port over a stand-in docker so made (support.harness's Sandbox.docker)."""
    made = []

    def go(**how):
        folder = tmp_path / f"port{len(made)}"
        folder.mkdir()
        made.append(rt.Port(folder, **how))
        return made[-1]
    yield go
    for port in made:
        port.close()


@pytest.fixture
def port(make):
    return make()


# --- RTM-01, SBX-11: a workload ---------------------------------------------------------------------

def host(body):
    return body["HostConfig"]


# A workload's field: its value, and how the container Docker is asked for shows it.
FIELDS = {
    "labels": ({"claude-sandbox.probe": "x"}, lambda b: b["Labels"].get("claude-sandbox.probe") == "x"),
    "image": (IMAGE, lambda b: b["Image"] == IMAGE),
    "command": ("find", lambda b: b.get("Entrypoint") == ["find"]),
    "args": (["/mirror", "-delete"], lambda b: b.get("Cmd") == ["/mirror", "-delete"]),
    "env": ({"TOKEN": "s3cret"}, lambda b: "TOKEN=s3cret" in b["Env"]),
    "user-name": ("node", lambda b: b.get("User") == "node"),
    "user-uid": ("1000", lambda b: b.get("User") == "1000"),
    "user-uid-gid": ("1000:1000", lambda b: b.get("User") == "1000:1000"),
    "workdir": ("/workspace", lambda b: b.get("WorkingDir") == "/workspace"),
    "mounts": ([{"source": {"volume": "plugin/p/0a1b2c/data"}, "target": "/m", "readonly": True},
                {"source": {"volume": "plugin/p/0a1b2c/data"}, "target": "/w", "readonly": False}],
               lambda b: sorted(x.split("/plugins/p/0a1b2c/data")[-1] for x in host(b)["Binds"]) == [":/m:ro", ":/w:rw"]),
    "features-tun": (["tun"], lambda b: "/dev/net/tun" in [d["PathOnHost"] for d in host(b).get("Devices", [])]),
    "features-net_admin": (["net_admin"], lambda b: "NET_ADMIN" in host(b).get("CapAdd", [])),
    "features-kvm": (["kvm"], lambda b: "/dev/kvm" in [d["PathOnHost"] for d in host(b).get("Devices", [])]),
    "features-nested_containers": (["nested_containers"], lambda b: host(b).get("Runtime") == "sysbox-runc"),
    "networks-none": ([], lambda b: host(b)["NetworkMode"] == "none"),
    "unprivileged": (True, lambda b: host(b).get("CapDrop") == ["ALL"] and host(b).get("SecurityOpt") == ["no-new-privileges"]),
    "reaper": (True, lambda b: host(b).get("Init") is True),
    "cleanup": (True, lambda b: host(b).get("AutoRemove") is True),
    "host_services": (True, lambda b: host(b).get("ExtraHosts") == ["host.docker.internal:host-gateway"]),
}


@pytest.mark.parametrize("field", FIELDS)
def test_RTM_01_SBX_11_a_workloads_field_reaches_its_container(port, field):
    """RTM-01, SBX-11: workload.run with each field of a workload answers its name, the container
    started; the field is what ARCHITECTURE.md says it is on Docker."""
    value, shown = FIELDS[field]
    if field == "mounts":
        assert port.have("plugin_volume", {"name": "data"}) == "plugin/p/0a1b2c/data"  # what a plugin may mount (SBX-42)
    said = port.ok("workload.run", **{"name": "claude-sandbox-probe-1", "image": IMAGE, field.split("-")[0]: value})
    assert said == "claude-sandbox-probe-1", f"RTM-01: workload.run answers the workload's name: {said!r}"
    [body] = port.docker.created()
    assert body["name"] == said and shown(body), f"RTM-01: {field} {value!r} is not in the container asked for: {body}"
    assert port.docker.calls("start"), "RTM-01: the workload was not started"


@pytest.mark.parametrize("status, state", [("created", "waiting"), ("running", "running"), ("exited", "ended"), ("dead", "ended")])
def test_RTM_01_RTM_19_inspect_answers_a_workload_in_the_ports_terms_and_no_port_of_the_hosts(port, status, state):
    """RTM-01: workload.inspect answers exactly {id, name, image, state, exit, started, labels, networks, mounts}, its state one of waiting, running and ended,
    `exit` its exit status once it has ended; RTM-19: of a port that Docker says it publishes there is nothing in the answer, nor in workload.list's."""
    port.add(OWN, status, {"claude-sandbox.probe": "x"},
             State={"Status": status, "Running": status == "running", "StartedAt": "2026-12-23T10:00:00Z", "ExitCode": 7 if state == "ended" else 0},
             NetworkSettings={"Ports": {"5173/tcp": [{"HostIp": "127.0.0.1", "HostPort": "49200"}]}})
    said = port.ok("workload.inspect", name=OWN)
    assert isinstance(said, dict) and set(said) == WORKLOAD, f"RTM-01: {said}"
    assert (said["name"], said["state"]) == (OWN, state), said
    assert said["exit"] == (7 if state == "ended" else None), f"RTM-01: {said}"
    assert said["networks"] == {}, said
    assert said["labels"].get("claude-sandbox.probe") == "x", said
    assert "49200" not in json.dumps([said, port.ok("workload.list")]), f"RTM-19: a port of the host's: {said}"


def test_RTM_01_list_answers_the_workloads_that_carry_the_labels(port):
    """RTM-01, SBX-43: workload.list answers a list of the run's own workloads, its agent's container and one a plugin registered, as
    workload.inspect gives each; with `labels`, those that carry them."""
    port.add(OWN, labels={"claude-sandbox.probe": "x"})
    port.register({"name": "sandbox-demo-0a1b2c", "image": IMAGE})
    every = port.ok("workload.list")
    assert isinstance(every, list) and all(set(w) == WORKLOAD for w in every), f"RTM-01: {every}"
    assert sorted(w["name"] for w in every) == [OWN, "sandbox-demo-0a1b2c"], every
    assert [w["name"] for w in port.ok("workload.list", labels={"claude-sandbox.probe": "x"})] == [OWN]


def test_RTM_01_log_answers_a_workloads_output_its_last_lines_with_tail(port):
    """RTM-01: workload.log answers the output as a text; with `tail` 2, its last two lines."""
    port.add(OWN)
    assert port.ok("workload.log", name=OWN).split() == ["one", "two", "three"]
    assert port.ok("workload.log", name=OWN, tail=2).split() == ["two", "three"]


def test_RTM_01_remove_answers_whether_there_was_one_ending_one_that_runs(port):
    """RTM-01: workload.remove of a running workload ends and removes it: true; again: false, no error."""
    port.add(OWN)
    assert port.ok("workload.remove", name=OWN) is True
    assert port.containers() == []
    assert port.ok("workload.remove", name=OWN) is False


# --- SBX-12: a command in a container -----------------------------------------------------------------

def test_SBX_12_RTM_01_exec_hands_the_command_its_input_and_answers_its_status_and_both_outputs(make):
    """SBX-12: the input the call carries (`input`) is the command's standard input to its end; once it
    has ended, {exit, stdout, stderr}, the two apart; RTM-01: `command`, `user` and `workdir` as given."""
    port = make(on_exec='tr a-z A-Z; echo "to stderr" >&2; exit 7\n')
    port.add(OWN)
    said = port.ok("workload.exec", name=OWN, command=["cat", "-"], user="1000:1000", workdir="/workspace",
                   input="héllo\nyou")
    assert said == {"exit": 7, "stdout": "HéLLO\nYOU", "stderr": "to stderr\n"}, f"SBX-12: {said}"
    [asked] = port.docker.calls("exec")
    assert asked[-2:] == ["cat", "-"], asked
    assert asked[asked.index("--user") + 1] == "1000:1000" and asked[asked.index("--workdir") + 1] == "/workspace", asked


def test_SBX_12_a_command_without_input_reads_the_end_of_it_at_once(make):
    """SBX-12: a call that carries no input: the command's standard input is at its end, not one it
    waits for; what it prints that is no UTF-8 comes as U+FFFD."""
    port = make(on_exec="cat; printf 'a\\377b'\n")
    port.add(OWN)
    began = time.monotonic()
    assert port.ok("workload.exec", name=OWN, command=["cat"]) == {"exit": 0, "stdout": "a\ufffdb", "stderr": ""}
    assert time.monotonic() - began < 15


def test_SBX_12_a_command_that_prints_more_than_64_MiB_is_ended_with_the_kind_too_large(make, tmp_path):
    """SBX-12: a command that never stops printing: ended once it has printed more than 64 MiB, the answer
    of the kind too_large."""
    pid = tmp_path / "pid"
    port = make(on_exec=f'echo $$ >"{pid}"; exec cat /dev/zero\n')
    port.add(OWN)
    said = port.ask("workload.exec", name=OWN, command=["yes"])
    assert isinstance(said, dict) and said.get("error", {}).get("kind") == "too_large", f"SBX-12: {str(said)[:300]}"
    assert until(lambda: not alive(int(pid.read_text())), 5), "SBX-12: the command runs on after too_large"


def test_SBX_12_the_64_MiB_are_the_two_outputs_together(make):
    """SBX-12: 40 MiB on each output, neither more than 64 MiB by itself: the kind too_large."""
    port = make(on_exec="head -c 41943040 /dev/zero; head -c 41943040 /dev/zero >&2\n")
    port.add(OWN)
    said = port.ask("workload.exec", name=OWN, command=["print"])
    assert isinstance(said, dict) and said.get("error", {}).get("kind") == "too_large", f"SBX-12: {str(said)[:300]}"


# --- RTM-01: images ----------------------------------------------------------------------------------

def test_RTM_01_an_image_is_built_from_a_recipes_text_with_args_labels_and_the_newest_bases(make):
    """RTM-01: image.build of `recipe`, a Dockerfile's text: answers {exit, output}; its `name`, `args`,
    `labels` and `newest_bases` as given."""
    import tarfile
    port = make(on_build="echo step one\n")
    said = port.ok("image.build", name=IMAGE, recipe="FROM scratch\n", args={"AGENT": "mine"},
                   labels={"claude-sandbox.probe": "x"}, newest_bases=True)
    assert isinstance(said, dict) and set(said) == {"exit", "output"}, f"RTM-01: {said}"
    assert said["exit"] == 0 and "step one" in said["output"], said
    [asked] = port.docker.calls("build")
    assert asked[asked.index("--tag") + 1] == IMAGE and "--pull" in asked, asked
    assert "AGENT=mine" in asked and "claude-sandbox.probe=x" in asked, asked
    with tarfile.open(port.docker.dir / "context.tar") as tar:
        assert tar.extractfile("Dockerfile").read() == b"FROM scratch\n"


def test_RTM_01_a_build_that_fails_answers_its_status_and_what_it_printed(make):
    """RTM-01: a build that fails answers its exit status and output, no error."""
    port = make(on_build="echo no such base; exit 3\n")
    said = port.ok("image.build", name=IMAGE, recipe="FROM no-such-base\n")
    assert said["exit"] == 3 and "no such base" in said["output"], f"RTM-01: {said}"


def test_RTM_01_images_are_listed_by_name_or_as_built(make):
    """RTM-01: image.list answers [{id, names, labels, created}] of `name`, or with `built` those the
    sandbox built. (What removes them is the sandbox's own: SBX-51.)"""
    built, other = "sha256:" + "a" * 64, "sha256:" + "b" * 64
    port = make(images=[{"Id": built, "RepoTags": ["claude-agent:x"], "Config": {"Labels": BUILT}},
                        {"Id": other, "RepoTags": ["claude-sandbox-other:latest"], "Config": {"Labels": {}}}])
    [one] = port.ok("image.list", name="claude-sandbox-other")
    assert set(one) == {"id", "names", "labels", "created"}, f"RTM-01: {one}"
    assert (one["id"], one["names"]) == (other, ["claude-sandbox-other:latest"]), one
    [one] = port.ok("image.list", built=True)
    assert one["id"] == built and one["labels"] == BUILT, one


# --- RTM-02: the backend is the port's own choice -------------------------------------------------------

@pytest.fixture
def broker():
    made = rt.Broker()
    yield made
    made.close()


def test_RTM_02_with_a_brokers_socket_the_port_asks_the_broker_alone(make, broker):
    """RTM-02: CLAUDE_SANDBOX_BROKER names a socket: the broker is asked, the user's own docker not."""
    port = make(environ={"CLAUDE_SANDBOX_BROKER": str(broker.path)})
    assert port.ok("workload.list") == []
    assert port.ok("runtime.info") == {"nested_containers": True, "tun": False, "kvm": 4242}  # what the broker says of its host
    assert broker.asked, "RTM-02: the broker was not asked"
    assert port.docker.calls() == [], f"RTM-02: the user's own docker was asked: {port.docker.calls()}"


@pytest.mark.parametrize("path", ["", "a file", "nothing there"])
def test_RTM_02_without_a_brokers_socket_the_port_asks_the_users_own_docker(make, tmp_path, path):
    """RTM-02: CLAUDE_SANDBOX_BROKER empty, or naming a path that is no socket: the user's own docker."""
    (tmp_path / "file").write_text("")
    named = {"": "", "a file": str(tmp_path / "file"), "nothing there": str(tmp_path / "none")}[path]
    port = make(environ={"CLAUDE_SANDBOX_BROKER": named})
    assert port.ok("workload.list") == []
    assert port.docker.calls("ps"), f"RTM-02: the user's own docker was not asked: {port.docker.calls()}"


# --- RTM-03: what is not in the vocabulary --------------------------------------------------------------

GOOD = {"name": "claude-sandbox-probe-1", "image": IMAGE}
NOT_IN_IT = {
    # an operation the port has not: Docker's and the broker's names, and the terms of later stages
    "op-sandbox.create": ("sandbox.create", GOOD, "sandbox.create"),
    "op-workload.start": ("workload.start", {"name": "x"}, "workload.start"),
    "op-host.info": ("host.info", {}, "host.info"),
    "op-network.inspect": ("network.inspect", {"name": "x"}, "network.inspect"),
    # a field the operation has not: Docker's names for one it has, and one of another operation
    "field-entrypoint": ("workload.run", {**GOOD, "entrypoint": "find"}, "entrypoint"),
    "field-tty": ("workload.run", {**GOOD, "tty": True}, "tty"),
    "field-privileged": ("workload.run", {**GOOD, "privileged": True}, "privileged"),
    "field-dockerfile": ("image.build", {"name": IMAGE, "dockerfile": "FROM scratch"}, "dockerfile"),
    "field-network": ("workload.run", {**GOOD, "network": "outbound"}, "network"),  # `networks` in its place
    "field-subnet": ("network.create", {"name": "x", "subnet": "10.0.0.0/8"}, "subnet"),
    "field-internal": ("network.create", {"name": "x", "internal": False}, "internal"),
    "field-driver": ("volume.create", {"name": "plugin/p/0a1b2c/x", "driver": "local"}, "driver"),
    "field-mode": ("secret.put", {"name": "credentials/x", "key": "k", "data": "x", "mode": 420}, "mode"),
    # RTM-19: a port and a path of the host's: `ports`, also one that names none, and each way of a path as a mount's source
    "field-ports": ("workload.run", {**GOOD, "ports": [{"port": 5173, "host_ip": "127.0.0.1"}]}, "ports"),
    "field-ports-of-none": ("workload.run", {**GOOD, "ports": []}, "ports"),
    "field-port": ("workload.run", {**GOOD, "port": 5173}, "port"),
    "value-a-path-of-the-host": ("workload.run", {**GOOD, "mounts": [{"source": {"host_path": "/etc"}, "target": "/m", "readonly": True}]}, "mounts"),
    "value-a-path-beside-a-volume": ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "plugin/p/0a1b2c/x", "host_path": "/etc"}, "target": "/m"}]}, "mounts"),
    "value-a-path-as-a-volume": ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "/etc"}, "target": "/m"}]}, "mounts"),
    "field-id": ("workload.inspect", {"id": "sandbox-abc123"}, "id"),
    # a value a field does not allow
    "value-feature": ("workload.run", {**GOOD, "features": ["sysbox"]}, "features"),
    "value-networks": ("workload.run", {**GOOD, "networks": ["bridge"]}, "networks"),
    "value-outbound": ("network.create", {"name": "x", "outbound": "yes"}, "outbound"),
    "value-aliases": ("network.connect", {"network": "x", "name": "y", "aliases": "z"}, "aliases"),
    "value-two-sources": ("workload.run", {**GOOD, "mounts": [{"source": {"volume": "plugin/p/0a1b2c/x", "secret": "sandbox/x"}, "target": "/m"}]}, "mounts"),
    "value-start": ("workload.attach", {"name": "sandbox-abc123", "start": {"out": -1}}, "start"),
    "value-start-a-number": ("workload.attach", {"name": "sandbox-abc123", "start": 7}, "start"),
    "value-start-another-key": ("workload.attach", {"name": "sandbox-abc123", "start": {"out": 0, "both": 0}}, "start"),
    "value-command": ("workload.run", {**GOOD, "command": ["find"]}, "command"),
    "value-args": ("workload.run", {**GOOD, "args": "-delete"}, "args"),
    "value-mount-source": ("workload.run", {**GOOD, "mounts": [{"source": "/tmp", "target": "/m"}]}, "mounts"),
    "value-exec-command": ("workload.exec", {"name": "sandbox-abc123", "command": "cat"}, "command"),
    "value-tail": ("workload.log", {"name": "sandbox-abc123", "tail": "all"}, "tail"),
}


@pytest.mark.parametrize("case", NOT_IN_IT)
def test_RTM_03_RTM_19_what_the_vocabulary_has_not_is_refused_by_name_asking_the_backend_nothing(port, case):
    """RTM-03, and RTM-19 of a path and a port of the host's: an operation or a field the vocabulary does not have, or a value a field does not allow:
    the kind `refused`, naming it, docker asked nothing."""
    op, fields, named = NOT_IN_IT[case]
    before = port.asked()  # what the service asked as it started (NET-07) is no answer to this
    err = port.error(op, **fields)
    assert err["kind"] == "refused", f"RTM-03: {case}: {err}"
    assert named in err["message"], f"RTM-03: {case}: the refusal does not name {named!r}: {err}"
    assert port.since(before) == [], f"RTM-03: {case}: docker was asked {port.since(before)}"


# --- RTM-04: an operation that does not succeed -----------------------------------------------------------

@pytest.mark.parametrize("op, fields", [("workload.inspect", {}), ("workload.log", {}), ("workload.exec", {"command": ["true"]})])
def test_RTM_04_a_workload_that_is_not_there_is_not_found(port, op, fields):
    """RTM-04: no such workload, the run's own container before it is there: the kind `not_found`, with the backend's message."""
    err = port.error(op, name=OWN, **fields)
    assert err["kind"] == "not_found", f"RTM-04: {op}: {err}"


def test_RTM_04_what_the_backend_could_not_do_is_failed_with_its_message(make):
    """RTM-04: docker does not answer: the kind `failed`, with what it said."""
    port = make(info_fails=True)
    err = port.error("runtime.info")
    assert err["kind"] == "failed" and "Cannot connect to the Docker daemon" in err["message"], f"RTM-04: {err}"


def test_RTM_04_what_the_backend_does_not_allow_is_refused_with_its_message(make, broker):
    """RTM-04: the broker refuses the container: the kind `refused`, with what it said."""
    port = make(environ={"CLAUDE_SANDBOX_BROKER": str(broker.path)})
    err = port.error("workload.run", **GOOD)
    assert err["kind"] == "refused" and "not here" in err["message"], f"RTM-04: {err}"


# --- RTM-05: what the runtime offers ------------------------------------------------------------------------

@pytest.mark.parametrize("runtimes, there", [("runc", False), ("runc sysbox-runc", True), ("runc sysbox", False)])
def test_RTM_05_runtime_info_says_nested_containers_tun_and_kvm(make, runtimes, there):
    """RTM-05: runtime.info answers exactly {nested_containers, tun, kvm}: whether docker's runtimes have `sysbox-runc`; whether the host has
    the device /dev/net/tun; and the ID of the group /dev/kvm, a character device, belongs to, or false where there is none."""
    def device(path):
        try:
            return stat.S_ISCHR(os.stat(path).st_mode)
        except OSError:
            return False
    said = make(runtimes=runtimes).ok("runtime.info")
    assert said == {"nested_containers": there, "tun": device("/dev/net/tun"), "kvm": os.stat("/dev/kvm").st_gid if device("/dev/kvm") else False}, f"RTM-05: {said}"


# --- SEC-92: a workload's environment is secret ---------------------------------------------------------------

def test_SEC_92_a_value_of_a_workloads_environment_is_on_no_command_line_and_in_no_log_line(make):
    """SEC-92: a workload started, and one whose environment is refused, with diagnostics at debug: the
    value reaches the container in the body of Docker's API alone: on no docker command line, in no line
    the service logs."""
    secret = "hunter2-very-secret"
    port = make(environ={"CLAUDE_SANDBOX_LOG": "debug"})
    port.ok("workload.run", **GOOD, env={"TOKEN": secret})
    port.error("workload.run", name="claude-sandbox-probe-2", image=IMAGE, env={"TOKEN": secret + "\0"})
    [body] = port.docker.created()
    assert f"TOKEN={secret}" in body["Env"], "the value did not reach the container"
    lines = [c for c in port.docker.calls() if c[0] != "create"]  # a create goes to the API: its body, no argv
    assert lines and not [c for c in lines if secret in " ".join(c)], f"SEC-92: on docker's command line: {lines}"
    assert secret not in port.daemon.said(), f"SEC-92: in the service's log:\n{port.daemon.said()}"


# --- SBX-11: whose the port is ---------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["plugin:p", "agent:mine"])
def test_SBX_11_a_plugin_and_the_agent_of_the_run_may_ask_the_port(port, who):
    """SBX-11, SBX-08: `runtime` as the run's plugin and as its agent."""
    said = port.call("runtime", {"op": "workload.list", "args": {}}, who)
    assert said == {"ok": []}, f"SBX-11: {who}: {said}"


# --- SBX-40, SBX-41: what is not a plugin's to ask ------------------------------------------------------------------

ON_NETWORKS = {
    "network.create": {"name": "x", "labels": {"claude-sandbox.probe": "x"}, "outbound": True},
    "network.connect": {"network": "x", "name": "sandbox-abc123", "aliases": ["y"]},
    "network.disconnect": {"network": "x", "name": "sandbox-abc123"},
    "network.list": {"labels": {}},
    "network.remove": {"name": "x"},
}
STREAMS = {"workload.watch": {"labels": {}}, "workload.attach": {"name": "sandbox-abc123", "start": {"out": 0}}}


@pytest.mark.parametrize("who", ["plugin:p", "agent:mine"])
def test_SBX_40_an_operation_on_networks_and_a_stream_are_refused_by_name_asking_the_backend_nothing(port, who):
    """SBX-40: each operation on networks and both streams, well formed, through `runtime`, as a plugin of the run and as its
    agent: `refused`, naming the operation, docker asked nothing."""
    port.add("sandbox-abc123")
    before, wrong = port.asked(), {}
    for op, fields in {**ON_NETWORKS, **STREAMS}.items():
        said = port.call("runtime", {"op": op, "args": fields}, who)
        err = said.get("error") or {}
        if err.get("kind") != "refused" or op not in err.get("message", ""):
            wrong[op] = said
    assert not wrong, f"SBX-40: not refused by name: {wrong}"
    assert port.since(before) == [], f"SBX-40: docker was asked {port.since(before)}"


@pytest.mark.parametrize("who", ["plugin:p", "agent:mine"])
@pytest.mark.parametrize("op", ["workload.run", "register_container"])
def test_SBX_40_a_container_that_names_a_network_is_refused_and_starts_nothing(port, who, op):
    """SBX-40, NET-05: `networks` in a workload, by `runtime` and by `register_container`, with a way out (`outbound`) and
    without: `refused`, naming the field, docker asked nothing."""
    spec = {**GOOD, "networks": [{"name": "x", "aliases": ["y"]}]}
    asked = [("runtime", {"op": op, "args": spec})] if op == "workload.run" else \
        [("register_container", {"spec": spec}), ("register_container", {"spec": {**spec, "outbound": True}})]
    before = port.asked()
    for call, args in asked:
        err = rt.failed(port.call(call, args, who), call)
        assert err["kind"] == "refused" and "networks" in err["message"], f"SBX-40: {err}"
    assert port.since(before) == [], f"SBX-40: docker was asked {port.since(before)}"


def places(home) -> dict:
    """What there is at the places of volumes and secrets on Docker (ARCHITECTURE.md), and of a volume's labels: {path: a file's bytes}."""
    state = home / ".local/state/claude-sandbox"
    roots = [home / ".local/share/claude-sandbox", home / ".agent-workspaces", state / "agent/homes", state / "volumes", state / "credentials",
             *(d / "secrets" for d in (state.iterdir() if state.is_dir() else []))]
    return {str(p): p.read_bytes() if p.is_file() else None for r in roots if r.is_dir() for p in [r, *r.rglob("*")]}


@pytest.mark.parametrize("who, own, others", [("plugin:p", "plugin/p/0a1b2c/data", "plugin/q/0a1b2c/data"), ("agent:mine", "home/mine/0a1b2c", "data/other")])
def test_SBX_41_an_operation_on_volumes_or_secrets_is_refused_whichever_it_names_and_does_nothing(port, who, own, others):
    """SBX-41: each operation on volumes and secrets through `runtime`, on a volume the caller has and on another's, on the
    credentials of its run and of another: `refused`, naming the operation; docker is asked nothing, and nothing is made, changed or removed at the places of volumes and secrets.
    (JSON has no bytes, so `secret.put`'s `data` is a text here; whether the port itself refuses that, RTM-03, it is refused by the
    operation's name in either case.)"""
    home, state = port.sb.home, port.sb.home / ".local/state/claude-sandbox"
    for plugin in ("p", "q"):
        assert port.have("plugin_volume", {"name": "data"}, f"plugin:{plugin}") == f"plugin/{plugin}/0a1b2c/data"
    for place in (state / "agent/homes/mine/0a1b2c", home / ".local/share/claude-sandbox/data/other", *(state / f"credentials/runs/{r}/credentials" for r in SECRETS)):
        place.mkdir(parents=True)
        (place / "k").write_text("there")
    asked = [(op, {"name": name, **more}) for name in (own, others) for op, more in (("volume.create", {"labels": {}}), ("volume.path", {}), ("volume.remove", {}))]
    asked += [("volume.create", {"name": f"{own}-new", "labels": {}}), ("volume.list", {}), ("volume.list", {"labels": {"claude-sandbox.probe": "x"}})]
    asked += [(op, {"name": f"credentials/{r}", "key": "k", **more}) for r in SECRETS for op, more in (("secret.put", {"data": "x"}), ("secret.remove", {}))]
    before, there, wrong = port.asked(), places(home), []
    for op, fields in asked:
        said = port.call("runtime", {"op": op, "args": fields}, who)
        err = said.get("error") or {}
        if err.get("kind") != "refused" or op not in err.get("message", ""):
            wrong.append((op, fields, said))
    assert not wrong, f"SBX-41: not refused by name: {wrong}"
    assert port.since(before) == [], f"SBX-41: docker was asked {port.since(before)}"
    now = places(home)
    assert now == there, f"SBX-41: changed: {[p for p in {*now, *there} if now.get(p, 0) != there.get(p, 0)]}"


SECRETS = (rt.RUN, "0d1e2f-1a2b3c4d")  # the runs whose credentials SBX-41's are: this one's and another
