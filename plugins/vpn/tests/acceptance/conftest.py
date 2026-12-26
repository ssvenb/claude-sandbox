"""Fixtures of the vpn plugin's acceptance tests (REQUIREMENTS.md's Plugins › vpn, › NetBird, › AnyConnect;
SECURITY.md's Plugins › vpn).

Stand-ins: a NetBird management server (fake_netbird.py: its REST API under /api, every request kept),
an AnyConnect server (fake_anyconnect.py: TLS on localhost, its certificates signed by a CA of the tests'
own) and `openconnect` (fake_openconnect.py, on PATH: on the host it logs in, in the container it
connects on the cookie and runs its script). The settings directory is the test's own (settings_of()): its
auth.json holds the authentications the fixtures add.

    api        the NetBird server: .url, .requests, .calls(), .groups, .peers, .keys, .fail
    nb_pat     nb_pat(api, **entry): the authentication "nb", a netbird-pat of the server's PAT at it
    ac         the AnyConnect server, trusted by the host (SSL_CERT_FILE: its CA), `openconnect` on the
               host's PATH; .calls() what the host's openconnect was asked (argv), .stdin() what it read
    ac_pass    ac_pass(**entry): the authentication "thm", an anyconnect-password the server takes
    services   services(*entries): the project's .plugins["vpn"].services
    netbird / anyconnect   a service entry of that type, at the stand-ins, with the settings given
    booted     booted(stage, nb_up_fails=False, **env): the container's stages after the host stage
               `stage` (support.plugins' `hosted`, its exit hooks not run yet): plugins/vpn/root-init.sh
               then agent-init.sh as the boot sources them, handed what the host stage handed the
               sandbox (its env: entries, its /run/credentials), the container's paths (/run, /var,
               /etc, /usr/share/vpnc-scripts, /opt/plugins) moved under a root of the test's own in
               the plugin's files (a copy of plugins/vpn, at <root>/opt/plugins/vpn, PLUGIN_DIR), and `netbird`,
               `openconnect`, `ip` and `dnsmasq` stand-ins on PATH. Its Booted: .run (the Run: code,
               out, err, prompt), .up (netbird up's argv, or None), .routes() (the networks routed
               through the AnyConnect tunnel, as the stand-in `ip` was asked), .ip (every `ip` call),
               .events (fake openconnect's), .dns() (resolv.conf's nameservers, the per-domain servers
               and the plain servers of the dnsmasq-style lines under the root), .root
    driven     driven(config, **env): a run end to end, as a session starts it (the driver interface's
               run, against the stand-in docker): .returncode, .said, .plugins (ENABLED_PLUGINS)
"""
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import types
from pathlib import Path

import pytest
from support.harness import REPO, FakeDocker, load

from acceptance.broker_stub import broker  # noqa: F401
from acceptance.services import agents_creates, run_credentials, settings_of

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fake_anyconnect  # noqa: E402  the tests' own stand-in, beside this file

fake_nb = load("plugins/vpn/tests/acceptance/fake_netbird.py")
PAT = fake_nb.PAT
FAKE_OPENCONNECT = HERE / "fake_openconnect.py"
BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
TOK = {"tok": {"type": "claude-token", "token": "t"}}


@pytest.fixture(autouse=True)
def settings_dir(sb):
    """The settings directory is the test's own: auth.json and the files sb.config writes."""
    settings_of(sb)


@pytest.fixture(autouse=True)
def runtime(sb, credentials_service):  # noqa: F811  the services' fixture first, which has their Docker follow sb.docker()
    """The Docker of the services' own environment, which the runtime port asks whether there is a /dev/net/tun (VPN-06, RTM-02): the
    stand-in. A test that says itself what the host has uses `broker`, which goes first."""
    sb.docker()


def add_auth(sb, entries: dict) -> None:
    path = settings_of(sb) / "auth.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    path.write_text(json.dumps({**have, **entries}))
    path.chmod(0o600)


@pytest.fixture
def api():
    server = fake_nb.NetBird()
    yield server
    server.shutdown()


@pytest.fixture
def nb_pat(sb):
    def make(server, **entry):
        add_auth(sb, {"nb": {"type": "netbird-pat", "key": PAT, "managementUrl": server.url, **entry}})
    return make


def openconnect_stub(sb, log: Path, default_script: Path = None) -> None:
    log.mkdir(parents=True, exist_ok=True)
    extra = f'FAKE_VPNC_DEFAULT="{default_script}" ' if default_script else ""
    sb.stub("openconnect", f'FAKE_OPENCONNECT_DIR="{log}" {extra}exec "{sys.executable}" "{FAKE_OPENCONNECT}" "$@"\n')


