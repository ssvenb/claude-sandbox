"""The compose file that install-host.sh has root's program write (REQUIREMENTS.md › Services › The services' containers: STK-01, STK-02, STK-05, STK-10, STK-11, STK-14, STK-27, STK-48;
› Installation and running: INST-08, INST-144, INST-158, INST-165; SECURITY.md: SEC-96, SEC-107, SEC-109, SEC-110, SEC-111, INST-95), for stage 4 and steps 5.6, 5.7 and 5.12 of stage 5, over a host of stand-ins (installers.py): the file as
Docker Compose itself reads it (`docker compose config`, which starts nothing), and what `tests/unit/test_architecture.py` says of a template that opens a container. What the running
containers then are: test_stack.py."""
import ipaddress
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

from acceptance import architecture as arch
from acceptance.installers import calls, changes, file_hosts
from acceptance.services import PORTS
from acceptance.stack_stub import BESIDE, EVERY, IN_THE_STACK, TEMPLATE, image_of, template_version

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")
OTHERS = [*IN_THE_STACK, *BESIDE]  # what this file is about; the drivers' containers, the web server's and the sign-in's: test_stack_file_web.py
KEEPING = {n: (n,) for n in IN_THE_STACK if n not in ("poll", "sandbox")}  # SVC-10: each one's directory; the polling service has none
STATE, BROKER = ".local/state/claude-sandbox", "/run/claude-sandbox"
INSIDE = "/home/sandbox"  # the home directory of each container (STK-40)
KEPT = "/var/lib/claude-sandbox/1001/"  # what root's program keeps of the stack, where it lies (STK-29)
PLACES = {f"{STATE}/agent/homes": "state/homes", STATE: "state", ".agent-workspaces": "workspaces", ".local/share/claude-sandbox": "data"}  # ARCHITECTURE.md, The stack's volume


# What root's program hands each container as it starts (STK-40, STK-16): the account of its uid, and the host's certificate authorities.
OF_ITSELF, TRUSTED = ("/etc/passwd", "/etc/group"), ("/etc/ssl/", "/usr/local/share/ca-certificates")


def written(host, *args) -> dict:
    """The compose file install-host.sh writes for `svc`, uid and gid 1001, as Docker Compose reads it."""
    host.root()
    done = host.install_host(*args)
    assert done.returncode == 0, done.stdout + done.stderr
    return read(host)


def read(host) -> dict:
    file = host.compose / "compose.yml"
    assert file.is_file() and not file.is_symlink(), f"STK-02: install-host.sh wrote no {file}"
    docker = shutil.which("docker")
    if docker is None:
        assert not os.environ.get("CI"), "Docker's compose plugin is needed"
        pytest.skip("Docker's compose plugin reads the file")
    read = subprocess.run([docker, "compose", "-f", str(file), "config", "--format", "json"], capture_output=True, text=True, cwd="/", env={"PATH": os.environ["PATH"], "HOME": str(host.tmp)})
    assert read.returncode == 0, f"STK-02: Docker Compose does not take the file: {read.stderr}"
    return json.loads(read.stdout)


def of(file: dict, name: str) -> dict:
    """What the file says of that service."""
    assert name in file["services"], f"STK-01: the compose file has no service {name}: {sorted(file['services'])}"
    return file["services"][name]


def mounts_of(name: str) -> dict:
    """What the service has mounted of NAME's to write to (ARCHITECTURE.md, The stack): {its path below the home directory}."""
    its = {f"{STATE}/{d}" for d in KEEPING.get(name, ())}
    return its | ({f"{STATE}/agent/homes"} if name == "agent" else set()) | ({f"{STATE}/sessions", f"{STATE}/runs", f"{STATE}/volumes", f"{STATE}/agent/homes", ".agent-workspaces", ".local/share/claude-sandbox"} if name == "sandbox" else set())


