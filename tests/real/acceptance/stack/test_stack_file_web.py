"""The orchestrator driver, the web UI and its sign-in in the compose file that install-host.sh writes, for steps 5.8 to 5.10 of stage 5 (REQUIREMENTS.md › Services › The services' containers: STK-02, STK-09, STK-10, STK-11, STK-14, STK-30, STK-35; › The runs' networks: NET-09 to NET-11; › Installation and
running: INST-144; SECURITY.md: SEC-107, SEC-110, SEC-122, SEC-124, SEC-129), over a host of stand-ins (installers.py): the file as it is written, less what the stack's options say (STK-28), which root's program adds: where the web UI is published, whether the web server is on `front` or on `signed` and whether there is a sign-in at all. So nothing here asks for those.
And what `tests/unit/test_architecture.py` says of a driver's manifest, or the template, that opens one of the new containers (STK-14, CMP-14). The services', the stack's executor and the sweep: test_stack_file.py. What the running containers are: test_stack_web*.py."""
import contextlib
import ipaddress
import json
import os
import re

import pytest
import yaml

from acceptance import architecture as arch
from acceptance.stack_stub import TEMPLATE, template_version

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the stand-ins make a user that is not root look like root")
KEPT, STATE = "/var/lib/claude-sandbox/1001/", ".local/state/claude-sandbox"  # what root's program keeps of the stack, where it lies (STK-29); the state, in the home
DRIVERS, WEBS = ("web", "orchestrator"), ("web", "web-server", "sign-in")
NEW = ("orchestrator", *WEBS)
SIGN_IN_IMAGE = r"(?:[\w.-]+/)?oauth2-proxy/oauth2-proxy(?::[\w.-]+)?@sha256:[0-9a-f]{64}"  # oauth2-proxy's own official one, by its digest (STK-35)


@pytest.fixture
def file(host) -> dict:
    """The template as install-host.sh rendered it for `svc`, uid and gid 1001, which stays beside root's stack.py (ARCHITECTURE.md, The stack), its anchors resolved: the sign-in is in it, which root's program has in the compose file with its option alone. That one `docker compose` itself reads, in test_stack_file.py."""
    host.root()
    done = host.install_host("--network-range", "10.77.0.0/16")
    assert done.returncode == 0, done.stdout + done.stderr
    [rendered] = [p for p in host.broker.glob("*.yml") if "\nservices:\n" in p.read_text()] or [None]
    assert rendered, f"STK-02: beside stack.py there is no template as install-host.sh rendered it: {sorted(p.name for p in host.broker.iterdir())}"
    return yaml.safe_load(rendered.read_text())


def of(file: dict, name: str) -> dict:
    assert name in file["services"], f"STK-30: the compose file has no container {name}: {sorted(file['services'])}"
    return file["services"][name]


def networks(its: dict) -> set[str]:
    return set(its.get("networks") or ())


def binds(its: dict) -> list[dict]:
    """What it has mounted but a tmpfs, each in the long form."""
    found = its.get("volumes") or []
    assert all(isinstance(v, dict) for v in found), f"SEC-109: a mount in the short form, by which Docker makes a missing source: {found}"
    return [v for v in found if v["type"] != "tmpfs" and v["target"] not in ("/etc/passwd", "/etc/group") and not v["target"].startswith(("/etc/ssl/", "/usr/local/share/ca-certificates"))]  # nor what each container is handed of itself (STK-40, STK-16)


# --- STK-30, STK-35: which, and from which image ---------------------------------------------------------------------------------------------------------------------------

def test_STK_30_STK_34_STK_35_each_runs_the_image_that_is_its_own(file):
    """STK-42, STK-30, STK-02, STK-34, STK-35: the web driver and the orchestrator driver run the drivers' image, by a program of their own under /opt/claude-sandbox; the web server `claude-sandbox-web-server`; the sign-in oauth2-proxy's official image, named by its digest. Compose builds none; from a clone it asks no registry for the first three, and for the sign-in's only where the machine does not have it (STK-05)."""
    for name in DRIVERS:
        its = of(file, name)
        words = [*(its.get("entrypoint") or []), *(its.get("command") or [])]
        assert re.search(r"(^|/)claude-sandbox-drivers(?=$|[:@])", its["image"]) and [w for w in words if w.startswith(f"/opt/claude-sandbox/drivers/{name}/")], f"STK-30: {name}: {its['image']} {words}"
    assert re.search(r"(^|/)claude-sandbox-web-server(?=$|[:@])", of(file, "web-server")["image"]), f"STK-34: {file['services']['web-server']['image']}"
    assert re.fullmatch(SIGN_IN_IMAGE, of(file, "sign-in")["image"]), f"STK-35: {file['services']['sign-in']['image']}"
    for name in NEW:
        assert "build" not in file["services"][name] and file["services"][name].get("pull_policy") == ("missing" if name == "sign-in" else "never"), f"STK-05, STK-35: {name}: {file['services'][name].get('pull_policy')}"