def jsonl(path: Path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def kill_fakes(log: Path) -> None:
    for line in (log / "pids").read_text().split() if (log / "pids").exists() else []:
        try:
            os.kill(int(line), signal.SIGKILL)
        except (OSError, ValueError):
            pass


@pytest.fixture
def ac(sb, monkeypatch):
    """The AnyConnect server; the host trusts its CA (SSL_CERT_FILE, in the run's environment and this
    process's) and has the stand-in openconnect on PATH (the run's and this process's)."""
    server = fake_anyconnect.AnyConnect()
    log = sb.tmp / "openconnect-host"
    openconnect_stub(sb, log)
    sb.env["SSL_CERT_FILE"] = fake_anyconnect.CA
    monkeypatch.setenv("SSL_CERT_FILE", fake_anyconnect.CA)
    monkeypatch.setenv("PATH", f"{sb.bin}:{os.environ['PATH']}")
    server.fake = fake_anyconnect
    server.log = log
    server.calls = lambda: [c["argv"] for c in jsonl(log / "calls.jsonl")]  # noqa: E731
    server.stdin = lambda: [c["line"] for c in jsonl(log / "stdin.jsonl")]  # noqa: E731
    yield server
    kill_fakes(log)
    kill_fakes(sb.tmp / "root-oc")
    server.shutdown()
    server.server_close()


@pytest.fixture
def ac_pass(sb):
    def make(**entry):
        add_auth(sb, {"thm": {"type": "anyconnect-password", "username": fake_anyconnect.USER,
                              "password": fake_anyconnect.PASSWORD, **entry}})
    return make


@pytest.fixture
def services(sb):
    def write(*entries, **more):
        sb.config({"plugins": {"vpn": {"services": list(entries), **more}}})
    return write


def netbird(**settings) -> dict:
    return {"type": "netbird", "auth": "nb", "groups": ["sandboxes"], **settings}


def anyconnect(ac, **settings) -> dict:
    return {"type": "anyconnect", "auth": "thm", "server": ac.host, **settings}


@pytest.fixture
def make_netbird():
    return netbird


@pytest.fixture
def make_anyconnect():
    return anyconnect


# --- the container's stages --------------------------------------------------------------------------

CONTAINER_PATHS = re.compile(r"(?<![\w.$}/-])/(run|var|etc|usr/share/vpnc-scripts|opt/plugins)(?=/|\b)")

STOCK_VPNC_SCRIPT = r"""#!/bin/sh
# Stands in for the stock vpnc-script: the server's split-include networks through the tunnel, or,
# with none, everything (a default route); the server's DNS servers first in resolv.conf.
case "$reason" in
  connect)
    if [ "${CISCO_SPLIT_INC:-0}" -gt 0 ]; then
      i=0
      while [ "$i" -lt "$CISCO_SPLIT_INC" ]; do
        eval "a=\$CISCO_SPLIT_INC_${i}_ADDR l=\$CISCO_SPLIT_INC_${i}_MASKLEN"
        ip route replace "$a/$l" dev "$TUNDEV"
        i=$((i + 1))
      done
    else
      ip route replace default dev "$TUNDEV"
    fi
    i=0
    while [ "$i" -lt "${CISCO_IPV6_SPLIT_INC:-0}" ]; do
      eval "a=\$CISCO_IPV6_SPLIT_INC_${i}_ADDR l=\$CISCO_IPV6_SPLIT_INC_${i}_MASKLEN"
      ip -6 route replace "$a/$l" dev "$TUNDEV"
      i=$((i + 1))
    done
    { for d in $INTERNAL_IP4_DNS; do echo "nameserver $d"; done; cat "@ROOT@/etc/resolv.conf"; } >"@ROOT@/etc/resolv.conf.new"
    mv "@ROOT@/etc/resolv.conf.new" "@ROOT@/etc/resolv.conf"
    ;;
  disconnect)
    ip link del "$TUNDEV" 2>/dev/null || true
    ;;
esac
exit 0
"""

# The container's own networks, as NET-02 and NET-04 have it on two: {network: its device}. The stand-in `ip` shows them and the default route as the real one does: asked for the
# routes the kernel made (`proto kernel scope link`), the networks alone, without the words it was asked by.
OWN_NETWORKS = {"172.17.0.0/16": "eth0", "10.213.0.0/28": "eth1"}
IP_STUB = r"""#!/bin/sh
printf '%s\n' "$(python3 -c 'import json, sys; print(json.dumps(sys.argv[1:]))' "$@")" >>"@LOG@"
case "$*" in
  *"route get"*) echo "$4 via 172.17.0.1 dev eth0 src 172.17.0.2 uid 0" ;;
  "-6 route"*) ;;
  *"route show proto kernel scope link"|*"route list proto kernel scope link") echo "10.213.0.0/28 dev eth1 src 10.213.0.2 "; echo "172.17.0.0/16 dev eth0 src 172.17.0.2 " ;;
  *"route show"|*"route list"|"route"|"-4 route") echo "default via 172.17.0.1 dev eth0 "; echo "10.213.0.0/28 dev eth1 proto kernel scope link src 10.213.0.2 "; echo "172.17.0.0/16 dev eth0 proto kernel scope link src 172.17.0.2 " ;;
  *"route show"*|*"route list"*) echo "the stand-in ip does not know: $*" >&2; exit 2 ;;
esac
exit 0
"""

ORIGINAL_NAMESERVER = "127.0.0.11"  # Docker's embedded DNS, what a container resolves with


def relocate(text: str, root: Path) -> str:
    return CONTAINER_PATHS.sub(lambda m: f"{root}/{m.group(1)}", text)


def routes_of(calls: list, tundev: str) -> set:
    """The networks routed through `tundev` by the `ip route` calls, in order (a del undoes an add)."""
    routed = set()
    for argv in calls:
        args = list(argv)
        family = "4"
        while args and args[0].startswith("-"):
            flag = args.pop(0)
            if flag in ("-6", "-4"):
                family = flag[1]
            elif flag in ("-f", "-family") and args:
                family = "6" if args.pop(0) in ("inet6", "6") else "4"
        if len(args) < 3 or not "route".startswith(args[0]) or args[0] == "":
            continue
        verb, rest = args[1], args[2:]
        while rest and rest[0] in ("to", "unicast"):
            rest.pop(0)
        if not rest:
            continue
        dest = rest[0]
        if "dev" in rest and rest.index("dev") + 1 < len(rest):
            dev = rest[rest.index("dev") + 1]
        else:
            dev = None
        if dest == "default":
            dest = "::/0" if family == "6" else "0.0.0.0/0"
        try:
            net = str(ipaddress.ip_network(dest, strict=False))
        except ValueError:
            continue
        if verb in ("add", "replace", "append", "change", "prepend", "a", "rep") and dev == tundev:
            routed.add(net)
        elif verb in ("del", "delete", "d") and (dev in (None, tundev)):
            routed.discard(net)
    return routed


def dns_of(root: Path) -> dict:
    """What the root's resolver configuration says: resolv.conf's nameservers, the dnsmasq-style
    per-domain servers (server=/a/b/ip: {domain: {ip}}) and plain servers (server=ip) of every file
    under it (but /run/credentials)."""
    resolv = root / "etc/resolv.conf"
    nameservers = re.findall(r"^\s*nameserver\s+(\S+)", resolv.read_text(), re.M) if resolv.exists() else []
    per_domain, plain = {}, []
    for f in root.rglob("*"):
        if not f.is_file() or "credentials" in f.parts:
            continue
        try:
            text = f.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for line in text.splitlines():
            line = line.strip()
            m = re.fullmatch(r"(?:--)?server=/(.+)/([^/#\s]+)(?:#\d+)?", line)
            if m:
                for domain in m.group(1).split("/"):
                    per_domain.setdefault(domain.lower().strip("."), set()).add(m.group(2))
                continue
            m = re.fullmatch(r"(?:--)?server=([^/#\s]+)(?:#\d+)?", line)
            if m:
                plain.append(m.group(1))
    return {"nameservers": nameservers, "per_domain": per_domain, "plain": plain}


@pytest.fixture
def booted(sb, short_tmp):
    def run(stage, nb_up_fails=False, **env):
        root = short_tmp / "r"
        if root.exists():
            shutil.rmtree(root)
        for d in ("run/credentials", "var/run", "var/log", "etc", "usr/share/vpnc-scripts"):
            (root / d).mkdir(parents=True)
        (root / "etc/resolv.conf").write_text(f"nameserver {ORIGINAL_NAMESERVER}\noptions ndots:0\n")
        (root / "etc/hosts").write_text("127.0.0.1 localhost\n")
        stock = root / "usr/share/vpnc-scripts/vpnc-script"
        stock.write_text(STOCK_VPNC_SCRIPT.replace("@ROOT@", str(root)))
        stock.chmod(0o755)
        entries = list(stage.spec.entries)
        handed = dict(e[4:].split("=", 1) for e in entries if e.startswith("env:") and "=" in e)
        for f in run_credentials(stage).iterdir():
            shutil.copy(f, root / "run/credentials" / f.name)
        # NetBird's client: its daemon is up once its socket is there; `up` records its arguments.
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(root / "var/run/netbird.sock"))
        up = sb.tmp / "netbird-up.argv"
        up.unlink(missing_ok=True)
        sb.stub("netbird", f"""case "$1" in
  service) exit 0 ;;
  up) printf '%s\\n' "$@" >"{up}"; exit {1 if nb_up_fails else 0} ;;
esac
exit 0
""")
        oc_log = sb.tmp / "root-oc"
        openconnect_stub(sb, oc_log, default_script=stock)
        ip_log = root / "ip.log"
        sb.stub("ip", IP_STUB.replace("@LOG@", str(ip_log)))
        sb.stub("dnsmasq", f'printf "%s\\n" "$*" >>"{root}/dnsmasq.argv"\nexit 0\n')
        # The plugin's files as the image has them (/opt/plugins/vpn), their container paths moved too.
        plugin = root / "opt/plugins/vpn"
        source = REPO / "plugins/vpn"
        for f in sorted(source.rglob("*")) if source.is_dir() else []:
            rel = f.relative_to(source)
            if rel.parts[0] == "tests" or "__pycache__" in rel.parts or not f.is_file():
                continue
            (plugin / rel).parent.mkdir(parents=True, exist_ok=True)
            try:
                (plugin / rel).write_text(relocate(f.read_text(), root))
            except UnicodeDecodeError:
                shutil.copy(f, plugin / rel)
            (plugin / rel).chmod(f.stat().st_mode & 0o777)
        copies = []
        for name in ("root-init.sh", "agent-init.sh"):
            if not (plugin / name).exists():
                pytest.fail(f"plugins/vpn/{name}: the vpn plugin has no such container stage")
            copies.append(plugin / name)
        try:
            done = sb.sh(f". {copies[0]}\n. {copies[1]}\necho BOOT-GOES-ON",
                         **{**handed, "PLUGIN_DIR": plugin, "SSL_CERT_FILE": fake_anyconnect.CA, **env})
        finally:
            sock.close()
        events = jsonl(oc_log / "events.jsonl")
        tundev = next((e["tundev"] for e in events if e["event"] == "connected"), "tun0")
        ip_calls = [json.loads(line) for line in ip_log.read_text().splitlines()] if ip_log.exists() else []
        return types.SimpleNamespace(
            run=done, root=root, events=events, ip=ip_calls,
            up=up.read_text().splitlines() if up.exists() else None,
            routes=lambda: routes_of([json.loads(x) for x in ip_log.read_text().splitlines()] if ip_log.exists() else [], tundev),
            calls=lambda: [c["argv"] for c in jsonl(oc_log / "calls.jsonl")],
            dns=lambda: dns_of(root),
            alive=lambda: [int(p) for p in ((oc_log / "pids").read_text().split() if (oc_log / "pids").exists() else [])
                           if _alive(int(p))])
    return run


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    try:  # a zombie is gone
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