def test_STK_02_STK_01_STK_30_the_file_has_the_seven_services_and_the_containers_of_STK_30_and_no_other(host):
    """STK-01, STK-02, STK-30, SVC-01: the project `claude-sandbox`; a service by each name of SVC-71, `jobs` and `sweep`, the drivers' and the web server's, and not the sign-in's, which runs with an option alone, and which the stack's command would else start; of the first nine the image that STK-38 gives each, the command the daemon's or a program
    in that image; its template's version kept. The file is root's alone to read and to write (0600), and the one file there."""
    found = written(host)
    assert found["name"] == "claude-sandbox" and set(found["services"]) == set(EVERY), f"STK-02: {sorted(found['services'])}"
    for name, s in ((n, found["services"][n]) for n in OTHERS):
        assert re.search(rf"(^|/){image_of(name)}(?=$|[:@])", s["image"]) and "build" not in s, f"STK-02: {name}: {s['image']}"
        words = [*(s.get("entrypoint") or []), *(s.get("command") or [])]
        assert any(f"/opt/claude-sandbox/src/services/{name.replace('-', '_')}/" in w if name in IN_THE_STACK else w.startswith("/opt/claude-sandbox/") for w in words), f"STK-02: {name} runs {words}"
        assert s["restart"] == "unless-stopped", f"STK-04: {name}: {s.get('restart')}"
    text = (host.compose / "compose.yml").read_text()
    assert template_version() is not None and f"x-claude-sandbox-version: {template_version()}\n" in text, "STK-09: the file does not say its template's version"
    assert (host.compose / "compose.yml").stat().st_mode & 0o777 == 0o600 and host.compose.stat().st_mode & 0o022 == 0 and [p.name for p in host.compose.iterdir()] == ["compose.yml"], f"STK-02: {sorted(host.compose.iterdir())}"
    assert "${" not in text.replace("$${", ""), "STK-02: the file names a variable, so that Compose does not have all from it"


@pytest.mark.parametrize("name", OTHERS)
def test_STK_02_SEC_110_a_container_is_NAMEs_with_nothing_to_gain(host, name):
    """STK-02, SEC-110, SEC-107, STK-10, STK-11: NAME's uid and gid, and the home of STK-40; no capability, none to be had, a read-only root with a /tmp, an init process, no forwarding; the sandbox service's port, its manifest's, published on
    127.0.0.1 alone, and no other service's (SEC-96) nor any of these others' (SEC-129); its lines in the host's journal as claude-sandbox-<name>; none of the keys that open a container."""
    s = of(written(host), name)
    assert str(s["user"]) == "1001:1001" and s["environment"].get("HOME", INSIDE) == INSIDE, f"STK-02, STK-40: {s['user']}, {s['environment']}"
    assert s["cap_drop"] == ["ALL"] and s["read_only"] is True and s["init"] is True and any(o.startswith("no-new-privileges") for o in s["security_opt"]), f"SEC-110: {s}"
    assert any(t.split(":")[0] == "/tmp" for t in ([s["tmpfs"]] if isinstance(s.get("tmpfs"), str) else s.get("tmpfs") or [])) or \
        any(v["type"] == "tmpfs" and v["target"] == "/tmp" for v in s.get("volumes", [])), "SEC-110: no /tmp"
    assert str(s["sysctls"]["net.ipv4.ip_forward"]) == "0" and {str(v) for k, v in s["sysctls"].items() if k.endswith("rp_filter")} == {"1"}, f"SEC-107: {s['sysctls']}"
    ports = [(p.get("host_ip"), str(p["published"]), p["target"]) for p in s.get("ports") or []]
    assert ports == ([("127.0.0.1", str(PORTS[name]), PORTS[name])] if name == "sandbox" else []), f"STK-10, SEC-96, SEC-129: {ports}"
    assert s["logging"]["driver"] == "journald" and s["logging"]["options"]["tag"] == f"claude-sandbox-{name}", f"STK-11: {s['logging']}"
    opened = [k for k in ("privileged", "cap_add", "devices", "network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup", "env_file", "device_cgroup_rules", "group_add") if s.get(k)]
    assert not opened, f"STK-14: {name} has {opened}"