@pytest.mark.parametrize("name", NEW)
def test_SEC_110_SEC_107_STK_11_it_is_NAMEs_with_nothing_to_gain(file, name):
    """STK-02, SEC-110, SEC-107, STK-04, STK-11: NAME's uid and gid; no capability, none to be had, a read-only root with a /tmp, an init process, no forwarding; started again after a crash; its lines in the host's journal as claude-sandbox-<name>; none of the keys that open a container."""
    s = of(file, name)
    assert str(s["user"]) == "1001:1001" and s["cap_drop"] == ["ALL"] and s["read_only"] is True and s["init"] is True and any(o.startswith("no-new-privileges") and not o.endswith("false") for o in s["security_opt"]), f"SEC-110: {s}"
    tmpfs = [s["tmpfs"]] if isinstance(s.get("tmpfs"), str) else s.get("tmpfs") or []
    assert [t for t in tmpfs if t.split(":")[0] == "/tmp"] or [v for v in s.get("volumes") or [] if v["type"] == "tmpfs" and v["target"] == "/tmp"], "SEC-110: no /tmp"
    assert str(s["sysctls"]["net.ipv4.ip_forward"]) == "0" and {str(v) for k, v in s["sysctls"].items() if k.endswith("rp_filter")} == {"1"}, f"SEC-107: {s['sysctls']}"
    assert s["restart"] == "unless-stopped" and s["logging"]["driver"] == "journald" and s["logging"]["options"]["tag"] == f"claude-sandbox-{name}", f"STK-04, STK-11: {s['restart']} {s['logging']}"
    opened = [k for k in ("privileged", "cap_add", "devices", "network_mode", "pid", "ipc", "uts", "userns_mode", "cgroup", "env_file", "device_cgroup_rules", "group_add", "volumes_from", "secrets", "configs") if s.get(k)]
    assert not opened, f"STK-14: {name} has {opened}"


# --- SEC-124, SEC-129: what each has mounted ---------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", DRIVERS)
def test_SEC_124_a_driver_has_the_drivers_token_and_the_environment_file_and_no_more(file, host, name):
    """SEC-124, SEC-129, STK-14 (ARCHITECTURE.md, The stack): read-only, from root's places: the driver's token and the environment file, each at its place in the home, and nothing else: no key, no directory of the home, no socket."""
    found = binds(of(file, name))
    assert {v["target"] for v in found} == {f"/home/sandbox/{STATE}/driver.token", "/home/sandbox/.config/claude-sandbox/environment"}, f"SEC-124: {name} mounts {[v['target'] for v in found]}"
    assert all(v["type"] == "bind" and v.get("read_only") is True and v["source"].startswith(KEPT) and v["bind"]["create_host_path"] is False for v in found), f"SEC-109: {found}"
    assert not (named := [v["source"] for v in found if re.search("key|executor", v["source"])]), f"SEC-124: {named}"


def test_SEC_124_the_web_server_has_nothing_mounted_and_nothing_of_a_secret_in_its_environment(file):
    """SEC-124 (ARCHITECTURE.md, The stack: "nothing"): the web server mounts nothing of the host's, and its environment names neither a service's address nor a file of the sandbox's."""
    its = of(file, "web-server")
    assert not binds(its), f"SEC-124: {binds(its)}"
    named = json.dumps(its.get("environment") or {})
    assert "CLAUDE_SANDBOX_SERVICES" not in named and not re.search("token|key|secret|OAUTH2", named, re.I), f"SEC-124: {named}"


