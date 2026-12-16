"""Acceptance tests of REQUIREMENTS.md's Plugins › vpn › AnyConnect (AC-01..AC-17) and SECURITY.md's
Plugins › vpn (SEC-79, SEC-80): an AnyConnect service of `.plugins["vpn"].services`.

The host stage (the vpn plugin's plugin.py) logs in through `openconnect` on the host's PATH, a stand-in
(fake_openconnect.py) for a stand-in server (fake_anyconnect.py: TLS on localhost, its certificate
signed by a CA the host trusts by SSL_CERT_FILE, unless a test says otherwise); what it hands the
sandbox; its exit hooks as the run ends, fails or is interrupted. Then the container's stages
(root-init.sh, agent-init.sh) as the boot sources them, after that host stage, with the stand-in
`openconnect` connecting on the cookie handed over and running its script (with openconnect's
variables), and a recording `ip`: the routes the tunnel gets are the `ip route` calls on its device
(AC-10); the names resolved through the server's DNS are the dnsmasq-style `server=/<domain>/<ip>` lines
the stage leaves under /etc, resolv.conf keeping the container's own resolver for the rest (AC-11).

The host stage needs /dev/net/tun (VPN-06): its tests run where the host has it (CI's runners)."""
import ipaddress
import os
import signal

import pytest
from support.harness import REPO

needs_tun = pytest.mark.skipif(not os.path.exists("/dev/net/tun"), reason="no /dev/net/tun on this host (VPN-06)")
pytestmark = needs_tun


def logged_in(ac) -> list:
    """The cookies of the sessions the server handed out."""
    return list(ac.sessions)


def nets(*cidrs) -> set:
    return {str(ipaddress.ip_network(c, strict=False)) for c in cidrs}


# --- AC-01 -----------------------------------------------------------------------------------------

def test_AC_01_the_container_connects_to_the_server_on_the_session_of_the_hosts_login(sb, ac, ac_pass, services,
                                                                                   make_anyconnect, hosted, booted):
    """AC-01: the container's openconnect connects to the service's server, with the AnyConnect
    protocol (CONNECT /CSCOSSLC/tunnel), on the cookie of the session the host logged in to; no second
    login."""
    ac_pass()
    services(make_anyconnect(ac))
    stage = hosted("vpn")
    assert len(logged_in(ac)) == 1, ac.logins
    boot = booted(stage)
    boot.run.ok()
    assert ac.connects == logged_in(ac), (ac.connects, boot.run.out, boot.run.err)
    assert len(ac.logins) == 1, "the container logged in again"


# --- AC-02 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("server", ["", "http://vpn.example", "ftp://vpn.example", "vpn example", "-u attacker",
                                    "vpn.example:port", "vpn.example:99999", "user@vpn.example", "vpn.example/path",
                                    "--servercert=x", 443, ["vpn.example"]],
                         ids=["empty", "http", "ftp", "a blank", "an option", "a named port", "a port too big",
                              "a user", "a path without https", "an option with =", "a number", "a list"])
def test_AC_02_a_server_that_is_no_host_name_or_https_url_stops_the_run_naming_the_setting(sb, ac, ac_pass, services,
                                                                                         make_anyconnect, server):
    """AC-02: the AnyConnect service's `server` is not a host name (optionally with a :port) nor an
    https:// URL: the run stops, the error naming the AnyConnect service's server, before any login."""
    ac_pass()
    services(make_anyconnect(ac, server=server))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "server" in run.err and "anyconnect" in run.err.lower(), run.err
    assert not ac.calls() and not ac.logins


@pytest.mark.parametrize("form", ["{host}", "{url}", "{url}/"], ids=["host:port", "https URL", "https URL with a path"])
def test_AC_02_a_host_name_with_a_port_or_an_https_url_is_logged_in_to(sb, ac, ac_pass, services, make_anyconnect, form):
    """AC-02 (its other side): localhost:<port>, https://localhost:<port>[/]: the host logs in there."""
    ac_pass()
    services(make_anyconnect(ac, server=form.format(host=ac.host, url=ac.url)))
    sb.plugin("vpn").ok()
    assert ac.logins == [(ac.fake.USER, ac.fake.PASSWORD)]


# --- AC-17 -----------------------------------------------------------------------------------------