@pytest.mark.parametrize("name", IN_THE_STACK)
def test_STK_02_SEC_109_STK_48_SEC_111_a_service_mounts_its_own_places_of_the_volume_and_roots_key(host, name):
    """ARCHITECTURE.md's list, SEC-109, SEC-111, SEC-128, INST-95: mounted are the service key, read-only, and the service's own directories, each at its path on the host; each directory by its place in the
    stack's volume (`subpath`), so that Docker looks it up each time, and the key where root keeps it; none of NAME's paths is a source, and Docker makes no missing one; no socket. The sandbox service alone has, read-only and by its own path, the directory of the Docker broker's socket, never the socket itself, which is another file after a restart."""
    s = of(written(host), name)
    binds = {v["target"]: v for v in s["volumes"] if v["type"] != "tmpfs" and v["target"] not in OF_ITSELF and not v["target"].startswith(TRUSTED)}
    wanted = {f"{INSIDE}/{STATE}/service.key": True, **{f"{INSIDE}/{d}": False for d in mounts_of(name)},
              **({BROKER: True} if name == "sandbox" else {})}
    assert {t: v.get("read_only", False) for t, v in binds.items()} == wanted, f"STK-14: {sorted(binds)}"
    for target, v in binds.items():
        if v.get("read_only"):
            assert v["type"] == "bind" and (v["source"].startswith(KEPT) or target == v["source"] == BROKER), f"SEC-109: {target} is mounted from {v}"
            assert v.get("bind", {}).get("create_host_path") is False, f"SEC-109: Docker makes {v['source']} where it is missing"
        else:
            its = target.removeprefix(f"{INSIDE}/")
            of_, place = next((o, p) for o, p in PLACES.items() if its == o or its.startswith(f"{o}/"))
            assert v["type"] == "volume" and v["volume"]["subpath"] == place + its[len(of_):], f"SEC-109, STK-21: {target} is mounted from {v}"
    assert "docker.sock" not in json.dumps(s) and "broker.sock" not in json.dumps(s), "SEC-111"


TOKENS = {"sweep": "driver.token", "jobs": "executor.token"}


@pytest.mark.parametrize("name", BESIDE)
def test_STK_02_SEC_109_SEC_122_a_container_beside_the_services_mounts_its_token_and_the_environment_file_and_no_key(host, name):
    """ARCHITECTURE.md's list, STK-14, SVC-33, SEC-109, SEC-129: the file has the sweep's and the stack's executor's container mount, read-only, its own token and the environment file, each from root's place, and nothing else: not the service key, not another's token, not the broker's directory, no directory of the home (USR-01). The certificates that the executor alone
    has besides (STK-37) are an option of the stack's, for whose place this file may have a mount more, from root's place and read-only like the others."""
    s = of(written(host), name)
    binds = [v for v in s.get("volumes") or [] if v["type"] != "tmpfs" and v["target"] not in OF_ITSELF and not v["target"].startswith(TRUSTED)]
    assert all(v["type"] == "bind" and v.get("read_only") is True and v["source"].startswith(KEPT) and v.get("bind", {}).get("create_host_path") is False for v in binds), f"SEC-109: {binds}"
    names = sorted(v["target"].rpartition("/")[2] for v in binds)
    more = [v["target"] for v in binds if v["target"].rpartition("/")[2] not in (TOKENS[name], "environment")]
    assert {TOKENS[name], "environment"} <= set(names) and len(more) <= (name == "jobs") and not [at for at in more if at.startswith(str(host.svc_home))], f"STK-14: {name} mounts {[v['target'] for v in binds]}"


@pytest.mark.parametrize("name", EVERY)
def test_STK_40_STK_16_a_container_is_handed_its_account_and_the_hosts_authorities_by_root(host, name):
    """STK-40, STK-16, SEC-109: each container of the three images has mounted, read-only and from root's place, an /etc/passwd and the certificate authorities that Python's and OpenSSL's programs go by; the web server's, of an image of its driver's own that connects to nobody, neither."""
    its = {v["target"]: v for v in of(written(host), name).get("volumes") or [] if v["type"] != "tmpfs"}
    handed = [v for at, v in its.items() if at in OF_ITSELF or at.startswith(TRUSTED)]
    if name == "web-server":
        assert not handed
        return
    assert "/etc/passwd" in its and [at for at in its if at.startswith(TRUSTED)], f"STK-40, STK-16: {name} has mounted {sorted(its)}"
    assert all(v.get("read_only") is True and v["source"].startswith(KEPT) and v["bind"]["create_host_path"] is False for v in handed), f"SEC-109: {handed}"


