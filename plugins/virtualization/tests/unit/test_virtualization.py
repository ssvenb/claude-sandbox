"""plugins/virtualization: Docker under Sysbox and the VMs on the host's KVM: what the build and the boot get, and how the host stage starts the KVM broker, over a stand-in for the services. The broker itself: test_broker.py."""
import functools
import http.server
import json
import os
import re
import subprocess
import threading
import types

import pytest
from support.harness import REPO, load, stage
from support.poll import until

from services.sandbox.host import reach


def test_virtualization_off_builds_in_neither(sb):
    run = sb.plugin("virtualization").ok()
    assert run.builds == {"WITH_DOCKER": "0", "WITH_KVM": "0"} and run.spec == []


def test_virtualization_is_the_projects_setting(sb):
    """Docker and KVM are what the project needs: its file says, not a role."""
    sb.docker(runtimes="sysbox-runc")
    path = sb.config({"plugins": {"virtualization": {"enabled": True, "docker": True}}})
    assert __import__("json").loads(path.read_text())["plugins"]["virtualization"] == {"enabled": True, "docker": True}
    assert sb.plugin("virtualization").ok().env == {"VIRTUALIZATION_DOCKER": "1"}


def test_virtualization_docker_runs_the_sandbox_under_sysbox_without_the_host_socket(sb):
    sb.docker(runtimes="io.containerd.runc.v2 runc sysbox-runc")
    run = sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").ok()
    assert run.spec == ["env:VIRTUALIZATION_DOCKER=1", "feature:sysbox"]  # never the host's socket
    assert run.builds == {"WITH_DOCKER": "1", "WITH_KVM": "0"} and run.env == {"VIRTUALIZATION_DOCKER": "1"}


@pytest.mark.parametrize("fails", [False, True])
def test_virtualization_docker_needs_sysbox(sb, fails):
    sb.docker(runtimes="io.containerd.runc.v2 runc", info_fails=fails)
    sb.plugin("virtualization", VIRTUALIZATION_DOCKER="1").dies("needs the Sysbox runtime")


# --- plugin.py's start, with a device of its own (/dev/kvm or not, on any host) -------------------

virtualization = load("plugins/virtualization/plugin.py")
BROKER = "claude-sandbox-plugin-5e55-virtualization-broker"
VM = "claude-sandbox-kvm-0a1b2c"


class Gone(Exception):
    kind, message = "not_found", "no such container"


class Run:
    """A stand-in for the run's context: what start() hands the sandbox and the build, in order (`.spec`, `.builds`), what it asks of the services (`.asked`); `.containers` {name: its state}, `.logs`; `.probe` what the container that tries the device says."""

    def __init__(self, info=None, **env):
        self.env, self.spec, self.builds, self.info = {"RUN_ID": "0a1b2c", **env}, [], {}, info
        self.images, self.build, self.asked, self.containers, self.logs, self.probe = [], {"exit": 0, "output": ""}, [], {}, {}, ({"kvm": None, "forwards": "0"}, 0)
        self.exits, self.removed, self.data = [], [], types.SimpleNamespace(remove=lambda *which: self.removed.append(which))
        self.fails = {}

    def pass_build_arg(self, name, value):
        self.builds[name] = value

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def pass_feature(self, name):
        self.spec.append(f"feature:{name}")

    def plugin_volume(self, name):
        return f"plugin/virtualization/0a1b2c/{name}"

    def register_container(self, spec):
        self.asked.append(("register", spec))
        if "register" in self.fails:
            raise self.fails["register"]
        said, status = self.probe
        self.containers[spec["name"]], self.logs[spec["name"]] = {"state": "ended", "exit": status}, said if isinstance(said, str) else json.dumps(said) + "\n"
        return spec["name"]

    def start_process(self, name, command, files=(), serves=None):
        self.asked.append(("process", name, command, serves))
        self.containers[BROKER] = {"state": "running", "exit": None}
        return BROKER

    def on_exit(self, fn):
        self.exits.append(fn)

    def runtime(self, op, args=None):
        self.asked.append((op, args))
        if op == "runtime.info":
            if isinstance(self.info, Exception):
                raise self.info
            return self.info
        if op == "image.list":
            return [{"names": [n]} for n in self.images]
        if op == "image.build":
            return self.build
        if args["name"] not in self.containers:
            raise Gone()
        if op == "workload.inspect":
            return self.containers[args["name"]]
        if op == "workload.log":
            return "\n".join(self.logs.get(args["name"], "").splitlines()[-args.get("tail", 1000):])
        assert op == "workload.remove"
        return self.containers.pop(args["name"])

    def of(self, op):
        return [what[1] for what in self.asked if what[0] == op]

    def die(self, message):
        raise RuntimeError(message)