def test_AC_17_with_no_openconnect_on_the_host_the_run_stops_naming_it(sb, ac, ac_pass, services, make_anyconnect,
                                                                      monkeypatch):
    """AC-17: the host has no `openconnect` (on the run's PATH or this process's): the run stops, the
    error naming openconnect."""
    (sb.bin / "openconnect").unlink()

    def without(path):
        return ":".join(d for d in path.split(":") if d and not os.path.exists(os.path.join(d, "openconnect")))
    sb.env["PATH"] = without(sb.env["PATH"])
    monkeypatch.setenv("PATH", without(os.environ["PATH"]))
    ac_pass()
    services(make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert "openconnect" in run.err, run.err
    assert not ac.logins


# --- AC-03, AC-05 ----------------------------------------------------------------------------------

def test_AC_03_the_host_logs_in_with_the_username_and_password_before_the_container_starts(sb, ac, ac_pass, services,
                                                                                        make_anyconnect):
    """AC-03: by the time the container would start (the host stage done), the host has logged in to
    the server with the anyconnect-password's username and password, and holds a session."""
    ac_pass()
    services(make_anyconnect(ac))
    seen = {}
    sb.plugin("vpn", during=lambda stage: seen.update(logins=list(ac.logins), sessions=dict(ac.sessions))).ok()
    assert seen["logins"] == [(ac.fake.USER, ac.fake.PASSWORD)], seen
    assert len(seen["sessions"]) == 1, seen


def test_AC_03_AC_07_a_server_certificate_the_host_does_not_trust_stops_the_run_unsent(sb, ac, ac_pass, services,
                                                                                    make_anyconnect, monkeypatch):
    """AC-03, AC-07: the server's certificate is not signed by a CA of the host's trust store (here: an
    empty one): no username or password reaches the server, and the run stops naming the server and
    the certificate."""
    empty = sb.tmp / "no-cas.pem"
    empty.write_text("")
    sb.env["SSL_CERT_FILE"] = str(empty)
    monkeypatch.setenv("SSL_CERT_FILE", str(empty))
    ac_pass()
    services(make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert ac.calls(), "openconnect was never asked to log in"
    assert not ac.logins, "the login went to a server the host does not trust"
    assert ac.host in run.err and "certificate" in run.err.lower(), run.err


def test_AC_05_the_password_is_on_no_command_line_and_goes_to_the_server(sb, ac, ac_pass, services, make_anyconnect):
    """AC-05: the password reaches the server, and no openconnect the host runs has it on its command
    line (it goes on stdin)."""
    ac_pass()
    services(make_anyconnect(ac))
    run = sb.plugin("vpn").ok()
    assert ac.calls(), "openconnect was never run"
    assert not [argv for argv in ac.calls() if any(ac.fake.PASSWORD in a for a in argv)], ac.calls()
    assert ac.logins == [(ac.fake.USER, ac.fake.PASSWORD)]
    assert ac.fake.PASSWORD not in run.out + run.err


# --- AC-04, AC-08, SEC-79 --------------------------------------------------------------------------

def handed_files(stage) -> dict:
    """Every file the sandbox is handed by a mount of the stage's spec: {path: text}."""
    from pathlib import Path
    out = {}
    for e in stage.spec.entries:
        if not e.startswith("mount:"):
            continue
        source = Path(e.split(":", 3)[3])
        files = [source] if source.is_file() else (list(source.rglob("*")) if source.is_dir() else [])
        for f in files:
            if f.is_file():
                try:
                    out[str(f)] = f.read_text(errors="replace")
                except OSError:
                    pass
    return out


def test_AC_04_SEC_09_the_username_and_password_never_enter_the_container(sb, ac, ac_pass, services, make_anyconnect,
                                                                       hosted):
    """AC-04, SEC-09: neither the username nor the password is in what the sandbox is handed: its
    variables, its build args, the files it mounts (/run/credentials among them)."""
    ac_pass()
    services(make_anyconnect(ac))
    stage = hosted("vpn")
    assert logged_in(ac), "the host never logged in"
    handed = "\n".join([*stage.spec.entries, *stage.spec.build, *handed_files(stage).values()])
    assert ac.fake.PASSWORD not in handed
    assert ac.fake.USER not in handed


def test_AC_08_SEC_79_the_container_gets_cookie_host_and_fingerprint_in_a_file_of_its_own_never_a_variable(
        sb, ac, ac_pass, services, make_anyconnect, hosted):
    """AC-08, SEC-79: the session's cookie reaches the container only in a file of its own in
    /run/credentials (mounted read-only), with the server's host and its certificate's fingerprint,
    and in no variable."""
    from support.plugins import credentials_of
    ac_pass()
    services(make_anyconnect(ac))
    stage = hosted("vpn")
    [cookie] = logged_in(ac)
    entries = stage.spec.entries
    assert not [e for e in entries if e.startswith("env:") and cookie in e], "AC-08: the cookie is handed over in a variable"
    files = {n: v for n, v in credentials_of(stage).items() if cookie in v}
    assert len(files) == 1, f"AC-08: no file of /run/credentials holds the cookie: {credentials_of(stage)}"
    [(name, text)] = files.items()
    assert any(e.startswith("mount:ro:/run/credentials:") for e in entries)
    fp = ac.fingerprints["a"]
    assert any(f in text or f in text.lower() for f in (fp["pin-sha256"], fp["sha256"], fp["sha1"])), \
        f"AC-08: {name} holds no fingerprint of the server's certificate: {text!r}"
    assert "localhost" in text or "127.0.0.1" in text, f"AC-08: {name} names no server host: {text!r}"
    others = [n for n, v in credentials_of(stage).items() if n != name and (cookie in v)]
    assert not others


# --- AC-06, AC-07 ----------------------------------------------------------------------------------

@pytest.mark.parametrize("ask", ["otp", "group", "cert"], ids=["a second factor", "a group", "a client certificate"])
def test_AC_06_a_server_asking_for_more_than_username_and_password_stops_the_run(sb, ac, ac_pass, services,
                                                                               make_anyconnect, ask):
    """AC-06: the server asks, during the host's login, for a second factor, a choice of group or a
    client certificate: the run stops, naming the server and saying that an AnyConnect service logs in
    with a username and password alone."""
    ac.ask = ask
    ac_pass()
    services(make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert ac.logins, "the host never tried to log in"
    assert ac.host in run.err, run.err
    assert "username and password" in run.err, run.err


def test_AC_07_a_refused_password_stops_the_run_naming_the_server(sb, ac, ac_pass, services, make_anyconnect):
    """AC-07: the server refuses the username or password: the run stops, naming the server and that
    the login was refused."""
    ac_pass(password="not-the-password")
    services(make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert ac.logins, "the host never tried to log in"
    assert ac.host in run.err, run.err
    assert any(w in run.err.lower() for w in ("password", "login", "refused", "rejected")), run.err


def test_AC_07_a_server_not_reached_stops_the_run_naming_it(sb, ac, ac_pass, services, make_anyconnect):
    """AC-07: the server is not reached (nothing listens at its port): the run stops, naming the server."""
    host = ac.host
    ac.shutdown()
    ac.server_close()
    ac_pass()
    services(make_anyconnect(ac))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert ac.calls(), "openconnect was never asked to log in"
    assert host in run.err, run.err
    assert any(w in run.err.lower() for w in ("reach", "connect")), run.err


# --- AC-09 -----------------------------------------------------------------------------------------

def test_AC_09_the_container_connects_only_to_a_server_with_the_fingerprint_handed_over(sb, ac, ac_pass, services,
                                                                                     make_anyconnect, hosted, booted):
    """AC-09: after the host's login, the server presents another certificate (another key, signed by a
    CA the container would trust): the container does not connect to it."""
    ac_pass()
    services(make_anyconnect(ac))
    stage = hosted("vpn")
    assert logged_in(ac), "the host never logged in"
    ac.use("b")
    boot = booted(stage)
    assert boot.calls(), f"the container never ran openconnect:\n{boot.run.out}\n{boot.run.err}"
    assert not ac.connects, "the container connected to a server whose certificate is not the one handed over"


# --- AC-10 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("pushed, pushed6, routes, expected", [
    (["10.20.0.0/16", "172.30.5.0/24"], [], [], ["10.20.0.0/16", "172.30.5.0/24"]),
    (["10.20.0.0/16"], ["fd00:20::/48"], ["10.99.0.0/16"], ["10.20.0.0/16", "fd00:20::/48", "10.99.0.0/16"]),
    ([], [], ["10.99.0.0/16", "fd00:99::/64"], ["10.99.0.0/16", "fd00:99::/64"]),
    (["0.0.0.0/0", "10.20.0.0/16"], [], ["10.99.0.0/16"], ["10.20.0.0/16", "10.99.0.0/16"]),
], ids=["the server's split-include", "and the service's routes", "a full tunnel pushed, the service's routes",
        "a default route among the split-include"])
def test_AC_10_only_the_split_include_networks_and_the_services_routes_go_through_the_tunnel(
        sb, ac, ac_pass, services, make_anyconnect, hosted, booted, pushed, pushed6, routes, expected):
    """AC-10: through the tunnel are routed exactly the networks the server declares split-include
    (but a default route) and those of the service's `routes`; no default route through it, even where
    the server pushes a full tunnel, and the container's own default route left as it is."""
    ac.split_include, ac.split_include6 = pushed, pushed6
    ac_pass()
    services(make_anyconnect(ac, routes=routes))
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert ac.connects, f"the container never connected:\n{boot.run.out}\n{boot.run.err}"
    assert boot.routes() == nets(*expected), (boot.routes(), boot.ip)
    touched_default = [argv for argv in boot.ip if "route" in argv and ("default" in argv or "0.0.0.0/0" in argv)]
    assert not touched_default, touched_default


# --- AC-11 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("pushed_dns, domains, routes, expected", [
    (["lab.example"], [], [], ["lab.example"]),
    (["lab.example"], ["corp.example"], [], ["lab.example", "corp.example"]),
    ([], ["corp.example"], ["10.99.0.0/16"], ["corp.example"]),
], ids=["the server's split-DNS", "and the service's domains", "no split-DNS pushed, the service's domains"])
def test_AC_11_only_the_split_dns_domains_and_the_services_domains_resolve_through_the_servers_dns(
        sb, ac, ac_pass, services, make_anyconnect, hosted, booted, pushed_dns, domains, routes, expected):
    """AC-11: each domain the server declares split-DNS and each of the service's `domains` (with its
    subdomains) is resolved through the server's DNS servers (server=/<domain>/<ip>); no other domain is,
    and no other name: resolv.conf names none of the server's DNS servers, only the container's own
    resolver or a local forwarder, and no forwarder sends every name to the server's DNS (server=<ip>)."""
    ac.split_dns, ac.dns = pushed_dns, ["10.20.0.53", "10.20.0.54"]
    if not pushed_dns:
        ac.split_include = []
    ac_pass()
    services(make_anyconnect(ac, domains=domains, routes=routes))
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert ac.connects, f"the container never connected:\n{boot.run.out}\n{boot.run.err}"
    dns = boot.dns()
    vpn_dns = set(ac.dns)
    through_vpn = {d for d, servers in dns["per_domain"].items() if servers & vpn_dns}
    assert through_vpn == set(expected), dns
    for d in expected:
        assert dns["per_domain"][d] <= vpn_dns, dns
    assert not set(dns["plain"]) & vpn_dns, dns
    assert not set(dns["nameservers"]) & vpn_dns, dns
    assert dns["nameservers"], "resolv.conf names no nameserver"
    assert all(ns == "127.0.0.11" or ipaddress.ip_address(ns).is_loopback for ns in dns["nameservers"]), dns