def test_STK_02_STK_40_nothing_in_the_file_names_the_users_home(host):
    """STK-02, STK-40, SEC-109: neither NAME's home directory nor their name is anywhere in the file."""
    written(host)
    text = (host.compose / "compose.yml").read_text()
    found = [line.strip() for line in text.splitlines() if str(host.svc_home) in line or re.search(r"\bsvc\b", line)]
    assert not found, f"STK-40: {found[:5]}"


def test_STK_01_NET_06_every_other_service_starts_after_the_sandbox_service(host):
    """ARCHITECTURE.md, The stack, Order (SVC-37, NET-06): each of the other services `depends_on` the sandbox service's container, and that one on none: whenever the stack is brought up it is there first, to connect the others to the runs that are open."""
    services = {n: s for n, s in written(host)["services"].items() if n in IN_THE_STACK}
    after = {name: sorted(s.get("depends_on") or {}) for name, s in services.items()}
    assert after == {name: ["sandbox"] if name != "sandbox" else [] for name in IN_THE_STACK}, f"NET-06: {after}"


def its_service(labels: dict) -> str | None:
    return labels.get("claude-sandbox.service")


def test_STK_01_NET_06_a_services_container_is_known_by_its_label_to_the_sandbox_service(host):
    """NET-06, SEC-119 (ARCHITECTURE.md, Which container is which service's): each service's container has the label `claude-sandbox.service: <name>`, by which the sandbox service finds and watches it, and the owner's, without which the broker connects it to no network of a run's (SEC-106)."""
    labels = {name: s.get("labels") or {} for name, s in written(host)["services"].items()}
    assert {n: (its.get("claude-sandbox.service"), str(its.get("claude-sandbox.owner"))) for n, its in labels.items() if n in IN_THE_STACK} == {n: (n, "1001") for n in IN_THE_STACK}, f"NET-06: {labels}"
    joins = [n for n in BESIDE if its_service(labels.get(n) or {})]
    assert not joins, f"NET-06, SEC-129: {joins} would be put on the runs' networks as a service"


def test_STK_02_NET_09_INST_144_the_services_are_on_one_network_of_the_sandboxs_range(host):
    """STK-02, STK-22, INST-144, NET-09: of volumes the file has the stack's alone, by its name and as `external`, so that no command of Compose's removes it (ARCHITECTURE.md, The stack's volume); the services are on one network, `services`, and on no other, with a way out, whose addresses are of the range the broker takes the runs' networks from, the one `--network-range` gives; the credential proxy's
    container and the stack's executor's alone of these have the name host.docker.internal for the host."""
    found = written(host, "--network-range", "10.77.0.0/16")
    assert [(v["name"], v.get("external")) for v in (found.get("volumes") or {}).values()] == [("claude-sandbox-1001", True)], f"STK-22: {found.get('volumes')}"
    found["services"] = {n: of(found, n) for n in OTHERS}
    assert {tuple(s["networks"]) for s in found["services"].values()} == {("services",)}, f"STK-02: {found['networks']}"
    net = found["networks"]["services"]
    assert not net.get("internal") and not net.get("external") and not net.get("enable_ipv6"), f"ARCHITECTURE.md, The stack: {net}"
    [config] = net["ipam"]["config"]
    assert ipaddress.ip_network(config["subnet"]).subnet_of(ipaddress.ip_network("10.77.0.0/16")), f"INST-144: {config}"
    hosts = {n: s.get("extra_hosts") for n, s in found["services"].items() if s.get("extra_hosts")}
    assert sorted(hosts) == ["credproxy", "jobs"] and all(re.search(r"host\.docker\.internal\W+host-gateway", json.dumps(h)) for h in hosts.values()), f"NET-09: {hosts}"