def test_SEC_124_the_sign_in_has_its_own_files_alone_and_no_value_in_the_file(file, host):
    """SEC-124, STK-36: what the sign-in has mounted is from root's places, read-only, and neither a token, the service key, the environment file nor anything at a place in the home; none of its settings that hold a secret is in the file, the client's, the cookie's or a TLS key's."""
    its = of(file, "sign-in")
    found = binds(its)
    assert found and all(v["type"] == "bind" and v.get("read_only") is True and v["source"].startswith(KEPT) and v["bind"]["create_host_path"] is False for v in found), f"SEC-109: {found}"
    wrong = [v for v in found if re.search(r"/(service\.key|\w+\.token|environment)$", v["source"]) or v["target"].startswith(str(host.svc_home))]
    assert not wrong, f"SEC-124: {wrong}"
    said = json.dumps([its.get("environment"), its.get("command"), its.get("entrypoint"), its.get("labels")])
    assert not re.search(r"client[-_]?secret=|cookie[-_]?secret=|CLIENT_SECRET|COOKIE_SECRET|CLAUDE_SANDBOX_SERVICES", said), f"SEC-124: {said}"


# --- NET-10, NET-11, NET-09: the networks -----------------------------------------------------------------------------------------------------------------------------------------------------

def test_NET_10_NET_11_the_containers_are_on_the_networks_that_are_theirs(file):
    """NET-10, NET-11, STK-30 (ARCHITECTURE.md, The web UI's containers): the orchestrator driver on `services` alone; the web driver on `services` and on `web`; the web server on `web`, and of the others at most on `front` or `signed`, which the options say; the sign-in on neither `services` nor `web`; and no service, nor the sweep or the stack's executor, on one of these."""
    on = {name: networks(its) for name, its in file["services"].items()}
    assert on.get("orchestrator") == {"services"} and on.get("web") == {"services", "web"}, f"NET-10: {on.get('orchestrator')} {on.get('web')}"
    assert "web" in on["web-server"] and on["web-server"] <= {"web", "front", "signed"}, f"NET-11: {on['web-server']}"
    assert on.get("sign-in", set()) <= {"front", "signed"}, f"NET-11: {on['sign-in']}"
    others = {name: its for name, its in on.items() if name not in NEW and its != {"services"}}
    assert not others, f"NET-11: {others}"


def test_NET_11_RTM_08_the_networks_the_web_uis_containers_share_are_isolated_and_all_have_blocks_of_their_own(file):
    """NET-11, SEC-127, SEC-133, INST-144 (ARCHITECTURE.md, The web UI's containers): `web` and `signed` lead nowhere outside and the host has no address on them, over IPv4 and IPv6; `front`, at which a port is published, does; there is no network besides; each has a block of the sandbox's range, and no two overlap."""
    nets = file["networks"]
    assert {"services", "web"} <= set(nets) <= {"services", "web", "signed", "front"}, f"NET-11: {sorted(nets)}"
    for name in {"web", "signed"} & set(nets):
        options = nets[name].get("driver_opts") or {}
        modes = {v: options.get(f"com.docker.network.bridge.gateway_mode_{v}") for v in ("ipv4", "ipv6")}
        assert nets[name].get("internal") is True and modes["ipv4"] == "isolated" and (modes["ipv6"] == "isolated" or not nets[name].get("enable_ipv6")) and not nets[name].get("external"), f"RTM-08: {name}: {nets[name]}"
    assert not nets.get("front", {}).get("internal"), "NET-11: nothing can be published at a network that leads nowhere"
    blocks = {name: ipaddress.ip_network(c["subnet"]) for name, n in nets.items() for c in (n.get("ipam") or {}).get("config") or ()}
    assert set(blocks) == set(nets) and all(b.subnet_of(ipaddress.ip_network("10.77.0.0/16")) for b in blocks.values()), f"INST-144: {blocks}"
    assert not [(a, b) for a in blocks for b in blocks if a < b and blocks[a].overlaps(blocks[b])], f"INST-144: they overlap: {blocks}"


def test_STK_10_SEC_127_no_port_of_a_drivers_is_published(file):
    """STK-10, NET-10: the web driver and the orchestrator driver publish nothing."""
    published = {name: of(file, name).get("ports") for name in DRIVERS if of(file, name).get("ports")}
    assert not published, f"NET-10: {published}"


def test_NET_09_of_the_new_containers_the_sign_in_alone_has_the_name_of_the_host(file):
    """NET-09, STK-36: `host.docker.internal` leads to the host in the sign-in's container, where a proxy may listen, and in neither the web driver's, the web server's nor the orchestrator driver's."""
    hosts = {name: json.dumps(of(file, name).get("extra_hosts") or []) for name in NEW}
    assert re.search(r"host\.docker\.internal\W+host-gateway", hosts["sign-in"]), f"NET-09: {hosts['sign-in']}"
    assert not (more := [n for n in NEW if n != "sign-in" and "host.docker.internal" in hosts[n]]), f"NET-09: {more}"


