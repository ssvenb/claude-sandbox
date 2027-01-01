#!/usr/bin/python3 -I
"""Root's part of a level-2 machine, once: what install-host.sh and ./install.sh would leave there. It runs on the host as root and needs Docker; it starts no container.

    host_part.py JSON      {"uid", "gid", "range", "ref", "web": {"address", "port", "names"} | null, "sign_in": {…} | null, "without": [drivers], "environment": text}

    /var/lib/claude-sandbox/<uid>      the key, the tokens, passwd, the authorities, the environment file, the certificates, the sign-in's: those that are there stay
    the volume claude-sandbox-<uid>    made where it is missing, with its directories; state/agent/homes of an existing one moves to state/homes
    /etc/claude-sandbox/compose.yml    the small file, which includes the release's; host.yml: what only this host has; .env: its values

It writes no unit and asks systemd for nothing."""
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

o = json.loads(sys.argv[1])
uid, gid = o["uid"], o["gid"]
KEPT, ETC = Path(f"/var/lib/claude-sandbox/{uid}"), Path("/etc/claude-sandbox")
SIGN = KEPT / "sign-in"
os.umask(0o077)


def write(path, data, mode=0o400, owner=uid):
    data = data.encode() if isinstance(data, str) else data
    if path.is_file() and path.read_bytes() == data:
        return
    new = path.with_name(path.name + ".new")
    new.unlink(missing_ok=True)
    new.write_bytes(data)
    os.chown(new, owner, -1)
    os.chmod(new, mode)
    os.replace(new, path)


def docker(*argv):
    return subprocess.run(["docker", *argv], check=True, capture_output=True, text=True).stdout.strip()


KEPT.mkdir(parents=True, exist_ok=True)
SIGN.mkdir(exist_ok=True)
key = (KEPT / "service.key").read_bytes() if (KEPT / "service.key").exists() else secrets.token_bytes(32)
write(KEPT / "service.key", key)
for who in ("driver", "executor"):
    write(KEPT / f"{who}.token", f"{who}.{hmac.new(key, who.encode(), hashlib.sha256).hexdigest()}")
write(KEPT / "passwd", f"root:x:0:0:root:/root:/usr/sbin/nologin\nsandbox:x:{uid}:{gid}::/home/sandbox:/bin/sh\n")
trusted = Path("/etc/ssl/certs/ca-certificates.crt").read_bytes()
write(KEPT / "authorities.crt", trusted)
if "environment" in o or not (KEPT / "environment").exists():
    write(KEPT / "environment", o.get("environment", "SANDBOX_HOST_NAME=box\n"))
if not (KEPT / "certificates").is_dir():
    (KEPT / "certificates").mkdir()
    os.chmod(KEPT / "certificates", 0o755)

# the volume
volume = f"claude-sandbox-{uid}"
docker("volume", "create", "--label", f"claude-sandbox.owner={uid}", volume)
top = Path(os.path.realpath(docker("volume", "inspect", "--format", "{{.Mountpoint}}", volume)))
os.chmod(top, 0o700)


def directory(path):
    path.mkdir(exist_ok=True)
    assert path.is_dir() and not path.is_symlink(), path
    os.chown(path, uid, gid)


for part in ("state", "workspaces", "data", "state/agent"):
    if not (top / part).is_dir():
        directory(top / part)
old, new = top / "state/agent/homes", top / "state/homes"
if not new.exists() and old.is_dir() and not old.is_symlink():
    os.rename(old, new)  # ASM-65: one step within a file system
    print("moved state/agent/homes to state/homes")
for part in ("sessions", "runs", "volumes", "homes", "agent/homes", "credentials", "plugin-data", "credproxy", "delegation"):
    if not (top / "state" / part).is_dir():
        directory(top / "state" / part)