def test_INST_158_INST_18_no_unit_is_written_for_the_stack_and_a_second_run_changes_nothing(host):
    """INST-158, STK-27, INST-18: install-host.sh writes and enables the Docker broker's two units and no other; without options of install.sh's it starts no container and names `./install.sh`, which brings the stack up, and goes on, exit status 0; run again it writes and calls nothing."""
    host.root()
    done = host.install_host()
    assert done.returncode == 0, done.stdout + done.stderr
    assert {p.name for p in host.units.rglob("*") if p.is_file() or p.is_symlink()} == {"claude-sandbox-broker.service", "claude-sandbox-broker.socket"}, f"INST-158: {sorted(host.units.rglob('*'))}"
    enabled = {word for call in calls(done, "systemctl enable") for word in call.split()[2:] if not word.startswith("-")}
    assert enabled <= {"claude-sandbox-broker.service", "claude-sandbox-broker.socket"}, f"INST-158: {enabled}"
    assert (host.broker / "stack.py").is_file()
    up = [c for c in calls(done, "docker compose") if " up" in c]
    assert not up and "./install.sh" in (done.stdout + done.stderr), f"STK-27: {up}\n{done.stdout[-1500:]}{done.stderr[-1500:]}"
    before = file_hosts(host)
    again = host.install_host()
    assert again.returncode == 0 and changes(again) == [] and file_hosts(host) == before, f"INST-18: {changes(again)}"


def of_a_release(host, version: str) -> Path:
    """This checkout as the folder that the archive of a release unpacks to: with the file `release` (ARCHITECTURE.md, From the registry)."""
    root = drivers_of(host, f"claude-sandbox-{version}")
    (root / "release").write_text(f"{version}\n")
    return root


def drivers_of(host, name: str) -> Path:
    """A copy of this checkout, with its own drivers."""
    root = host.tmp / name
    root.mkdir()
    for file in REPO.iterdir():
        if file.name not in (".git", "lab", "research", "release"):
            (root / file.name).symlink_to(file)
    return root


@pytest.mark.parametrize("version", ["0.1.0", "0.1.7", "2.10.3"])
def test_STK_05_out_of_an_archive_the_file_names_each_image_by_the_versions_minor(host, version):
    """STK-05, STK-02: written from what the archive of X.Y.Z was unpacked to: each of the four images as `ghcr.io/<owner>/<image>:X.Y`, without a digest, to be asked for in the registry each time (`pull_policy: always`)."""
    host.root()
    done = host.install_host(root=of_a_release(host, version))
    assert done.returncode == 0, done.stdout + done.stderr
    its = read(host)["services"]
    minor = version.rpartition(".")[0]
    wrong = {n: (s["image"], s.get("pull_policy")) for n, s in its.items() if not re.fullmatch(rf"ghcr\.io/[a-z0-9-]+/{image_of(n)}:{re.escape(minor)}", s["image"]) or s.get("pull_policy") != "always"}
    assert set(its) == set(EVERY) and not wrong, f"STK-05: {wrong}"


def test_STK_05_STK_39_from_a_clone_the_file_names_the_images_alone_and_no_registry(host):
    """STK-05, STK-39: written from a clone: each image by its bare name, never to be asked for in a registry (`pull_policy: never`)."""
    wrong = {n: (s["image"], s.get("pull_policy")) for n, s in written(host)["services"].items() if s["image"].removesuffix(":latest") != image_of(n) or s.get("pull_policy") != "never"}
    assert not wrong, f"STK-05: {wrong}"


def test_STK_02_a_file_another_user_or_range_gave_is_written_anew(host):
    """STK-02, INST-144: run again with another range, the file has the new one: it is rendered from the template each time, never edited."""
    first = written(host)["networks"]["services"]["ipam"]["config"][0]["subnet"]
    (host.compose / "compose.yml").write_text((host.compose / "compose.yml").read_text() + "# an edit\n")
    second = written(host, "--network-range", "10.77.0.0/16")["networks"]["services"]["ipam"]["config"][0]["subnet"]
    assert first != second and "# an edit" not in (host.compose / "compose.yml").read_text(), f"STK-02: {first}, {second}"