@pytest.fixture
def kvm(monkeypatch):
    """`kvm(**env)`: a run with kvm on, whose broker answers at once."""
    monkeypatch.setattr(virtualization, "answers", lambda name: name == BROKER)
    monkeypatch.setattr(virtualization, "WATCH", 0.02)
    monkeypatch.setattr(virtualization, "LOOK", 0.01)
    runs = []

    def run(**env):
        runs.append(Run({"kvm": 108, "nested_containers": False}, VIRTUALIZATION_KVM="1", **{f"VIRTUALIZATION_{k}": v for k, v in env.items()}))
        return runs[-1]
    yield run
    for one in runs:
        for fn in one.exits:
            fn()


@pytest.mark.parametrize("info", [{"kvm": False}, {}, RuntimeError("no Docker")])
def test_VIRT_06_kvm_refuses_a_host_without_the_device_or_that_is_not_known(info):
    run = Run(info, VIRTUALIZATION_KVM="1")
    with pytest.raises(RuntimeError, match="/dev/kvm not found — virtualisation off in firmware"):
        virtualization.start(run)
    assert [what[0] for what in run.asked] == ["runtime.info"]


@pytest.mark.parametrize("group", [108, 0])
def test_VIRT_05_VIRT_12_VIRT_17_the_image_is_built_the_device_tried_and_the_broker_started(kvm, group):
    run = kvm()
    run.info["kvm"] = group
    virtualization.start(run)
    [build] = run.of("image.build")
    assert re.fullmatch(r"claude-sandbox-kvm:[0-9a-f]{16}", build["name"]) and reach.refused("image.build", build) is None
    [probe] = run.of("register")
    assert probe["name"] == VM and probe["image"] == build["name"] and probe["args"][-1] == "probe" and probe["user"] == f"{os.getuid()}:{group}" and probe["unprivileged"] is True
    assert probe["features"] == ["kvm"] and probe["outbound"] is True and "cleanup" not in probe and VM not in run.containers  # gone again
    [(_, name, command, port)] = [what for what in run.asked if what[0] == "process"]
    args = dict(zip(command[1::2], command[2::2]))
    assert (name, command[0], port) == ("broker", "host/broker.py", 7023) and command.index("--own")
    assert " ".join(command[1:]) == (f"--port 7023 --run-id 0a1b2c --image {build['name']} --group {group} --own --host-vms 2 --cpus 2 --memory-gb 4 --disk-gb 20 --image-gb 10 --idle-minutes 5") and args["--group"] == str(group)
    assert run.spec == ["env:VIRTUALIZATION_KVM=1", *(f"env:VIRTUALIZATION_{k}" for k in ("CPUS=2", "MEMORY_GB=4", "DISK_GB=20", "IMAGE_GB=10", "IDLE_MINUTES=5", "HOST_VMS=2"))]  # no feature
    assert run.builds == {"WITH_DOCKER": "0", "WITH_KVM": "1"}
    order = [what[0] for what in run.asked]
    assert order.index("image.build") < order.index("register") < order.index("process")


def test_VIRT_17_an_image_that_is_there_is_not_built_again_and_other_settings_have_another(kvm):
    run = kvm()
    virtualization.start(run)
    name = run.of("image.build")[0]["name"]
    again = kvm(CPUS="4", HOST_VMS="1")  # which are none of the image's
    again.images = [name]
    virtualization.start(again)
    assert not again.of("image.build")
    others = []
    for env in ({"IMAGE": "https://example.com/i", "IMAGE_SHA256": "A" * 64}, {"IMAGE": "https://example.com/i", "IMAGE_SHA256": "b" * 64}, {"IMAGE": "https://example.com/i", "IMAGE_SHA256": "b" * 64, "DISK_GB": "30"}):
        virtualization.start(run := kvm(**env))
        others.append(run.of("image.build")[0]["name"])
        assert "--own" not in next(what[2] for what in run.asked if what[0] == "process")
    assert len({name, *others}) == 4