# --- AC-12 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("setting, entry", [
    ("routes", "10.0.0.0/33"), ("routes", "not-a-network"), ("routes", "0.0.0.0/0"), ("routes", "::/0"),
    ("routes", "fd00::/129"), ("routes", 17),
    ("domains", "has space.example"), ("domains", "-lead.example"), ("domains", "a..example"),
    ("domains", "https://corp.example"), ("domains", "corp.example/x"), ("domains", 7),
])
def test_AC_12_a_route_or_domain_that_is_not_one_stops_the_run_naming_it_and_the_setting(sb, ac, ac_pass, services,
                                                                                       make_anyconnect, setting, entry):
    """AC-12: an entry of `routes` that is no IPv4 or IPv6 network in CIDR notation or is a default
    route, or of `domains` that is no domain name: the run stops, naming the entry and the setting."""
    ac_pass()
    good = {"routes": ["10.99.0.0/16"], "domains": ["corp.example"]}
    good[setting] = [*good[setting], entry]
    services(make_anyconnect(ac, **good))
    run = sb.plugin("vpn")
    assert run.code != 0
    assert str(entry) in run.err and setting in run.err, run.err


def test_AC_12_networks_in_cidr_notation_and_domain_names_are_taken(sb, ac, ac_pass, services, make_anyconnect):
    """AC-12 (its other side): IPv4 and IPv6 networks, domain names and subdomains: the run goes on."""
    ac_pass()
    services(make_anyconnect(ac, routes=["10.99.0.0/16", "192.168.7.0/24", "fd00:99::/64"],
                             domains=["corp.example", "sub.corp.example", "thm.de"]))
    sb.plugin("vpn").ok()
    assert ac.logins