def test_INST_08_INST_11_without_dockers_compose_plugin_install_host_installs_it_or_stops_naming_it(host):
    """INST-08, INST-11: Docker is there and its compose plugin is not: install-host.sh installs it (Docker's package `docker-compose-plugin`); where it is not there after that, it stops, naming it, with exit status 1 and
    nothing but the packages changed."""
    host.root()
    docker = (host.stubs / "docker").read_text().split("\n", 2)
    plugin = host.tmp / "compose-plugin"
    (host.stubs / "docker").write_text("\n".join([docker[0], docker[1], f'[ "$1" != compose ] || [ -e "{plugin}" ] || {{ echo "docker: unknown command: docker compose" >&2; exit 1; }}', docker[2]]))
    before = file_hosts(host)
    failed = host.install_host()
    assert failed.returncode == 1 and "compose" in failed.stderr, f"INST-08: exit status {failed.returncode}\n{failed.stderr}"
    assert [c for c in changes(failed) if not c.startswith("apt-get")] == [] and file_hosts(host) == before, "it changed something"
    host.stub("apt-get", f'case "$*" in *docker-compose-plugin*) touch "{plugin}" ;; esac\n')
    done = host.install_host()
    assert done.returncode == 0 and plugin.exists(), f"INST-11: {done.stdout}{done.stderr}"


# --- STK-14: the check on the template ----------------------------------------------------------------------------------------------------------------------------------

def opened(text: str, service: str, key: str, value: str) -> str:
    """The template with `key: value` given to `service`: in place of the one it has, else beside the others; for a list, one more item."""
    lines = text.splitlines()
    at = next(i for i, ln in enumerate(lines) if re.fullmatch(rf"  {re.escape(service)}:\s*(&\S+)?\s*", ln))
    end = next((i for i in range(at + 1, len(lines)) if lines[i].strip() and not lines[i].startswith("   ") and not lines[i].lstrip().startswith("#")), len(lines))
    mine = next((i for i in range(at + 1, end) if re.match(rf"    {re.escape(key)}:", lines[i])), None)
    if mine is None:
        return "\n".join([*lines[:at + 1], f"    {key}: [{value}]" if key in LISTS else f"    {key}: {value}", *lines[at + 1:]]) + "\n"
    if key not in LISTS:
        return "\n".join([*lines[:mine], f"    {key}: {value}", *lines[mine + 1:]]) + "\n"
    if inline := re.fullmatch(rf"    {re.escape(key)}:\s*\[(.*)\]\s*", lines[mine]):
        return "\n".join([*lines[:mine], f"    {key}: [{inline[1]}, {value}]", *lines[mine + 1:]]) + "\n"
    dash = re.match(r"\s*", lines[mine + 1])[0]
    return "\n".join([*lines[:mine + 1], f"{dash}- {value}", *lines[mine + 1:]]) + "\n"


LISTS = {"cap_add", "devices", "volumes", "ports"}
OPENS = {"network_mode": "host", "pid": "host", "ipc": "host", "privileged": "true", "cap_add": "NET_ADMIN", "devices": '"/dev/kvm:/dev/kvm"', "ports": '"127.0.0.1:19999:19999"',
         "volumes": ['"/var/run/docker.sock:/var/run/docker.sock"', '"/run/claude-sandbox/broker.sock:/run/claude-sandbox/broker.sock"', '"/run/claude-sandbox:/run/claude-sandbox"',
                     '{type: bind, source: "/var/lib/claude-sandbox/@UID@/driver.token", target: /run/driver.token}', '"/etc:/host-etc:ro"']}


@pytest.fixture(scope="module")
def copy(tmp_path_factory):
    return arch.copy_checkout(tmp_path_factory.mktemp("stk14") / "checkout")


def template(copy) -> str:
    assert (copy / TEMPLATE).is_file(), f"STK-02: there is no template {TEMPLATE}"
    return (copy / TEMPLATE).read_text()


def test_STK_14_the_check_passes_on_the_template_as_it_is(copy):
    """STK-14: tests/unit/test_architecture.py passes on the checkout's own template, so what it fails on below is what was opened."""
    template(copy)
    verdict = arch.run_check(copy)
    assert verdict.code == 0, verdict.out[-3000:]