def test_NET_06_SEC_119_each_is_the_users_and_none_but_the_web_driver_is_put_on_a_runs_networks(file):
    """SEC-106, NET-03, NET-11: each container has the owner's label; none has the label by which a container counts as a service (`claude-sandbox.kind: service`), and neither the web server, the sign-in nor the orchestrator driver the one by which the sandbox service would connect it to a run's network."""
    labels = {name: of(file, name).get("labels") or {} for name in NEW}
    assert {n: str(its.get("claude-sandbox.owner")) for n, its in labels.items()} == dict.fromkeys(NEW, "1001"), f"SEC-106: {labels}"
    assert not [n for n, its in labels.items() if its.get("claude-sandbox.kind") == "service"], f"NET-06: {labels}"
    assert not [n for n in NEW if n != "web" and "claude-sandbox.service" in labels[n]], f"NET-11: {labels}"


def test_STK_09_the_templates_version_is_past_that_of_the_steps_before():
    """STK-09: the containers, networks and options more come with install-host.sh alone, and what has ./install.sh ask for it is the version of the file's template: past 6, that of steps 5.3, 5.6 and 5.7."""
    assert template_version() > 6, f"STK-09: the template's version is {template_version()} still: ./install.sh would go on with the compose file and root's programs of before"


# --- STK-14: the check on the template --------------------------------------------------------------------------------------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def copy(tmp_path_factory):
    return arch.copy_checkout(tmp_path_factory.mktemp("stk14web") / "checkout")


def changed(text: str, name: str, key: str, change) -> str:
    """The template with `key` of the container `name` as `change` makes it of what it is now (its anchors resolved): one line of it, everything else as it was."""
    its = yaml.safe_load(text)["services"].get(name)
    assert its is not None, f"STK-30: the template has no container `{name}`"
    lines = text.splitlines()
    at = next(i for i, ln in enumerate(lines) if re.fullmatch(rf"  {re.escape(name)}:\s*(&\S+)?\s*(#.*)?", ln))
    end = next((i for i in range(at + 1, len(lines)) if lines[i].strip() and not re.match(r"   |\s*#", lines[i])), len(lines))
    kept, inside = [], False
    for ln in lines[at + 1:end]:
        if re.match(r"    \S", ln):
            inside = bool(re.match(rf"    {re.escape(key)}:", ln))
        if not inside:
            kept.append(ln)
    made = "\n".join([*lines[:at + 1], f"    {key}: {json.dumps(change(its.get(key)))}", *kept, *lines[end:]]) + "\n"
    assert yaml.safe_load(made)["services"][name][key] != its.get(key), "the check itself: nothing changed"
    return made


def also(value):
    return lambda its: [*(its or []), value]


def staged(name: str, target: str) -> dict:
    return {"type": "bind", "source": f"/var/lib/claude-sandbox/@UID@/{name}", "target": target, "read_only": True, "bind": {"create_host_path": False}}