# --- AC-13 -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("pushed", [[], ["0.0.0.0/0"]], ids=["no split-include", "only a default route"])
def test_AC_13_a_full_tunnel_and_no_routes_disconnects_and_stops_the_run_naming_routes(sb, ac, ac_pass, services,
                                                                                   make_anyconnect, hosted, booted,
                                                                                   pushed):
    """AC-13: the server declares no split-include network but a default route, and the service's
    `routes` is empty: the service is disconnected, having routed nothing through it, and the run
    stops before the agent starts, saying the server pushes a full tunnel and naming routes."""
    ac.split_include, ac.split_include6 = pushed, []
    ac_pass()
    services(make_anyconnect(ac))
    boot = booted(hosted("vpn"))
    said = boot.run.out + boot.run.err
    assert ac.connects, f"the container never connected:\n{said}"
    assert boot.run.code != 0 and "BOOT-GOES-ON" not in boot.run.out, said
    assert "full tunnel" in said and "routes" in said, said
    assert not boot.routes(), boot.ip
    added = [argv for argv in boot.ip if "route" in argv and any(v in argv for v in ("add", "replace", "append"))]
    assert not added, added
    assert not boot.alive(), "openconnect is still connected"


# --- AC-14, AC-15 ----------------------------------------------------------------------------------