@pytest.mark.parametrize("key, value", [(k, v) for k, vs in OPENS.items() for v in (vs if isinstance(vs, list) else [vs])], ids=lambda v: re.sub(r"\W+", "-", str(v)).strip("-")[:40])
def test_STK_14_a_template_that_opens_a_container_fails_the_check_naming_the_container_and_the_key(copy, key, value):
    """STK-14: the agent service given the host's network, PID or IPC namespace, `privileged`, a capability, a device, Docker's socket, the broker's, a mount or a port beside those listed for it: the check fails, naming the
    container and the key."""
    file, kept = copy / TEMPLATE, template(copy)
    file.write_text(opened(kept, "agent", key, value))
    try:
        verdict = arch.run_check(copy)
    finally:
        file.write_text(kept)
    assert verdict.code != 0, f"STK-14: the check passes though `agent` has {key}: {value}"
    assert [ln for ln in verdict.out.splitlines() if re.search(r"\bagent\b", ln) and re.search(rf"\b{key}\b", ln)], f"STK-14: no line names agent and {key}:\n{verdict.out[-2500:]}"


def test_STK_14_SEC_111_the_sandbox_service_has_the_brokers_directory_and_no_more(copy):
    """STK-14, SEC-111: the sandbox service given Docker's socket, the host's network, /run whole, the broker's socket itself or its directory to write to: the check fails, naming `sandbox` and the key, though that service may have the broker's directory read-only."""
    file, kept = copy / TEMPLATE, template(copy)
    assert re.search(r"^  sandbox:\s*$", kept, re.M), "STK-01: the template has no service `sandbox`"
    wrong = {}
    for key, value in (("volumes", '"/var/run/docker.sock:/var/run/docker.sock"'), ("volumes", '"/run:/run:ro"'), ("volumes", '"/run/claude-sandbox:/run/claude-sandbox"'), ("volumes", '"/run/claude-sandbox/broker.sock:/run/claude-sandbox/broker.sock"'), ("network_mode", "host")):
        file.write_text(opened(kept, "sandbox", key, value))
        try:
            verdict = arch.run_check(copy)
        finally:
            file.write_text(kept)
        if verdict.code == 0 or not [ln for ln in verdict.out.splitlines() if re.search(r"\bsandbox\b", ln) and re.search(rf"\b{key}\b", ln)]:
            wrong[value] = verdict.out[-600:]
    assert not wrong, f"STK-14: the check does not name sandbox and the key: {wrong}"


@pytest.mark.parametrize("name, value", [("agent", "127.0.0.1:17811:17811"), ("credentials", "127.0.0.1:17812:17812"), ("sweep", "127.0.0.1:17817:17817"), ("sandbox", "17810:17810"), ("sandbox", "127.0.0.1:17811:17811")],
                         ids=["a service's own", "another service's own", "one of the sweep's", "the sandbox service's on every address", "a second one of the sandbox service's"])
def test_STK_14_STK_10_a_published_port_beside_the_sandbox_services_fails_the_check(copy, name, value):
    """STK-14, STK-10, SEC-96: the template publishes the port of another service, at 127.0.0.1 and as its manifest declares it, as it did until step 5.12, or one of the sweep's, or the sandbox service's on every address or beside it another: the check fails, naming the container and `ports`."""
    file, kept = copy / TEMPLATE, template(copy)
    assert re.search(rf"^  {name}:\s*$", kept, re.M), f"STK-30: the template has no container `{name}`"
    file.write_text(opened(kept.replace(f'    ports: ["{value}"]\n', ""), name, "ports", f'"{value}"'))  # once, also where the template has it
    try:
        verdict = arch.run_check(copy)
    finally:
        file.write_text(kept)
    assert verdict.code != 0 and [ln for ln in verdict.out.splitlines() if re.search(rf"\b{name}\b", ln) and re.search(r"\bports\b", ln)], f"STK-14: {name} with {value}: {verdict.out[-1500:]}"


OPENS_THE_HOME = ['{type: bind, source: "/var/lib/claude-sandbox/@UID@/claude", target: "@HOME@/.claude", bind: {create_host_path: false}}', '"@HOME@/.claude:@HOME@/.claude:ro"']


