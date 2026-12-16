"""The vpn plugin's AnyConnect service (an `"type": "anyconnect"` entry of .plugins["vpn"].services),
host side. The host logs in to the service's `server` with `openconnect --authenticate` (AC-03),
the username and password of its anyconnect-password staying here (AC-04): the password goes to
openconnect on stdin alone, never on a command line (AC-05), and openconnect verifies the server's
certificate against this machine's trust store. The container gets only what the login gave: the
session's cookie, the server's URL and its certificate's fingerprint, in a file of its own,
/run/credentials/anyconnect-session (AC-08, SEC-79), with which it connects to that server alone
(AC-09). The exit hook logs the session out (AC-16), warning where it cannot.

The cookie is the one credential the container gets that may stay valid beyond 24 hours (SEC-79):
the server, not the sandbox, decides how long. Where this process is killed with SIGKILL, the exit
hook does not run, and the cookie works until the server ends the session (AC-16's note).
"""
import http.client
import ipaddress
import json
import os
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import urllib.parse

SETTING = '.plugins["vpn"].services'
SERVICE = f"the anyconnect service of {SETTING}"
CREDENTIAL = "anyconnect-session"  # /run/credentials/<this> (AC-08)
LOGIN_TIMEOUT = 60  # seconds the host's login may take
LOGOUT_TIMEOUT = 10  # seconds the logout may take
LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
HOST = re.compile(rf"(?=.{{1,253}}$){LABEL}(?:\.{LABEL})*")
DOMAIN = re.compile(rf"(?=.{{1,253}}$){LABEL}(?:\.{LABEL})*\.?")
URL_PATH = re.compile(r"[A-Za-z0-9._~/%+=-]*")


def check(run, service: dict, name: str, entry: dict) -> dict:
    """The service's settings, its anyconnect-password `name` (`entry`) and the host's openconnect,
    checked before any service is started: what start() takes. ValueError naming what is wrong
    (AC-02, AC-12, AC-17)."""
    server = check_server(service.get("server"))
    routes = [check_route(r) for r in listed(service, "routes")]
    domains = [check_domain(d) for d in listed(service, "domains")]
    username, password = entry.get("username"), entry.get("password")
    for field, value in (("username", username), ("password", password)):
        if not isinstance(value, str) or not value or "\n" in value or "\r" in value:
            raise ValueError(f"the anyconnect service's auth '{name}' lacks a {field} (one line of text).")
    env = {**os.environ, **run.env, "LC_ALL": "C"}
    exe = shutil.which("openconnect", path=env.get("PATH")) or shutil.which("openconnect")
    if not exe:
        raise ValueError("an AnyConnect service needs openconnect on this machine (install the openconnect package).")
    return {"server": server, "routes": unique(routes), "domains": unique(domains), "username": username,
            "password": password, "exe": exe, "env": env}


def start(run, checked: dict) -> None:
    """The host's login (AC-03), its session handed to the container (AC-08) and logged out when the
    run ends (AC-16). ValueError naming the server and what failed (AC-06, AC-07)."""
    server = checked["server"]
    session = login(checked)
    run.on_exit(lambda: logout(server, session))
    print(f"🔑 AnyConnect: logged in to {server}", flush=True)
    credential = "".join(f"{k}={session[k]}\n" for k in ("COOKIE", "CONNECT_URL", "FINGERPRINT", "RESOLVE") if session.get(k))
    run.put_credential(CREDENTIAL, credential)  # a file of its own, put with the credentials service (CRED-02)
    run.pass_value("VPN_AC_SERVER", server)
    run.pass_value("VPN_AC_ROUTES", " ".join(checked["routes"]))
    run.pass_value("VPN_AC_DOMAINS", " ".join(checked["domains"]))


def warn(text: str) -> None:
    print(f"⚠️  vpn: anyconnect: {text}", file=sys.stderr, flush=True)


# --- the settings -----------------------------------------------------------------------------------

def check_server(server) -> str:
    """A host name, optionally with :port, or an https:// URL (AC-02)."""
    wrong = ValueError(f"the server of {SERVICE} must be a host name, optionally with :port, or an https:// URL, "
                       f"not {json.dumps(server)}.")
    if not isinstance(server, str):
        raise wrong
    if server.startswith("https://"):
        url = urllib.parse.urlsplit(server)
        try:
            port = url.port
        except ValueError:
            raise wrong from None
        if (url.username is not None or url.password is not None or url.query or url.fragment
                or not HOST.fullmatch(url.hostname or "") or port == 0 or not URL_PATH.fullmatch(url.path)):
            raise wrong
        return server
    found = re.fullmatch(r"([^:]+)(?::([0-9]{1,5}))?", server)
    if not found or not HOST.fullmatch(found.group(1)) or (found.group(2) and not 0 < int(found.group(2)) < 65536):
        raise wrong
    return server


def listed(service: dict, key: str) -> list:
    value = service.get(key)
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"the {key} of {SERVICE} must be a list, not {json.dumps(value)}.")
    return value


def check_route(route) -> str:
    """An IPv4 or IPv6 network in CIDR notation, no default route (AC-12): it, normalised."""
    try:
        if not isinstance(route, str) or "/" not in route:
            raise ValueError
        net = ipaddress.ip_network(route.strip(), strict=False)
    except ValueError:
        net = None
    if net is None or net.prefixlen == 0:
        raise ValueError(f"the routes of {SERVICE} hold {json.dumps(route)}, which is no IPv4 or IPv6 network in "
                         "CIDR notation other than a default route.")
    return str(net)


