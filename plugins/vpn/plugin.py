"""vpn's host side: the services of .plugins["vpn"].services (VPN-01), each of its `type`, checked
all of them before any is connected, then each started in the order listed: a NetBird service
(netbird.py: a setup key minted with a netbird-pat, NB-02..NB-14) and an AnyConnect service
(anyconnect.py: the host's login with an anyconnect-password, AC-01..AC-17). The container's stages
(root-init.sh, agent-init.sh) take VPN_SERVICES, the types listed, and connect each on its own
(VPN-02).

The authentications a service's `auth` names are read here, from auth.json in SANDBOX_SETTINGS_DIR
(AUTH-19, AUTH-24): the setting takes three types, so it fills no variables. Only
.plugins["vpn"] is read: a project file's .plugins["netbird"] is neither read nor migrated (VPN-07).
"""
import importlib.util
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
TUN = "/dev/net/tun"
SETTING = '.plugins["vpn"].services'
TAKES = {"netbird": ("netbird-pat", "netbird-setup-key"), "anyconnect": ("anyconnect-password",)}


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"sandbox_plugin_vpn_{name}", HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


netbird = _load("netbird")
anyconnect = _load("anyconnect")
SERVICES = {"netbird": netbird, "anyconnect": anyconnect}


def register(api):
    api.on_start(start)


def start(run):
    try:
        services = check_services(run.config(".services", []))
    except ValueError as e:
        run.die(str(e))
    if not services:
        return
    # WireGuard and openconnect need a tun device and the capability to configure interfaces and
    # routes (VPN-05). Bridge networking is deliberately kept (never --network host), so the tunnels
    # live in the container's own netns and cannot see the host's.
    if run.runtime("runtime.info")["tun"] is not True:  # the host's, as its runtime answers (RTM-05)
        run.die(f"the vpn plugin needs {TUN} on the host (load the 'tun' kernel module).")
    try:
        file, entries = read_auth(run.env)
        checked = []
        for service in services:
            kind = service["type"]
            name, entry = auth_of(service, entries, file)
            checked.append((kind, SERVICES[kind].check(run, service, name, entry)))
    except ValueError as e:
        run.die(str(e))
    run.pass_feature("tun")
    for kind, prepared in checked:
        try:
            SERVICES[kind].start(run, prepared)
        except ValueError as e:
            run.die(str(e))
    run.pass_value("VPN_SERVICES", " ".join(kind for kind, _ in checked))


def check_services(services) -> list:
    """The services listed, each an object with a type of its own (VPN-03). ValueError naming what is wrong."""
    if services in (None, "", [], {}):
        return []
    if not isinstance(services, list):
        raise ValueError(f"{SETTING} must be a list of services, not {json.dumps(services)}.")
    seen = {}
    for i, service in enumerate(services, 1):
        if not isinstance(service, dict):
            raise ValueError(f"entry {i} of {SETTING} is not an object with a type: {json.dumps(service)}.")
        kind = service.get("type")
        if kind not in TAKES:
            raise ValueError(f"entry {i} of {SETTING} has the type {json.dumps(kind)}: a service's type is "
                             "netbird or anyconnect.")
        if kind in seen:
            raise ValueError(f"entry {i} of {SETTING} has the type '{kind}', as entry {seen[kind]} has: "
                             "list each type once.")
        seen[kind] = i
    return services


def read_auth(env) -> tuple:
    """The authentication file, auth.json in SANDBOX_SETTINGS_DIR (AUTH-02, AUTH-24): (its path, its entries).
    ValueError naming what is wrong (AUTH-05: a file others may read is not used)."""
    if not env.get("SANDBOX_SETTINGS_DIR"):
        raise ValueError("SANDBOX_SETTINGS_DIR is not set: there are no authentications to read.")
    file = os.path.join(env["SANDBOX_SETTINGS_DIR"], "auth.json")
    if not os.access(file, os.R_OK):
        raise ValueError(f"there are no authentications at '{file}'.")
    if os.stat(file).st_mode & 0o077:
        raise ValueError(f"authentications '{file}' hold keys and tokens: make the file readable by you alone (chmod 600 {file}).")
    try:
        with open(file) as f:
            entries = json.load(f)
        if not isinstance(entries, dict):
            raise ValueError
    except (ValueError, OSError):
        raise ValueError(f"authentications '{file}' are not valid JSON.") from None
    return file, entries


def auth_of(service: dict, entries: dict, file: str) -> tuple:
    """The authentication the service's `auth` names: (its name, its entry), of a type the service
    takes (VPN-04). ValueError naming the service's type and the authentication."""
    kind, name = service["type"], service.get("auth")
    takes = " or ".join(TAKES[kind])
    if not isinstance(name, str) or not name:
        raise ValueError(f"the {kind} service of {SETTING} names no authentication in its auth "
                         f"({json.dumps(name)}): name a {takes}.")
    entry = entries.get(name)
    if not isinstance(entry, dict):
        raise ValueError(f"the {kind} service's auth '{name}': no authentication '{name}' in {file}.")
    if entry.get("type") not in TAKES[kind]:
        found = entry.get("type") if isinstance(entry.get("type"), str) and entry.get("type") else "entry without a type"
        raise ValueError(f"the {kind} service's auth '{name}' in {file} is a {found}, not a {takes}.")
    return name, entry