def test_AC_14_a_failed_connection_goes_on_without_the_service_and_briefs_the_agent(sb, ac, ac_pass, services,
                                                                                 make_anyconnect, hosted, booted):
    """AC-14: the container fails to connect on the host's session (the server ended it meanwhile): the
    boot goes on, and the agent is briefed that the networks and domains it would route are not
    reachable."""
    ac_pass()
    services(make_anyconnect(ac, routes=["10.99.0.0/16"], domains=["corp.example"]))
    stage = hosted("vpn")
    for session in ac.sessions.values():
        session["alive"] = False
    boot = booted(stage)
    boot.run.ok()
    assert boot.calls(), "the container never ran openconnect"
    assert "BOOT-GOES-ON" in boot.run.out
    brief = boot.run.prompt
    assert "not reachable" in brief.lower(), brief
    assert "10.99.0.0/16" in brief and "corp.example" in brief, brief


def test_AC_15_a_connected_service_briefs_the_agent_on_server_networks_and_domains(sb, ac, ac_pass, services,
                                                                                make_anyconnect, hosted, booted):
    """AC-15: connected: the agent is briefed on the server, the networks and domains routed through the
    VPN, and that all other traffic leaves outside the VPN."""
    ac.split_include, ac.split_dns = ["10.20.0.0/16"], ["lab.example"]
    ac_pass()
    services(make_anyconnect(ac, routes=["10.99.0.0/16"], domains=["corp.example"]))
    boot = booted(hosted("vpn"))
    boot.run.ok()
    assert ac.connects, f"the container never connected:\n{boot.run.out}\n{boot.run.err}"
    brief = boot.run.prompt
    assert "localhost" in brief, brief
    for item in ("10.20.0.0/16", "10.99.0.0/16", "lab.example", "corp.example"):
        assert item in brief, f"{item} not in the briefing: {brief}"
    assert "outside" in brief.lower(), brief
    assert "not reachable" not in brief.lower(), brief


# --- AC-16 -----------------------------------------------------------------------------------------

def test_AC_16_when_the_run_ends_its_session_is_logged_out(sb, ac, ac_pass, services, make_anyconnect):
    """AC-16: the run ends: the server has the session logged out; its cookie works no more."""
    ac_pass()
    services(make_anyconnect(ac))
    sb.plugin("vpn").ok()
    assert logged_in(ac), "the host never logged in"
    assert not [c for c in ac.sessions if ac.alive(c)], ac.sessions


def test_AC_16_when_the_run_fails_its_session_is_logged_out(sb, ac, ac_pass, services, make_anyconnect):
    """AC-16: the run fails after the host stage: the session is logged out all the same."""
    from common.host import Die
    ac_pass()
    services(make_anyconnect(ac))

    def fails(stage):
        raise Die("the container failed")
    assert sb.plugin("vpn", during=fails).code != 0
    assert logged_in(ac), "the host never logged in"
    assert not [c for c in ac.sessions if ac.alive(c)], ac.sessions