def test_VIRT_16_the_settings_are_handed_to_the_broker(kvm):
    virtualization.start(run := kvm(HOST_VMS="5", CPUS="6", MEMORY_GB="7", IDLE_MINUTES="0", DISK_GB="8", IMAGE_GB="9"))
    command = next(what[2] for what in run.asked if what[0] == "process")
    assert " ".join(command).endswith("--host-vms 5 --cpus 6 --memory-gb 7 --disk-gb 8 --image-gb 9 --idle-minutes 0")


def test_the_recipe_has_the_program_and_the_checked_image_and_nothing_left_to_fill_in():
    own = virtualization.recipe({"own": True, "url": "https://example.com/own", "sha256": "a" * 64, "disk_gb": 20})
    other = virtualization.recipe({"own": False, "url": "https://example.com/other", "sha256": "b" * 64, "disk_gb": 7})
    program = (REPO / "plugins/virtualization/host/vm.py").read_text()
    for text in (own, other):
        assert program in text and not re.search(r"@[A-Z0-9]+@", text) and reach.refused("image.build", {"name": "claude-sandbox-kvm", "recipe": text}) is None
    assert f"--checksum=sha256:{'a' * 64} https://example.com/own " in own and "vmlinuz" in own and "vm.py check /image" not in own
    assert f"--checksum=sha256:{'b' * 64} https://example.com/other " in other and "vm.py check /image.qcow2 7 " in other and "vmlinuz" not in other.replace(program, "")


@pytest.mark.parametrize("env, why", [
    ({"IMAGE": "https://example.com/i"}, "imageSha256.*there is none"), ({"IMAGE": "https://example.com/i", "IMAGE_SHA256": "abc"}, "imageSha256.*it is none"), ({"DISK_GB": "2"}, "diskGb.*needs 3 GiB"),
    *(({"IMAGE": url, "IMAGE_SHA256": "a" * 64}, "no http or https URL") for url in ("ftp://x/i", "/etc/passwd", "https://x/i /b\nRUN evil", "https://x/$HOME", 'https://x/"i', "https://x/i\n"))])
def test_VIRT_18_settings_of_an_image_that_cannot_be_built_stop_the_run_before_anything_is(kvm, env, why):
    run = kvm(**env)
    with pytest.raises(RuntimeError, match=why):
        virtualization.start(run)
    assert [what[0] for what in run.asked] == ["runtime.info"]


def test_VIRT_18_a_build_that_fails_stops_the_run_with_its_last_lines(kvm):
    run = kvm()
    run.build = {"exit": 1, "output": "\n".join(f"line {n}" for n in range(40)) + "\nERROR: 404 Not Found\n"}
    with pytest.raises(RuntimeError, match="(?s)could not be built.*line 39.*404 Not Found") as e:
        virtualization.start(run)
    assert "line 20\n" not in str(e.value) and not run.of("register")