BROKER = {"type": "bind", "source": "/run/claude-sandbox", "target": "/run/claude-sandbox", "read_only": True, "bind": {"create_host_path": False}}
HOME = staged("claude", "@HOME@/.claude")
OPENS = {
    "the web server on the services' network": ("web-server", "networks", also("services")), "the sign-in on the services' network": ("sign-in", "networks", also("services")),
    "the sign-in on the network of the web driver": ("sign-in", "networks", also("web")), "the web driver on the network at which ports are published": ("web", "networks", also("front")), "the web driver on the sign-in's": ("web", "networks", also("signed")),
    "the orchestrator driver on the web driver's": ("orchestrator", "networks", also("web")), "a service on the web driver's": ("agent", "networks", also("web")),
    "the web driver with a port": ("web", "ports", also("127.0.0.1:8787:8787")), "the orchestrator driver with a port": ("orchestrator", "ports", also("127.0.0.1:19999:19999")),
    "the web server with a port of another's": ("web-server", "ports", also("0.0.0.0:22:22")), "the sign-in with a port of another's": ("sign-in", "ports", also("0.0.0.0:22:22")),
    "the web server on the host's network": ("web-server", "network_mode", lambda its: "host"), "the sign-in with a capability": ("sign-in", "cap_add", also("NET_ADMIN")), "the web server privileged": ("web-server", "privileged", lambda its: True),
    "the sign-in in the host's PID namespace": ("sign-in", "pid", lambda its: "host"), "the web driver with a device": ("web", "devices", also("/dev/kvm:/dev/kvm")),
    "the web server with the driver's token": ("web-server", "volumes", also(staged("driver.token", "/run/driver.token"))), "the sign-in with the driver's token": ("sign-in", "volumes", also(staged("driver.token", "/run/driver.token"))),
    "the sign-in with the environment file": ("sign-in", "volumes", also(staged("environment", "/run/environment"))), "the web driver with the service key": ("web", "volumes", also(staged("service.key", "/run/service.key"))),
    "the web driver with the sign-in's secrets": ("web", "volumes", also(staged("sign-in", "/run/sign-in"))), "the web server with the sign-in's secrets": ("web-server", "volumes", also(staged("sign-in", "/run/sign-in"))),
    "the web driver with the broker's directory": ("web", "volumes", also(BROKER)), "the sign-in with Docker's socket": ("sign-in", "volumes", also("/var/run/docker.sock:/var/run/docker.sock")),
    "the web driver with a directory of the home": ("web", "volumes", also(HOME)), "the orchestrator driver with a directory of the home": ("orchestrator", "volumes", also(HOME)), "the web server with a directory of the home": ("web-server", "volumes", also(HOME)),
}


def manifest_of(root, name: str):
    """The manifest of the driver that has the container `name` (CMP-14); None: it is a service's, in the template."""
    return next((f for f in sorted((root / "drivers").glob("*/driver.json")) if name in json.loads(f.read_text()).get("containers", {})), None)


@contextlib.contextmanager
def with_text(file, text: str):
    kept = file.read_text()
    file.write_text(text)
    try:
        yield
    finally:
        file.write_text(kept)


def test_STK_14_the_check_passes_on_the_template_and_the_drivers_manifests_as_they_are(copy):
    lacking = [name for name in NEW if manifest_of(copy, name) is None]
    assert not lacking, f"STK-30, CMP-14: no driver's manifest has the containers {lacking}"
    verdict = arch.run_check(copy)
    assert verdict.code == 0, f"STK-14:\n{verdict.out[-2500:]}"


@pytest.mark.parametrize("what", OPENS)
def test_STK_14_what_opens_a_container_fails_the_check_naming_the_container_and_the_key(copy, what):
    """STK-14, CMP-14, NET-11, SEC-124, SEC-129: with a key of one of these containers opened (a network, a port, a mount, a namespace, a capability, a device that is not
    its), in the driver's manifest that has it or, a service's, in the template, tests/unit/test_architecture.py fails, with a line that names the container and the key."""
    name, key, change = OPENS[what]
    if (file := manifest_of(copy, name)) is None:
        file = copy / TEMPLATE
        text = changed(file.read_text(), name, key, change)
    else:
        manifest = json.loads(file.read_text())
        its = manifest["containers"][name]
        its[key] = change(its.get(key, ["services"] if key == "networks" else None))
        text = json.dumps(manifest)
    with with_text(file, text):
        verdict = arch.run_check(copy)
    assert verdict.code != 0, "STK-14: the check passes"
    assert [ln for ln in verdict.out.splitlines() if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-]).*\b{key}\b", ln)], f"STK-14: no line names the container {name} and {key}:\n{verdict.out[-2500:]}"


@pytest.mark.parametrize("now", [{}, {"isolated": False}], ids=["nothing said of it", "said not to be"])
def test_STK_14_NET_11_a_shared_network_that_is_not_isolated_fails_the_check(copy, now):
    """STK-14, NET-11: the network that the web driver and the web server share with a way out, and with the host on it: the check fails, naming it."""
    file = manifest_of(copy, "web")
    assert file, "CMP-14: no driver's manifest has the container `web`"
    manifest = json.loads(file.read_text())
    assert manifest["networks"].get("web"), "NET-11: the manifest has no network `web`"
    manifest["networks"]["web"] = now
    with with_text(file, json.dumps(manifest)):
        verdict = arch.run_check(copy)
    assert verdict.code != 0 and [ln for ln in verdict.out.splitlines() if re.search(r"\bnetworks\b", ln) and re.search(r"\bweb\b", ln)], verdict.out[-1500:]