# the host's values and what only it has
blocks = list(ipaddress.ip_network(o.get("range", "10.213.0.0/16")).subnets(new_prefix=28))[-4:]
web, sign, own = o.get("web"), o.get("sign_in"), {}
command = ["/opt/venv/bin/python", "/opt/claude-sandbox/drivers/web/main.py", "--behind", "${CLAUDE_SANDBOX_NET_WEB}"]
if web:
    ports = [{"target": 8080, "published": str(web["port"]), "host_ip": web["address"], "protocol": "tcp"}]
    own = {"web": {"command": [*command, f"--bind={web['address']}", f"--port={web['port']}", *(["--insecure-no-login"] if web["address"] != "127.0.0.1" else []), *(f"--allow-host={n}" for n in web.get("names", []))]}, "web-server": {"networks": {"front": {}}, "ports": ports}}
if sign:
    host = sign["host"]
    own = {"web": {"command": [*command, f"--allow-host={host}"], "environment": {"SANDBOX_WEB_SUBDOMAINS": "1"}}, "web-server": {"networks": {"signed": {}}},
           "sign-in": {"ports": [{"target": 4180, "published": str(sign["port"]), "protocol": "tcp"}]}}
    settings = {"provider": "google", "client_id": "lab", "client_secret": "lab", "cookie_secret": "0123456789abcdef0123456789abcdef", "email_domains": ["example.com"], "skip_provider_button": True,
                "redirect_url": f"https://{host}/oauth2/callback", "cookie_domains": [f".{host}"], "upstreams": ["http://web-server.:8080/"], "http_address": "0.0.0.0:4180", "request_logging": False}
    write(SIGN / "settings", "".join(f"{k} = {json.dumps(v)}\n" for k, v in settings.items()))
    for name, data in (("certificate", b""), ("key", b""), ("authorities", trusted)):
        write(SIGN / name, data)


def mounted(*names):
    """What the digest labels stand for (STK-06): Compose does not notice what a mounted file holds."""
    return hashlib.sha256(b"".join((KEPT / n).read_bytes() for n in names if (KEPT / n).is_file())).hexdigest()[:16]


service = mounted("passwd", "authorities.crt", "service.key")
driver = mounted("passwd", "authorities.crt", "driver.token", "environment")
said = {s: service for s in ("SANDBOX", "AGENT", "CREDENTIALS", "PLUGIN_DATA", "CREDPROXY", "DELEGATION", "POLL")} | {s: driver for s in ("SWEEP", "WEB", "ORCHESTRATOR")} \
    | {"JOBS": mounted("passwd", "authorities.crt", "executor.token", "environment"), "SIGN_IN": mounted("sign-in/settings", "sign-in/authorities", "sign-in/certificate", "sign-in/key")}
without = o.get("without", [])
profiles = [p for p, on in (("orchestrator", True), ("web", web or sign), ("sign-in", sign)) if on and p not in without]
env = {"CLAUDE_SANDBOX_HOST_PART_1": "1", "CLAUDE_SANDBOX_UID": uid, "CLAUDE_SANDBOX_GID": gid, "CLAUDE_SANDBOX_KEPT": KEPT, "COMPOSE_PROFILES": ",".join(profiles),
       **{f"CLAUDE_SANDBOX_NET_{n}": b for n, b in zip(("FRONT", "SIGNED", "WEB", "SERVICES"), blocks)}, **{f"CLAUDE_SANDBOX_MOUNTED_{n}": v for n, v in said.items()}}
ETC.mkdir(exist_ok=True)
os.chmod(ETC, 0o755)
write(ETC / ".env", "".join(f"{k}={v}\n" for k, v in env.items()), 0o600, 0)
write(ETC / "host.yml", json.dumps({"services": own}, indent=1) + "\n", 0o600, 0)  # JSON is YAML
write(ETC / "compose.yml", f'name: claude-sandbox\ninclude:\n  - path: ["oci://{o["ref"]}", ./host.yml]\n', 0o644, 0)