@pytest.mark.parametrize("name", ["agent", "sweep", "jobs"])
@pytest.mark.parametrize("value", OPENS_THE_HOME, ids=["from root's place", "by its path"])
def test_STK_14_SEC_129_USR_01_a_directory_of_the_home_in_any_container_fails_the_check(copy, name, value):
    """STK-14, SEC-129, USR-01: a service, the sweep, or the stack's executor given a directory of the user's home that is none of its own: the check fails, naming the container and `volumes`."""
    file, kept = copy / TEMPLATE, template(copy)
    assert re.search(rf"^  {name}:\s*$", kept, re.M), f"STK-30: the template has no container `{name}`"
    file.write_text(opened(kept, name, "volumes", value))
    try:
        verdict = arch.run_check(copy)
    finally:
        file.write_text(kept)
    assert verdict.code != 0 and [ln for ln in verdict.out.splitlines() if re.search(rf"\b{name}\b", ln) and "volumes" in ln], f"STK-14: {verdict.out[-1500:]}"


@pytest.mark.parametrize("key, value", [("ports", '"127.0.0.1:19999:19999"'), ("volumes", '"/run/claude-sandbox:/run/claude-sandbox:ro"'), ("volumes", '"/run/claude-sandbox-host:/run/claude-sandbox-host:ro"'),
                                        ("volumes", '{type: bind, source: "/var/lib/claude-sandbox/@UID@/service.key", target: /run/service.key, read_only: true}'), ("network_mode", "host")], ids=["a port", "the broker's directory", "the stack's socket", "the service key", "the host's network"])
def test_STK_14_SEC_123_the_stacks_executor_opened_fails_the_check(copy, key, value):
    """STK-14, SEC-123, SVC-33, SEC-129: the stack's executor given a published port, the broker's directory, the directory of the stack's socket, the service key or the host's network: the check fails, naming `jobs` and the key."""
    file, kept = copy / TEMPLATE, template(copy)
    assert re.search(r"^  jobs:\s*$", kept, re.M), "STK-30: the template has no container `jobs`"
    file.write_text(opened(kept, "jobs", key, value))
    try:
        verdict = arch.run_check(copy)
    finally:
        file.write_text(kept)
    assert verdict.code != 0 and [ln for ln in verdict.out.splitlines() if "jobs" in ln and re.search(rf"\b{key}\b", ln)], f"STK-14: {verdict.out[-1500:]}"


# --- STK-48: no mount inside what a container can write to ----------------------------------------------------------------------------------------------------------------------

NESTED = {"of the same container": ("agent", "agent", "state/agent/homes", "state/agent"), "of another": ("poll", "credentials", "state/credentials/runs", "state/credentials"), "that has the other whole": ("poll", "sandbox", "data/data", "data")}


@pytest.mark.parametrize("which", NESTED)
def test_STK_48_a_directory_inside_another_that_a_container_can_write_to_fails_the_check_naming_both(copy, which):
    """STK-48 (PoC: lab/041): the template gives a container, to read alone, a directory of the stack's volume that lies in one that the same or another has to write to: the check fails, naming both containers and both directories."""
    one, other, at, of_ = NESTED[which]
    file, kept = copy / TEMPLATE, template(copy)
    file.write_text(opened(kept, one, "volumes", f'{{type: volume, source: stack, target: "/home/sandbox/of-the-test", read_only: true, volume: {{subpath: {at}, nocopy: true}}}}'))
    try:
        verdict = arch.run_check(copy)
    finally:
        file.write_text(kept)
    lines = [ln for ln in verdict.out.splitlines() if at in ln and re.search(rf"{re.escape(of_)}(?!/?[\w-])", ln.replace(at, "")) and re.search(rf"\b{one}\b", ln) and re.search(rf"\b{other}\b", ln)]
    assert verdict.code != 0 and lines, f"STK-48: no line names {one}, {other}, {at} and {of_}:\n{verdict.out[-2500:]}"


def test_STK_09_the_templates_version_is_past_that_of_the_version_before():
    """STK-09, MIG-21: the template of the version before is at 11; this one's containers mount from disk and none has a unit of systemd's: a clone's ./install.sh asks for install-host.sh by the template's version, which is past that."""
    assert template_version() > 11, f"STK-09: the template's version is {template_version()} still: a clone's ./install.sh would go on with the compose file and root's programs of before"
