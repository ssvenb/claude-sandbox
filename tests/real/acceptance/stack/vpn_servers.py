"""The servers of the vpn plugin's two services, real ones, on a host of the test's own (stack_host.py), for what a VPN's client does to a container's names and routes (test_stack_two_networks.py):

    anyconnect(host)       ocserv, on port 4443 of the host: a split tunnel for all of 10.0.0.0/8, in which the runs' networks lie (INST-144), and the DNS server CORP_DNS for the domain corp.test alone
      session(host, image) a login there as the vpn plugin's host side does it (AC-03): what is in /run/credentials/anyconnect-session
    netbird(host)          NetBird's management and signal servers, of the version the plugin installs, with an account of the test's; the one who signs in there is anybody with a token of the test's own key
      setup_key(host, dns=False)   a setup key of it, single-use (NB-03); with `dns` its peers are in a group whose DNS server, one on the host, is to be asked for every name (a "primary" nameserver group)

Everything on the host's own addresses, which a container reaches over its way out."""
from __future__ import annotations

import base64
import json
import re
import secrets
import shlex

from support.harness import REPO

# Below 32768: from there on Linux gives ports to the connections that are opened, one of which may have it.
PORT, MANAGEMENT, SIGNAL, KEYS = 4443, 23080, 23081, 23082  # ocserv's; NetBird's servers'; where the test's own key is to be had
CORP_DNS, CORP = "10.99.0.1", {"intranet.corp.test": "10.77.1.2"}
OCSERV = f"""auth = "plain[passwd=/etc/ocserv/test.passwd]"
tcp-port = {PORT}
run-as-user = nobody
run-as-group = daemon
socket-file = /run/ocserv-test
server-cert = /etc/ocserv/test.pem
server-key = /etc/ocserv/test.key
isolate-workers = false
max-clients = 16
max-same-clients = 0
keepalive = 300
try-mtu-discovery = false
cookie-timeout = 600
deny-roaming = false
use-occtl = false
pid-file = /run/ocserv-test.pid
device = vpns
predictable-ips = true
ipv4-network = 10.99.0.0/24
dns = {CORP_DNS}
split-dns = corp.test
route = 10.0.0.0/255.0.0.0
ping-leases = false
cisco-client-compat = true
"""


def address(host) -> str:
    """The host's own, which its containers reach over their way out."""
    return host.sh("hostname -I").split()[0]


def packages(host, *names: str) -> None:
    host.sh(f"dpkg -s {' '.join(names)} >/dev/null 2>&1 || {{ apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends {' '.join(names)} >/dev/null; }}", timeout=600)


def anyconnect(host) -> None:
    packages(host, "ocserv", "dnsmasq-base")
    host.sh("systemctl disable --now ocserv.service ocserv.socket 2>/dev/null; true")
    host.sh("mkdir -p /etc/ocserv && cat >/etc/ocserv/test.conf", input=OCSERV)
    host.sh(f"cd /etc/ocserv && openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -keyout test.key -out test.pem -days 3 -subj /CN={address(host)} -addext subjectAltName=IP:{address(host)} 2>/dev/null")
    host.sh("printf 'of-the-vpn\\nof-the-vpn\\n' | ocpasswd -c /etc/ocserv/test.passwd nina")
    host.sh("systemd-run --quiet --unit cs-test-ocserv ocserv --foreground --config /etc/ocserv/test.conf")
    resolver(host)
    assert host.until(lambda: host.run(f"timeout 2 bash -c '</dev/tcp/127.0.0.1/{PORT}'").status == 0, 60), f"the check itself: ocserv does not listen: {host.run('journalctl --no-pager -u cs-test-ocserv').said[-2000:]}"


def resolver(host) -> None:
    """A DNS server at CORP_DNS that knows the names of CORP and no other: it says of each other one that there is none."""
    if host.run("systemctl is-active --quiet cs-test-dns").status == 0:
        return
    host.sh(f"ip link add cs-corp type dummy && ip address add {CORP_DNS}/32 dev cs-corp && ip link set cs-corp up")
    known = " ".join(f"--address=/{name}/{where}" for name, where in CORP.items())
    host.sh(f"systemd-run --quiet --unit cs-test-dns dnsmasq --keep-in-foreground --conf-file=/dev/null --no-resolv --no-hosts --listen-address={CORP_DNS} --bind-interfaces {known}")


def session(host, image: str) -> str:
    """The plugin's three lines, of what openconnect says once it has logged in (the program is the image's own)."""
    server = f"https://{address(host)}:{PORT}"
    pin = "pin-sha256:" + host.sh("openssl x509 -in /etc/ocserv/test.pem -noout -pubkey | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64").strip()
    done = host.run(shlex.join(["docker", "run", "--rm", "--interactive", "--entrypoint", "openconnect", image, "--protocol=anyconnect", "--authenticate", "--non-inter", "--passwd-on-stdin", "--user=nina", f"--servercert={pin}", server]), input="of-the-vpn\n")
    said = dict(re.findall(r"^(COOKIE|CONNECT_URL|FINGERPRINT|RESOLVE)='?([^'\n]*)'?$", done.said, re.M))
    assert {"COOKIE", "FINGERPRINT", "CONNECT_URL"} <= set(said), f"the check itself: no login: {done.said[-2000:]}"
    return "".join(f"{name}={value}\n" for name, value in said.items())


# --- NetBird ---------------------------------------------------------------------------------------------------------------------------------------------------

def version() -> str:
    return re.search(r"^NETBIRD_VERSION=(\S+)$", (REPO / "plugins/vpn/install.sh").read_text(), re.M)[1]