@pytest.mark.parametrize("there", [False, True])
def test_VIRT_18_an_image_that_its_url_has_not_is_said_so_though_docker_names_another_sum(kvm, tmp_path, there):
    """Regression: of a 404 Docker's ADD --checksum says `digest mismatch`, the sum of the error's page."""
    (tmp_path / "i").touch()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(type("Quiet", (http.server.SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=tmp_path))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    run = kvm(IMAGE=f"http://127.0.0.1:{server.server_port}/{'i' if there else 'none'}", IMAGE_SHA256="a" * 64)
    run.build = {"exit": 1, "output": "ERROR: failed to solve: digest mismatch sha256:b: sha256:a\n"}
    with pytest.raises(RuntimeError, match="digest mismatch") as e:
        virtualization.start(run)
    server.shutdown()
    server.server_close()
    assert ("404" in str(e.value)) is not there


@pytest.mark.parametrize("probe, why", [
    (({"kvm": "Permission denied", "forwards": "0"}, 0), "/dev/kvm.*group 108: Permission denied"), (({"kvm": None, "forwards": "1"}, 0), r"sudo \./install-host\.sh"), (("", 139), "/dev/kvm.*exit status 139"),
    (("python3: no such file\n", 127), "no such file")])
def test_VIRT_13_VIRT_14_a_container_that_cannot_be_a_vms_stops_the_run(kvm, probe, why):
    run = kvm()
    run.probe = probe
    with pytest.raises(RuntimeError, match=why):
        virtualization.start(run)
    assert VM not in run.containers and not [what for what in run.asked if what[0] == "process"]


def test_VIRT_13_a_container_that_docker_cannot_start_too(kvm):
    run = kvm()
    run.fails["register"] = RuntimeError("error gathering device information")
    with pytest.raises(RuntimeError, match="/dev/kvm.*group 108: error gathering"):
        virtualization.start(run)


def test_VIRT_15_a_broker_that_ends_or_does_not_answer_stops_the_run_with_its_last_20_lines(kvm, monkeypatch):
    monkeypatch.setattr(virtualization, "answers", lambda name: False)
    monkeypatch.setattr(virtualization, "READY", 0.1)
    for ends, why in ((True, "exited during its start (status 7)"), (False, "did not answer on its port 7023")):
        run = kvm()
        run.logs[BROKER] = "\n".join(f"line <{n}>" for n in range(1, 31))
        start = run.start_process
        run.start_process = lambda *a, **k: start(*a, **k) and run.containers.update({BROKER: {"state": "ended", "exit": 7}} if ends else {}) or BROKER
        with pytest.raises(RuntimeError) as e:
            virtualization.start(run)
        assert why in str(e.value) and re.findall(r"line <(\d+)>", str(e.value)) == [str(n) for n in range(11, 31)]


def test_VIRT_15_it_answers_once_it_ends_a_connection_without_the_secret(monkeypatch):
    import socket
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(virtualization, "PORT", server.getsockname()[1])
        threading.Thread(target=lambda: server.accept()[0].close(), daemon=True).start()
        assert virtualization.answers("127.0.0.1") is True
    assert virtualization.answers("127.0.0.1") is False


def test_VIRT_38_a_broker_that_ends_is_warned_of_and_its_vm_counts_until_that_is_gone(kvm, capsys):
    virtualization.start(run := kvm())
    run.containers[VM] = {"state": "running", "exit": None}
    run.logs[BROKER] = "its last word"
    run.containers[BROKER] = {"state": "ended", "exit": 137}
    warned = []
    assert until(lambda: warned.append(capsys.readouterr().err) or "its last word" in "".join(warned))
    assert "137" in "".join(warned) and not run.removed
    del run.containers[VM]
    assert until(lambda: run.removed) and run.removed == [("plugin", "vms/0a1b2c")]


def test_the_sessions_end_is_no_brokers_that_is_warned_of(kvm, capsys):
    virtualization.start(run := kvm())
    for fn in run.exits:
        fn()
    run.containers[BROKER] = {"state": "ended", "exit": 0}
    assert until(lambda: not [t for t in threading.enumerate() if t.name == "kvm broker" and t.is_alive()])
    assert "broker" not in capsys.readouterr().err and not run.removed


def test_both_sides_have_the_ports_and_the_names():
    """What is written down twice, as the two run apart."""
    host = REPO / "plugins/virtualization"
    assert f'BROKER = ("virtualization", {virtualization.PORT})' in (host / "bin/kvm").read_text()
    broker, vm = load("plugins/virtualization/host/broker.py"), load("plugins/virtualization/host/vm.py")
    assert (broker.CONTROL, broker.SSH) == (vm.PORT, vm.SSH) and broker.ALIVE * 3 < vm.SILENCE == 20 and virtualization.OUTLIVES > vm.SILENCE
    assert (host / "host/broker.py").stat().st_mode & 0o111 and (host / "bin/kvm").stat().st_mode & 0o111


VALUES = {"VIRTUALIZATION_KVM": "1", "VIRTUALIZATION_CPUS": "3", "VIRTUALIZATION_MEMORY_GB": "6", "VIRTUALIZATION_DISK_GB": "40", "VIRTUALIZATION_IMAGE_GB": "11", "VIRTUALIZATION_IDLE_MINUTES": "7", "VIRTUALIZATION_HOST_VMS": "9"}


def test_VIRT_09_the_agent_is_briefed_by_the_runs_settings(sb):
    said = " ".join(stage(sb, "virtualization", PLUGIN_DIR=REPO / "plugins/virtualization", **VALUES).prompt.split())
    for what in ("`kvm up`", "`ssh kvm`", "3 CPUs", "6 GiB of memory", "a disk of 40 GiB", "11 GiB at most", "after 7 minutes", "`nohup`", "limited to 9", "no /dev/kvm in this sandbox"):
        assert what in said, what
    assert "@" not in said and "~" not in said
    said = stage(sb, "virtualization", PLUGIN_DIR=REPO / "plugins/virtualization", **{**VALUES, "VIRTUALIZATION_IDLE_MINUTES": "0"}).prompt
    assert "minutes" not in said and "nohup" not in said and "@" not in said and "~" not in said
    assert "kvm" not in stage(sb, "virtualization", VIRTUALIZATION_DOCKER="1").prompt


def test_VIRT_31_ssh_knows_the_vm_and_a_second_boot_names_it_once(sb):
    (sb.home / ".ssh").mkdir()
    (sb.home / ".ssh/config").write_text("Host other\n  User me\n")
    for _ in range(2):
        stage(sb, "virtualization", PLUGIN_DIR=REPO / "plugins/virtualization", **VALUES)
    assert (sb.home / ".ssh/config").read_text() == "Include kvm.conf\n\nHost other\n  User me\n"
    conf = (sb.home / ".ssh/kvm.conf").read_text()
    for what in ("Host kvm\n", f"ProxyCommand {REPO}/plugins/virtualization/bin/kvm proxy\n", f"KnownHostsCommand {REPO}/plugins/virtualization/bin/kvm hostkeys\n", f"IdentityFile {sb.home}/.ssh/kvm_ed25519\n", "StrictHostKeyChecking yes\n"):
        assert what in conf
    assert {(sb.home / ".ssh" / name).stat().st_mode & 0o777 for name in ("config", "kvm.conf")} == {0o600}


@pytest.mark.parametrize("docker, kvm_, has", [("0", "1", {"qemu-utils", "openssh-client"}), ("0", "0", set())])
def test_VIRT_07_the_agents_image_has_qemu_img_and_an_ssh_client_and_no_qemu(tmp_path, docker, kvm_, has):
    log = tmp_path / "log"
    log.touch()
    for name in ("apt-get", "ln", "rm"):
        (tmp_path / name).write_text(f'#!/bin/sh\necho "{name} $*" >>"{log}"\n')
        (tmp_path / name).chmod(0o755)
    done = subprocess.run(["/bin/sh", str(REPO / "plugins/virtualization/install.sh")], env={"PATH": str(tmp_path), "WITH_DOCKER": docker, "WITH_KVM": kvm_}, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    calls = log.read_text().splitlines()
    assert {w for line in calls if " install " in line for w in line.split()[2:] if not w.startswith("-") and w != "install"} == has
    assert ("ln -sf /opt/plugins/virtualization/bin/kvm /usr/local/bin/kvm" in calls) is bool(has)


def test_a_switch_set_but_not_1_is_off():
    run = Run(VIRTUALIZATION_DOCKER="", VIRTUALIZATION_KVM="0")
    virtualization.start(run)
    assert run.spec == [] and run.builds == {"WITH_DOCKER": "0", "WITH_KVM": "0"}


@pytest.mark.parametrize("ip, dnsmasq, starts", [(0, 0, True), (1, 0, False), (0, 2, False)])
def test_a_resolver_that_does_not_start_is_warned_of_once_and_the_daemon_started_all_the_same(sb, ip, dnsmasq, starts):
    """VIRT-10, VIRT-11: with it, the daemon hands its containers its address; without it, it has them as it would."""
    log = sb.tmp / "dockerd.log"
    script = (REPO / "plugins/virtualization/root-init.sh").read_text()
    script = script.replace(">/var/log/dockerd.log", f">{log}").replace("[ -x /usr/bin/dockerd ]", "true")
    (sb.tmp / "root-init.sh").write_text(script)
    sb.stub("ip", f"echo ip says why; exit {ip}\n")
    sb.stub("dnsmasq", f"echo dnsmasq says why >&2; exit {dnsmasq}\n")
    sb.stub("dockerd", f'echo "$*" >"{sb.tmp}/dockerd.argv"\nexec sleep 3\n')
    sb.stub("docker", f'[ -s "{sb.tmp}/dockerd.argv" ] || [ -e "{sb.tmp}/dockerd.argv" ]\n')
    run = sb.sh(f'. {sb.tmp}/root-init.sh\necho "the boot goes on"', VIRTUALIZATION_DOCKER="1").ok()
    assert run.out.splitlines()[-1] == "the boot goes on"
    warned = [line for line in run.err.splitlines() if line.strip()]
    assert len(warned) == (0 if starts else 1), run.err
    assert starts or "may not resolve the names the sandbox resolves" in warned[0]
    argv = (sb.tmp / "dockerd.argv").read_text().split()
    assert argv == (["--dns", "192.0.2.53", "--dns-opt", "timeout:5"] if starts else [])