@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM, signal.SIGHUP], ids=lambda s: s.name)
def test_AC_16_when_the_run_is_interrupted_its_session_is_logged_out(sb, ac, ac_pass, services, make_anyconnect, sig):
    """AC-16: the run's process gets SIGINT, SIGTERM or SIGHUP (as a run takes them: runs.take_signals):
    the session is logged out before it ends."""
    from interfaces.driver.host import runs
    ac_pass()
    services(make_anyconnect(ac))
    saved = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    try:
        runs.take_signals()
        with pytest.raises((SystemExit, KeyboardInterrupt)):
            sb.plugin("vpn", during=lambda stage: os.kill(os.getpid(), sig))
    finally:
        for s, handler in saved.items():
            signal.signal(s, handler)
    assert logged_in(ac), "the host never logged in"
    assert not [c for c in ac.sessions if ac.alive(c)], ac.sessions


@pytest.mark.parametrize("how", ["refused", "unreachable"])
def test_AC_16_a_failed_logout_is_warned_naming_the_server_and_fails_nothing(sb, ac, ac_pass, services, make_anyconnect,
                                                                           how):
    """AC-16: the logout fails (the server refuses it, or is gone): a warning naming the server, the
    run not failed by it."""
    ac_pass()
    services(make_anyconnect(ac))
    host = ac.host

    def meanwhile(stage):
        if how == "refused":
            ac.fail_logout = 500
        else:
            ac.shutdown()
            ac.server_close()
    run = sb.plugin("vpn", during=meanwhile).ok()
    assert logged_in(ac), "the host never logged in"
    assert host in run.err or "localhost" in run.err, run.err
    assert "logout" in run.err.lower() or "log out" in run.err.lower() or "logged out" in run.err.lower(), run.err


# --- SEC-80 ----------------------------------------------------------------------------------------

def test_SEC_80_the_cookies_reuse_beyond_the_run_and_24_hours_is_documented():
    """SEC-80: the sandbox documents (the vpn plugin's manifest, its README or the repository's
    README) that an AnyConnect service lets the agent reuse its session cookie while the server keeps
    it valid, beyond the run and 24 hours, and to list one only for a VPN the agent may use in the
    user's name."""
    docs = [REPO / "plugins/vpn/plugin.json", *sorted((REPO / "plugins/vpn").glob("*.md")), REPO / "README.md"]
    texts = {str(p.relative_to(REPO)): p.read_text() for p in docs if p.exists()}
    found = [name for name, text in texts.items()
             if "AnyConnect" in text and "cookie" in text and "24 hours" in text and "reuse" in text
             and any(p in text.lower() for p in ("in your name", "in their name", "in the user's name", "on your behalf"))]
    assert found, f"SEC-80: none of {sorted(texts)} documents the AnyConnect cookie's reuse"


# --- AC-08, CRED-02 --------------------------------------------------------------------------------

def test_AC_08_CRED_02_the_session_cookie_is_put_with_the_credentials_service(sb, ac, ac_pass, services,
                                                                            make_anyconnect, hosted):
    """AC-08, CRED-02: the session's file is put with the credentials service: the /run/credentials
    mounted read-only is the run's credentials directory under $HOME/.local/state/claude-sandbox/credentials,
    and the cookie's file there is its owner's alone (mode 0600)."""
    import os
    from pathlib import Path
    ac_pass()
    services(make_anyconnect(ac))
    stage = hosted("vpn")
    [cookie] = logged_in(ac)
    root = (Path(os.environ["HOME"]) / ".local/state/claude-sandbox/credentials").resolve()
    mounts = [Path(e.rsplit(":", 1)[1]) for e in stage.spec.entries if e.startswith("mount:ro:/run/credentials:")]
    assert mounts, f"AC-08: no /run/credentials is mounted read-only: {stage.spec.entries}"
    served = [m for m in mounts if m.resolve().is_relative_to(root)]
    assert served, f"CRED-02: /run/credentials is not the credentials service's directory under {root}: {mounts}"
    files = [f for m in served for f in m.iterdir() if cookie in f.read_text()]
    assert len(files) == 1, f"CRED-02: the credentials service's directory holds no single file of the cookie: {served}"
    assert files[0].stat().st_mode & 0o777 == 0o600, f"CRED-02: {files[0]} is not mode 0600"