# What signs a user in at a NetBird of one's own is an identity provider's token; here the test's own key's, which the management server fetches at `keys`.
SIGNED = r"""set -e
cd /root/netbird
[ -f key.pem ] || openssl genrsa -out key.pem 2048 2>/dev/null
python3 -I - <<'PY'
import base64, json, subprocess, time
b64 = lambda data: base64.urlsafe_b64encode(data).rstrip(b"=").decode()
n = bytes.fromhex(subprocess.run(["openssl", "rsa", "-in", "key.pem", "-noout", "-modulus"], capture_output=True, text=True, check=True).stdout.strip().partition("=")[2])
json.dump({"keys": [{"kty": "RSA", "alg": "RS256", "use": "sig", "kid": "test", "n": b64(n), "e": "AQAB"}]}, open("www/keys", "w"))
body = ".".join(b64(json.dumps(x).encode()) for x in ({"alg": "RS256", "typ": "JWT", "kid": "test"}, {"iss": "@ISSUER@", "aud": "test", "sub": "nina", "iat": int(time.time()) - 60, "exp": int(time.time()) + 86400}))
open("token", "w").write(body + "." + b64(subprocess.run(["openssl", "dgst", "-sha256", "-sign", "key.pem"], input=body.encode(), capture_output=True, check=True).stdout))
PY
"""


def netbird(host) -> None:
    at, issuer = address(host), f"http://{address(host)}:{KEYS}/"
    config = {"Stuns": [], "TURNConfig": {"Turns": [], "CredentialsTTL": "12h", "Secret": "x", "TimeBasedCredentials": False}, "Signal": {"Proto": "http", "URI": f"{at}:{SIGNAL}", "Username": "", "Password": None},
              "Datadir": "/var/lib/netbird", "DataStoreEncryptionKey": base64.b64encode(b"0" * 32).decode(), "StoreConfig": {"Engine": "sqlite"},
              "HttpConfig": {"Address": f"0.0.0.0:{MANAGEMENT}", "AuthIssuer": issuer, "AuthAudience": "test", "AuthKeysLocation": f"{issuer}keys", "AuthUserIDClaim": "sub", "IdpSignKeyRefreshEnabled": False},
              "DeviceAuthorizationFlow": {"Provider": "none", "ProviderConfig": {}}}
    host.sh("mkdir -p /root/netbird/www /root/netbird/etc && cat >/root/netbird/etc/management.json", input=json.dumps(config))
    host.sh("bash", input=SIGNED.replace("@ISSUER@", issuer))
    host.run("systemctl stop cs-test-keys; docker rm --force cs-test-signal cs-test-management")  # made anew after Sysbox's installation, which wants no container there
    host.sh(f"systemd-run --quiet --unit cs-test-keys python3 -I -m http.server {KEYS} --bind 0.0.0.0 --directory /root/netbird/www")
    for image in ("management", "signal"):
        host.sh(f"docker pull --quiet netbirdio/{image}:{version()}", timeout=600)
    host.docker("run", "--detach", "--name", "cs-test-signal", "--network", "host", f"netbirdio/signal:{version()}", "--port", str(SIGNAL), "--metrics-port", "23091", "--log-file", "console")
    host.docker("run", "--detach", "--name", "cs-test-management", "--network", "host", "--env", "NB_DISABLE_GEOLOCATION=true", "--volume", "/root/netbird/etc:/etc/netbird", f"netbirdio/management:{version()}", "--port", str(MANAGEMENT),
                "--metrics-port", "23090", "--log-file", "console", "--disable-anonymous-metrics", "--dns-domain", "mesh.test")
    assert host.until(lambda: api(host, "GET", "groups") is not None, 90, 1), f"the check itself: NetBird's management server does not answer: {host.run('docker logs --tail 40 cs-test-management').said}"


def api(host, method: str, path: str, body=None):
    """NetBird's REST API as the account's owner; None where it does not answer with a success."""
    done = host.run(f"curl -sS --max-time 20 --fail-with-body -X {method} -H \"Authorization: Bearer $(cat /root/netbird/token)\" -H 'Content-Type: application/json' {'--data-binary @- ' if body is not None else ''}http://127.0.0.1:{MANAGEMENT}/api/{path}",
                    input=json.dumps(body) if body is not None else None)
    return json.loads(done.said) if done.status == 0 and done.said.strip() else None


def setup_key(host, dns: bool = False) -> str:
    group = api(host, "POST", "groups", {"name": f"sandboxes-{secrets.token_hex(3)}"})
    assert group, "the check itself: NetBird made no group"
    if dns:
        packages(host, "dnsmasq-base")
        asked = {"name": f"every name of {group['name']}", "description": "", "nameservers": [{"ip": address(host), "ns_type": "udp", "port": 5353}], "enabled": True, "groups": [group["id"]], "primary": True, "domains": [], "search_domains_enabled": False}
        if host.run("systemctl is-active --quiet cs-test-dns-of-all").status != 0:
            host.sh(f"systemd-run --quiet --unit cs-test-dns-of-all dnsmasq --keep-in-foreground --conf-file=/dev/null --no-hosts --port=5353 --listen-address={address(host)} --bind-interfaces")
        assert api(host, "POST", "dns/nameservers", asked), "the check itself: NetBird took no nameserver group"
    made = api(host, "POST", "setup-keys", {"name": group["name"], "type": "reusable", "expires_in": 86400, "auto_groups": [group["id"]], "usage_limit": 0, "ephemeral": True})
    assert made and made.get("key"), f"the check itself: NetBird made no setup key: {made}"
    return made["key"]