def check_domain(domain) -> str:
    """A domain name (AC-12): it, lower case, without a trailing dot."""
    if not isinstance(domain, str) or not DOMAIN.fullmatch(domain):
        raise ValueError(f"the domains of {SERVICE} hold {json.dumps(domain)}, which is no domain name.")
    return domain.lower().rstrip(".")


def unique(values: list) -> list:
    return list(dict.fromkeys(values))


# --- the login and the logout -----------------------------------------------------------------------

def login(checked: dict) -> dict:
    """openconnect --authenticate: the username on its command line, the password on its stdin
    (AC-05), nothing asked of a terminal. What it printed (COOKIE, CONNECT_URL, FINGERPRINT,
    RESOLVE), checked; ValueError naming the server and what failed."""
    server = checked["server"]
    argv = [checked["exe"], "--protocol=anyconnect", "--authenticate", "--non-inter", "--passwd-on-stdin",
            f"--user={checked['username']}", "--", server]
    try:
        done = subprocess.run(argv, input=checked["password"] + "\n", env=checked["env"], capture_output=True,
                              text=True, timeout=LOGIN_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise ValueError(f"could not reach the AnyConnect server {server}: no login within {LOGIN_TIMEOUT} s.") from None
    except OSError as e:
        raise ValueError(f"could not run openconnect to log in to {server}: {e.strerror or e}.") from None
    said = [line.strip() for line in done.stderr.splitlines() if line.strip()]
    if done.returncode != 0:
        raise ValueError(failure(server, said, done.returncode))
    session = {}
    for line in done.stdout.splitlines():
        found = re.fullmatch(r"([A-Z_]+)=(.*)", line.strip())
        if found:
            try:
                words = shlex.split(found.group(2))
            except ValueError:
                words = []
            session[found.group(1)] = words[0] if len(words) == 1 else ""
    printed = list(session)
    if not session.get("CONNECT_URL"):
        session["CONNECT_URL"] = server if server.startswith("https://") else f"https://{server}/"
    # One line each, nothing a shell or a sed could take apart. The cookie may be a list of cookies,
    # "name=value; name=value": openconnect built with HPKE (as Debian's and Ubuntu's 9.x are) prints
    # "openconnect_strapkey=<key>; webvpn=<session>", which --cookie-on-stdin splits again.
    valid = {"COOKIE": r"[^\s';]+(?:; [^\s';]+)*", "CONNECT_URL": r"https://[^\s']+",
             "FINGERPRINT": r"[A-Za-z0-9:+/=_-]+", "RESOLVE": r"[^\s']*"}
    for key, pattern in valid.items():
        if not re.fullmatch(pattern, session.get(key, "")):  # RESOLVE alone may be missing
            why = (f"its {key} line is not in a form the sandbox takes" if key in printed
                   else f"it printed no {key} line")
            raise ValueError(f"openconnect logged in to the AnyConnect server {server}, but gave no {key.lower()} "
                             f"the container could connect with: {why} (it printed "
                             f"{', '.join(printed) or 'no KEY=value line'}).")
    return session


def webvpn(cookie: str) -> str:
    """The session's webvpn cookie out of what the login gave: the webvpn entry of a cookie list
    ("openconnect_strapkey=<key>; webvpn=<session>"), else the cookie itself."""
    for part in cookie.split("; "):
        if part.startswith("webvpn="):
            return part[len("webvpn="):]
    return cookie


def failure(server: str, said: list, code: int) -> str:
    """What openconnect's failed login says, as the run's error: the server and what failed."""
    why = "; ".join(said[-3:]) or f"openconnect exited with {code}"
    text = " ".join(said).lower()
    if "failed verification" in text or "verify failed" in text or "didn't match" in text:
        return f"could not log in to the AnyConnect server {server}: this machine does not trust its certificate ({why})."
    if "login failed" in text or "authentication failed" in text or "invalid username" in text or "invalid password" in text:
        return f"could not log in to the AnyConnect server {server}: it refused the username or password ({why})."
    if "user input required" in text or "client certificate" in text or "fgets" in text:
        return (f"could not log in to the AnyConnect server {server}: it asks for more than the username and password "
                f"({why}). An AnyConnect service logs in with a username and password alone.")
    if "failed to connect" in text or "failed to open https connection" in text or "getaddrinfo" in text \
            or "name or service not known" in text:
        return f"could not reach the AnyConnect server {server} ({why})."
    return f"could not log in to the AnyConnect server {server}: the login was refused ({why})."


def logout(server: str, session: dict) -> None:
    """The run's session logged out on the server, so its cookie stops working (AC-16): the
    logout openconnect sends (GET /+CSCOE+/logout.html with the cookie), verifying the server's
    certificate against this machine's trust store, as the login did. Never fails: what goes wrong
    is warned of, naming the server."""
    url = urllib.parse.urlsplit(session["CONNECT_URL"])
    context = ssl.create_default_context()
    connection = None
    try:
        connection = http.client.HTTPSConnection(url.hostname, url.port or 443, context=context, timeout=LOGOUT_TIMEOUT)
        connection.request("GET", "/+CSCOE+/logout.html", headers={
            "Cookie": f"webvpn={webvpn(session['COOKIE'])}", "User-Agent": "Open AnyConnect VPN Agent", "X-Transcend-Version": "1"})
        answer = connection.getresponse()
        answer.read()
        if answer.status >= 400:
            raise OSError(f"HTTP {answer.status} {answer.reason}")
    except (OSError, http.client.HTTPException, ValueError) as e:
        warn(f"could not log out the session at {server} ({e or type(e).__name__}); its cookie works until the "
             "server ends the session.")
        return
    finally:
        if connection is not None:
            connection.close()
    print(f"🔒 AnyConnect: logged out of {server}", flush=True)