# --- a run end to end --------------------------------------------------------------------------------

@pytest.fixture
def driven(sb, short_tmp):
    """driven(config, **env): the driver interface's run of the project with `config` (BASE's agent
    added), as a session starts it, against the stand-in docker."""
    from interfaces.driver.host import runs
    sb.docker()
    sb.env["TMPDIR"] = str(short_tmp)
    add_auth(sb, TOK)

    def run(config, **env):
        sb.config({**BASE, **config})
        done = subprocess.run(runs.command(), cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=180, check=False)
        creates = [c[2] for c in agents_creates(FakeDocker(sb.tmp / "fake-docker").calls())]
        created = dict(e.split("=", 1) for e in creates[-1]["Env"]) if creates else None
        return types.SimpleNamespace(returncode=done.returncode, said=done.stdout + done.stderr, created=created,
                                     plugins=(created or {}).get("ENABLED_PLUGINS", "").split())
    return run


@pytest.fixture
def hosted(hosted):
    """support.plugins' `hosted`, failing the test (not erroring it) where there is no vpn plugin."""
    def run(names, **env):
        if "vpn" in names.split() and not (REPO / "plugins/vpn/plugin.json").exists():
            pytest.fail("no vpn plugin (plugins/vpn/plugin.json)")
        return hosted(names, **env)
    return run


@pytest.fixture(autouse=True)
def vpn_plugin_or_fail(sb, monkeypatch):
    """sb.plugin("vpn") where there is no vpn plugin: the test fails saying so (not a KeyError)."""
    plugin = sb.plugin

    def checked(name, *args, **kwargs):
        if name == "vpn" and not (REPO / "plugins/vpn/plugin.json").exists():
            pytest.fail("no vpn plugin (plugins/vpn/plugin.json)")
        return plugin(name, *args, **kwargs)
    monkeypatch.setattr(sb, "plugin", checked)

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
