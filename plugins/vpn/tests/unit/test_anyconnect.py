"""plugins/vpn's AnyConnect service: its settings, the host's login through openconnect and the logout
(anyconnect.py); openconnect's script (anyconnect-script.sh: the split routes and split DNS), the root
stage (anyconnect-root.sh) and the briefing."""
import json
import re
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO, load, stage

ac = load("plugins/vpn/anyconnect.py")
fake = load("plugins/vpn/tests/acceptance/fake_anyconnect.py")


class Run:
    def __init__(self, env):
        self.env, self.spec, self.exits, self.credentials = env, [], [], {}

    def pass_value(self, name, value):
        self.spec.append(f"env:{name}={value}")

    def on_exit(self, fn):
        self.exits.append(fn)

    def put_credential(self, name, data):
        self.credentials[name] = data


CONTAINER_PATHS = re.compile(r"(?<![\w.$}/-])/(run|var|etc)(?=/|\b)")


def relocated(name: str, root) -> str:
    """The plugin's file `name` with its container paths (/run, /var, /etc) under `root`."""
    return CONTAINER_PATHS.sub(lambda m: f"{root}/{m.group(1)}", (REPO / "plugins/vpn" / name).read_text())


ENTRY = {"type": "anyconnect-password", "username": "alice", "password": "s3cret"}


def openconnect(sb, out="", err="", code=0):
    """`openconnect` on sb's PATH: keeps its argv and stdin, says `out` and `err`, exits `code`."""
    (sb.tmp / "oc.out").write_text(out)
    (sb.tmp / "oc.err").write_text(err)
    sb.stub("openconnect", f"""printf '%s\\n' "$@" >"{sb.tmp}/oc.argv"
cat >"{sb.tmp}/oc.stdin"
cat "{sb.tmp}/oc.out"
cat "{sb.tmp}/oc.err" >&2
exit {code}
""")


LOGGED_IN = ("COOKIE='c00kie-1'\nHOST='10.0.0.1'\nCONNECT_URL='https://vpn.example/'\n"
             "FINGERPRINT='pin-sha256:AbC+/='\nRESOLVE='vpn.example:10.0.0.1'\n")


def checked(sb, **service):
    return ac.check(Run(dict(sb.env)), {"server": "vpn.example", **service}, "thm", ENTRY)


# --- the settings ----------------------------------------------------------------------------

@pytest.mark.parametrize("server", ["vpn.thm.de", "vpn.example:8443", "localhost", "10.1.2.3:443", "https://vpn.example",
                                    "https://vpn.example:8443/", "https://vpn.example/group-a"])
def test_AC_02_a_host_name_with_a_port_or_an_https_url_is_taken(server):
    assert ac.check_server(server) == server


@pytest.mark.parametrize("server", ["", None, 443, ["vpn.example"], "http://vpn.example", "vpn example", "-u x",
                                    "--servercert=x", "vpn.example:0", "vpn.example:65536", "vpn.example:port",
                                    "user@vpn.example", "vpn.example/path", "https://u:p@vpn.example", "https://vpn.example:99999",
                                    "https://vpn.example/?a=b", "https://-x.example", "https://vpn.example/a b"])
def test_AC_02_anything_else_is_refused_naming_the_setting(server):
    with pytest.raises(ValueError, match="the server of the anyconnect service of .* must be a host name"):
        ac.check_server(server)


@pytest.mark.parametrize("route, net", [("10.99.0.0/16", "10.99.0.0/16"), ("10.99.1.2/16", "10.99.0.0/16"),
                                        ("fd00:99::/64", "fd00:99::/64")])
def test_AC_12_a_route_is_a_network_in_cidr_notation(route, net):
    assert ac.check_route(route) == net


@pytest.mark.parametrize("route", ["10.0.0.0/33", "10.0.0.0", "x/8", "0.0.0.0/0", "::/0", 17, None])
def test_AC_12_a_route_that_is_no_network_or_a_default_route_is_refused_naming_it(route):
    with pytest.raises(ValueError, match=f"the routes of .* hold {re.escape(json.dumps(route))}, which is no"):
        ac.check_route(route)


@pytest.mark.parametrize("domain, taken", [("THM.de", "thm.de"), ("sub.corp.example.", "sub.corp.example"), ("lab", "lab")])
def test_AC_12_a_domain_is_a_domain_name(domain, taken):
    assert ac.check_domain(domain) == taken


@pytest.mark.parametrize("domain", ["has space.example", "-lead.example", "a..example", "https://corp.example",
                                    "corp.example/x", "*.corp.example", "", 7])
def test_AC_12_a_domain_that_is_no_domain_name_is_refused_naming_it(domain):
    with pytest.raises(ValueError, match=f"the domains of .* hold {re.escape(json.dumps(domain))}, which is no domain name"):
        ac.check_domain(domain)


def test_check_takes_the_settings_each_once(sb):
    openconnect(sb)
    got = checked(sb, routes=["10.1.0.0/16", "10.1.0.0/16"], domains=["Corp.example", "corp.example"])
    assert (got["routes"], got["domains"], got["exe"]) == (["10.1.0.0/16"], ["corp.example"], str(sb.bin / "openconnect"))


@pytest.mark.parametrize("key, value", [("routes", "10.0.0.0/8"), ("domains", {"a": 1})])
def test_check_refuses_routes_or_domains_that_are_no_list(sb, key, value):
    with pytest.raises(ValueError, match=f"the {key} of .* must be a list"):
        checked(sb, **{key: value})


@pytest.mark.parametrize("field, value", [("username", ""), ("password", None), ("password", "a\nb")])
def test_check_refuses_an_entry_without_username_or_password(sb, field, value):
    with pytest.raises(ValueError, match=f"auth 'thm' lacks a {field}"):
        ac.check(Run(dict(sb.env)), {"server": "vpn.example"}, "thm", {**ENTRY, field: value})


def test_AC_17_no_openconnect_on_the_runs_path_or_this_processs_is_refused_naming_it(sb, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(ValueError, match="needs openconnect"):
        ac.check(Run({**sb.env, "PATH": str(tmp_path)}), {"server": "vpn.example"}, "thm", ENTRY)


# --- the login -------------------------------------------------------------------------------

def test_AC_03_AC_05_the_login_sends_the_password_on_stdin_alone_and_gives_the_session(sb):
    openconnect(sb, out=LOGGED_IN)
    session = ac.login(checked(sb))
    assert session == {"COOKIE": "c00kie-1", "HOST": "10.0.0.1", "CONNECT_URL": "https://vpn.example/",
                       "FINGERPRINT": "pin-sha256:AbC+/=", "RESOLVE": "vpn.example:10.0.0.1"}
    argv = (sb.tmp / "oc.argv").read_text().splitlines()
    assert argv == ["--protocol=anyconnect", "--authenticate", "--non-inter", "--passwd-on-stdin", "--user=alice",
                    "--", "vpn.example"]
    assert (sb.tmp / "oc.stdin").read_text() == "s3cret\n"


# What openconnect 9.x built with HPKE (Debian's and Ubuntu's are) prints on --authenticate (main.c):
# each value in single quotes, unescaped, RESOLVE= without a newline where the server gave no unique
# host name, and a cookie that is a list of cookies (auth.c: "openconnect_strapkey=<base64 DER>;
# webvpn=<session>"), which --cookie-on-stdin splits again (http.c: internal_split_cookies).
STRAP_COOKIE = "openconnect_strapkey=MHcCAQEEIBx+/k9Q==; webvpn=3E1A2B@12288@C0FE@A1B2C3D4E5F6"
HPKE_LOGGED_IN = (f"COOKIE='{STRAP_COOKIE}'\nHOST='10.0.0.1'\nCONNECT_URL='https://vpn.example/'\n"
                  "FINGERPRINT='pin-sha256:AbC+/='\nRESOLVE=")


def test_AC_03_AC_08_the_login_takes_the_cookie_list_openconnect_with_hpke_prints(sb):
    openconnect(sb, out=HPKE_LOGGED_IN)
    session = ac.login(checked(sb))
    assert session["COOKIE"] == STRAP_COOKIE and session["FINGERPRINT"] == "pin-sha256:AbC+/="
    run = Run(dict(sb.env))
    ac.start(run, checked(sb))
    assert run.credentials["anyconnect-session"].splitlines()[0] == f"COOKIE={STRAP_COOKIE}"


@pytest.mark.parametrize("out, missing", [
    ("CONNECT_URL='https://vpn.example/'\nFINGERPRINT='pin-sha256:x'\n", "cookie"),
    ("COOKIE='a b'\nFINGERPRINT='pin-sha256:x'\n", "cookie"),
    ("COOKIE='c'\n", "fingerprint"),
    ("COOKIE='c'\nFINGERPRINT='x;rm'\n", "fingerprint"),
])
def test_a_login_without_what_the_container_needs_is_refused(sb, out, missing):
    openconnect(sb, out=out)
    with pytest.raises(ValueError, match=f"gave no {missing}"):
        ac.login(checked(sb))


@pytest.mark.parametrize("out, why", [
    ("CONNECT_URL='https://vpn.example/'\nFINGERPRINT='pin-sha256:x'\n",
     "it printed no COOKIE line (it printed CONNECT_URL, FINGERPRINT)"),
    ("COOKIE='s3cr3t-c00kie x'\nFINGERPRINT='pin-sha256:x'\n",
     "its COOKIE line is not in a form the sandbox takes (it printed COOKIE, FINGERPRINT)"),
    ("COOKIE='s3cr3t-c00kie'x'\nFINGERPRINT='pin-sha256:x'\n",
     "its COOKIE line is not in a form the sandbox takes (it printed COOKIE, FINGERPRINT)"),
    ("COOKIE='a;b'\nFINGERPRINT='pin-sha256:x'\n", "its COOKIE line is not in a form"),
    ("COOKIE='a;  b'\nFINGERPRINT='pin-sha256:x'\n", "its COOKIE line is not in a form"),
    ("Got CONNECT response\n", "it printed no COOKIE line (it printed no KEY=value line)"),
])
def test_a_refused_login_output_says_what_openconnect_printed_but_no_value(sb, out, why):
    openconnect(sb, out=out)
    with pytest.raises(ValueError, match=re.escape(why)) as e:
        ac.login(checked(sb))
    assert "s3cr3t-c00kie" not in str(e.value) and "pin-sha256:x" not in str(e.value)


def test_a_login_without_a_connect_url_connects_to_the_server_given(sb):
    openconnect(sb, out="COOKIE='c'\nFINGERPRINT='sha1:ab12'\n")
    assert ac.login(checked(sb))["CONNECT_URL"] == "https://vpn.example/"


@pytest.mark.parametrize("err, said", [
    ("Server certificate verify failed: signer not found\nCertificate from VPN server failed verification.",
     "does not trust its certificate"),
    ("Login failed.\nUser input required in non-interactive mode", "refused the username or password"),
    ("Please enter your one-time password.\nCode:\nUser input required in non-interactive mode",
     "asks for more than the username and password .* An AnyConnect service logs in with a username and password alone"),
    ("Server requested SSL client certificate; none was configured", "asks for more than the username and password"),
    ("Failed to connect to vpn.example:443: Connection refused\nFailed to open HTTPS connection to vpn.example",
     "could not reach the AnyConnect server vpn.example"),
    ("Unexpected 500 result from server", "the login was refused \\(Unexpected 500"),
    ("", "the login was refused \\(openconnect exited with 1\\)"),
])
def test_AC_06_AC_07_a_failed_login_says_what_failed_naming_the_server(sb, err, said):
    openconnect(sb, err=err, code=1)
    with pytest.raises(ValueError, match=said) as e:
        ac.login(checked(sb))
    assert "vpn.example" in str(e.value) and "s3cret" not in str(e.value)


def test_AC_08_start_hands_the_container_the_session_in_a_file_and_the_settings_in_variables(sb):
    openconnect(sb, out=LOGGED_IN)
    run = Run(dict(sb.env))
    ac.start(run, checked(sb, routes=["10.1.0.0/16"], domains=["corp.example", "thm.de"]))
    session = run.credentials["anyconnect-session"]  # put with the credentials service (CRED-02)
    assert session == ("COOKIE=c00kie-1\nCONNECT_URL=https://vpn.example/\nFINGERPRINT=pin-sha256:AbC+/=\n"
                       "RESOLVE=vpn.example:10.0.0.1\n")
    assert run.spec == ["env:VPN_AC_SERVER=vpn.example", "env:VPN_AC_ROUTES=10.1.0.0/16",
                        "env:VPN_AC_DOMAINS=corp.example thm.de"]
    assert len(run.exits) == 1 and "alice" not in "".join(run.spec) + session


# --- the logout ------------------------------------------------------------------------------

@pytest.fixture
def server(monkeypatch):
    """The stand-in server, its CA in this process's trust store (SSL_CERT_FILE)."""
    monkeypatch.setenv("SSL_CERT_FILE", fake.CA)
    s = fake.AnyConnect()
    yield s
    s.shutdown()
    s.server_close()


def session_at(server) -> dict:
    cookie = "COOKIE-unit"
    server.sessions[cookie] = {"user": fake.USER, "alive": True}
    return {"COOKIE": cookie, "CONNECT_URL": f"{server.url}/"}


def test_AC_16_the_logout_ends_the_session_on_the_server(server, capsys):
    session = session_at(server)
    ac.logout(server.host, session)
    assert server.logouts == [session["COOKIE"]] and not server.alive(session["COOKIE"])
    assert "logged out of" in capsys.readouterr().out


def test_AC_16_the_logout_sends_the_webvpn_cookie_of_a_cookie_list(server, capsys):
    session = session_at(server)
    session["COOKIE"] = f"openconnect_strapkey=MHcCAQEEIBx+/k9Q==; webvpn={session['COOKIE']}"
    ac.logout(server.host, session)
    assert server.logouts == ["COOKIE-unit"] and not server.alive("COOKIE-unit")
    assert "logged out of" in capsys.readouterr().out


def test_AC_16_a_refused_logout_is_warned_naming_the_server(server, capsys):
    server.fail_logout = 500
    ac.logout(server.host, session_at(server))
    err = capsys.readouterr().err
    assert f"could not log out the session at {server.host} (HTTP 500" in err and "COOKIE-unit" not in err


def test_AC_16_a_server_not_trusted_or_gone_is_warned(server, capsys, tmp_path, monkeypatch):
    session = session_at(server)
    (tmp_path / "none.pem").write_text("")
    monkeypatch.setenv("SSL_CERT_FILE", str(tmp_path / "none.pem"))  # its CA unknown here
    ac.logout(server.host, session)
    assert "could not log out the session" in capsys.readouterr().err and server.alive(session["COOKIE"])
    monkeypatch.setenv("SSL_CERT_FILE", fake.CA)
    server.shutdown()
    server.server_close()
    ac.logout(server.host, session)
    assert "could not log out the session" in capsys.readouterr().err


# --- openconnect's script --------------------------------------------------------------------

IP = """printf '%s\\n' "$*" >>"{log}"
case "$*" in *"route get"*) echo "$4 via 172.17.0.1 dev eth0 src 172.17.0.2" ;; esac
exit 0
"""


@pytest.fixture
def script(sb, tmp_path):
    """anyconnect-script.sh run with `reason` and openconnect's variables, its /run, /etc in a root
    of the test's own (resolv.conf naming 127.0.0.11), `ip` and `dnsmasq` recording: (the root,
    the ip calls, the dnsmasq calls)."""
    root = tmp_path / "root"
    (root / "etc").mkdir(parents=True)
    (root / "run").mkdir()
    (root / "etc/resolv.conf").write_text("nameserver 127.0.0.11\noptions ndots:0\n")
    sb.stub("ip", IP.format(log=root / "ip.log"))
    sb.stub("dnsmasq", f'printf "%s\\n" "$*" >>"{root}/dnsmasq.log"\n')
    copy = root / "anyconnect-script.sh"
    copy.write_text(relocated("container/anyconnect-script.sh", root))

    def run(reason, **env):
        done = subprocess.run(["sh", str(copy)], env=sb._env({"reason": reason, "TUNDEV": "tun0", **env}),
                              capture_output=True, text=True, timeout=30)
        assert done.returncode == 0, done.stderr
        read = lambda name: (root / name).read_text().splitlines() if (root / name).exists() else []  # noqa: E731
        return root, read("ip.log"), read("dnsmasq.log")
    return run


PUSHED = {"INTERNAL_IP4_ADDRESS": "192.168.200.7", "INTERNAL_IP4_MTU": "1399", "VPNGATEWAY": "203.0.113.9",
          "CISCO_SPLIT_INC": "3", "CISCO_SPLIT_INC_0_ADDR": "10.20.0.0", "CISCO_SPLIT_INC_0_MASKLEN": "16",
          "CISCO_SPLIT_INC_1_ADDR": "0.0.0.0", "CISCO_SPLIT_INC_1_MASKLEN": "0",
          "CISCO_SPLIT_INC_2_ADDR": "10.20.0.0;reboot", "CISCO_SPLIT_INC_2_MASKLEN": "16",
          "CISCO_IPV6_SPLIT_INC": "1", "CISCO_IPV6_SPLIT_INC_0_ADDR": "fd00:20::", "CISCO_IPV6_SPLIT_INC_0_MASKLEN": "48",
          "INTERNAL_IP4_DNS": "10.20.0.53 not-an-ip", "CISCO_SPLIT_DNS": "Lab.example,bad domain,*.x",
          "VPN_AC_ROUTES": "10.99.0.0/16 10.20.0.0/16", "VPN_AC_DOMAINS": "corp.example"}


def test_AC_10_AC_11_connect_routes_the_split_networks_and_resolves_the_split_domains(script):
    root, ip, dnsmasq = script("connect", **PUSHED)
    assert ip == ["link set dev tun0 up mtu 1399", "addr add 192.168.200.7/32 dev tun0", "route get 203.0.113.9",
                  "route replace 203.0.113.9 via 172.17.0.1 dev eth0", "route replace 10.20.0.0/16 dev tun0",
                  "-6 route replace fd00:20::/48 dev tun0", "route replace 10.99.0.0/16 dev tun0"]
    conf = (root / "etc/dnsmasq-vpn.conf").read_text().splitlines()
    assert [line for line in conf if line.startswith("server=")] == [
        "server=127.0.0.11", "server=/lab.example/10.20.0.53", "server=/corp.example/10.20.0.53"]
    assert (root / "etc/resolv.conf").read_text() == "nameserver 127.0.0.1\noptions ndots:0\n"
    assert dnsmasq == [f"--conf-file={root}/etc/dnsmasq-vpn.conf --pid-file={root}/run/vpn/dnsmasq.pid"]
    assert (root / "run/vpn/anyconnect.routed").read_text().split() == ["10.20.0.0/16", "fd00:20::/48", "10.99.0.0/16"]
    assert (root / "run/vpn/anyconnect.domains").read_text().split() == ["lab.example", "corp.example"]


def test_AC_13_connect_with_nothing_but_a_default_route_routes_nothing_and_says_so(script):
    root, ip, dnsmasq = script("connect", CISCO_SPLIT_INC="1", CISCO_SPLIT_INC_0_ADDR="0.0.0.0",
                               CISCO_SPLIT_INC_0_MASKLEN="0", INTERNAL_IP4_DNS="10.20.0.53", CISCO_SPLIT_DNS="lab.example")
    assert (root / "run/vpn/anyconnect.full-tunnel").exists()
    assert ip == [] and dnsmasq == []
    assert (root / "etc/resolv.conf").read_text().startswith("nameserver 127.0.0.11")


@pytest.mark.parametrize("fails, called", [
    ("link set", ["link set dev tun0 up mtu 1399"]),
    ("addr add", ["link set dev tun0 up mtu 1399", "addr add 192.168.200.7/32 dev tun0"]),
])
def test_AC_14_connect_that_cannot_bring_the_tunnel_up_routes_nothing_and_says_so(script, sb, fails, called):
    log = sb.tmp / "ip.log"
    sb.stub("ip", f'printf "%s\\n" "$*" >>"{log}"\ncase "$*" in "{fails}"*) exit 2 ;; esac\n')
    root, ip, dnsmasq = script("connect", **PUSHED)
    assert (root / "run/vpn/anyconnect.failed").exists() and not (root / "run/vpn/anyconnect.routed").exists()
    assert ip == [] and log.read_text().splitlines() == called and dnsmasq == []


def test_AC_15_connect_says_it_is_done_only_once_the_split_dns_is_set_up(script, sb, tmp_path):
    """The root stage reads anyconnect.domains as soon as anyconnect.routed is there (#449)."""
    routed = tmp_path / "root/run/vpn/anyconnect.routed"
    seen = sb.tmp / "dnsmasq.seen"
    sb.stub("dnsmasq", f'[ -e "{routed}" ] && echo routed-already >>"{seen}"; echo called >>"{seen}"\n')
    root, _, _ = script("connect", **PUSHED)
    assert seen.read_text() == "called\n" and routed.exists()


def test_connect_without_dns_servers_leaves_resolv_conf(script):
    root, _, dnsmasq = script("connect", VPN_AC_ROUTES="10.99.0.0/16", VPN_AC_DOMAINS="corp.example")
    assert dnsmasq == [] and not (root / "etc/dnsmasq-vpn.conf").exists()
    assert (root / "etc/resolv.conf").read_text().startswith("nameserver 127.0.0.11")


def test_disconnect_puts_dns_and_the_gateways_route_back(script):
    root, _, _ = script("connect", **PUSHED)
    root, ip, _ = script("disconnect")
    assert (root / "etc/resolv.conf").read_text() == "nameserver 127.0.0.11\noptions ndots:0\n"
    assert not (root / "etc/dnsmasq-vpn.conf").exists()
    assert ip[-1] == "route del 203.0.113.9"


# --- the root stage and the briefing ---------------------------------------------------------

@pytest.fixture
def rooted(sb, tmp_path):
    """anyconnect-root.sh sourced with a session in its /run/credentials and an `openconnect` that
    keeps its argv and stdin and, connecting, leaves what its script would (`routed`, or a full
    tunnel): its Run, what openconnect was asked."""
    root = tmp_path / "root"
    for d in ("run/credentials", "var/log"):
        (root / d).mkdir(parents=True)
    (root / "run/credentials/anyconnect-session").write_text(
        "COOKIE=c00kie-1\nCONNECT_URL=https://vpn.example/\nFINGERPRINT=pin-sha256:AbC=\nRESOLVE=vpn.example:10.0.0.1\n")
    copy = root / "anyconnect-root.sh"
    copy.write_text(relocated("container/anyconnect-root.sh", root))

    def run(code=0, routed="10.20.0.0/16\n", full=False, background_first=False, leaves=None, wait=None):
        state = root / "run/vpn"
        write = f'printf "%s" "{routed}" >"{state}/anyconnect.routed"' if not full else f': >"{state}/anyconnect.full-tunnel"'
        if leaves is not None:
            write = leaves.format(state=state)
        if background_first:
            # openconnect 9.x: --background exits 0 once the session is up, and only then does the
            # process left behind create tun0 and run the script with reason=connect.
            sb.stub("openconnect", f"""printf '%s\\n' "$@" >"{root}/oc.argv"
cat >"{root}/oc.stdin"
[ {code} = 0 ] || exit {code}
sh -c 'sleep 1; {write}; exec sleep 10' </dev/null >/dev/null 2>&1 &
echo $! >"{state}/anyconnect.pid"
""")
        else:
            sb.stub("openconnect", f"""printf '%s\\n' "$@" >"{root}/oc.argv"
cat >"{root}/oc.stdin"
[ {code} = 0 ] || exit {code}
{write}
sleep 10 &
echo $! >"{state}/anyconnect.pid"
""")
        if wait is not None:
            copy.write_text(relocated("container/anyconnect-root.sh", root).replace("seq 1 150", f"seq 1 {wait}"))
        done = sb.sh(f". {copy}\necho CONNECTED=$VPN_AC_CONNECTED ROUTED=$VPN_AC_ROUTED", PLUGIN_DIR="/opt/plugins/vpn",
                     VPN_AC_SERVER="vpn.example")
        argv = (root / "oc.argv").read_text().splitlines() if (root / "oc.argv").exists() else None
        return done, argv, (root / "oc.stdin").read_text() if (root / "oc.stdin").exists() else None
    return run


def test_AC_01_AC_09_the_root_stage_connects_on_the_cookie_to_the_pinned_server(rooted):
    done, argv, stdin = rooted()
    done.ok()
    assert stdin == "c00kie-1\n" and not any("c00kie" in a for a in argv)
    assert argv == ["--protocol=anyconnect", "--non-inter", "--cookie-on-stdin", "--servercert", "pin-sha256:AbC=",
                    "--resolve", "vpn.example:10.0.0.1", "--script", "/bin/sh /opt/plugins/vpn/container/anyconnect-script.sh",
                    "--pid-file", argv[argv.index("--pid-file") + 1], "--background", "--", "https://vpn.example/"]
    assert "CONNECTED=1 ROUTED=10.20.0.0/16" in done.out


def test_AC_14_a_failed_connection_goes_on(rooted):
    done, _, _ = rooted(code=1)
    done.ok()
    assert "CONNECTED=0 ROUTED=" in done.out and "⚠️  vpn: AnyConnect could not connect to vpn.example" in done.err


def test_AC_10_AC_15_the_root_stage_waits_for_the_script_openconnect_runs_once_in_the_background(rooted):
    """#449: openconnect 9.x goes to the background (exit 0) before it runs the script with
    reason=connect, so the routes it takes are only known once the script has run."""
    done, _, _ = rooted(background_first=True)
    done.ok()
    assert "CONNECTED=1 ROUTED=10.20.0.0/16" in done.out


@pytest.mark.parametrize("leaves", [
    ": >{state}/anyconnect.failed",  # the script could not bring the tunnel up
    "exit 1",  # openconnect gone without the script having configured anything
    ": >{state}/anyconnect.routed",  # nothing routed
], ids=["failed", "gone", "nothing-routed"])
def test_AC_14_a_tunnel_the_script_did_not_configure_is_no_connection(rooted, leaves):
    """#449: openconnect exits 0 whatever its script does; connected means routed through tun0."""
    done, _, _ = rooted(background_first=True, leaves=leaves)
    done.ok()
    assert "CONNECTED=0 ROUTED=" in done.out and "⚠️  vpn: AnyConnect could not connect to vpn.example" in done.err


def test_AC_14_a_script_that_never_says_how_it_went_is_no_connection_and_openconnect_is_stopped(rooted, tmp_path):
    done, _, _ = rooted(background_first=True, leaves="exec sleep 10", wait=10)
    done.ok()
    assert "CONNECTED=0 ROUTED=" in done.out and "⚠️  vpn: AnyConnect could not connect to vpn.example" in done.err
    pid = int((tmp_path / "root/run/vpn/anyconnect.pid").read_text())
    stat = Path(f"/proc/{pid}/stat")
    assert not stat.exists() or stat.read_text().rsplit(")", 1)[1].split()[0] == "Z"  # gone, or a zombie no one reaps


def test_AC_13_a_full_tunnel_disconnects_and_stops_the_boot(rooted):
    done, _, _ = rooted(full=True)
    assert done.code == 1 and "CONNECTED" not in done.out
    assert "pushes a full tunnel" in done.err and "routes" in done.err


@pytest.mark.parametrize("env, said", [
    ({"VPN_AC_CONNECTED": "1", "VPN_AC_ROUTED": "10.20.0.0/16 10.99.0.0/16", "VPN_AC_ROUTED_DOMAINS": "lab.example"},
     "connected to the AnyConnect VPN at vpn.example. Routed through it: the networks 10.20.0.0/16, 10.99.0.0/16; "
     "and the names in the domains lab.example (with their subdomains), resolved through its DNS servers. "
     "All other traffic"),
    ({"VPN_AC_CONNECTED": "1", "VPN_AC_ROUTED": "10.20.0.0/16"},
     "Routed through it: the networks 10.20.0.0/16. All other traffic"),
    ({"VPN_AC_CONNECTED": "0", "VPN_AC_ROUTES": "10.99.0.0/16", "VPN_AC_DOMAINS": "corp.example"},
     "failed to connect to the AnyConnect VPN at vpn.example, so what it would route is NOT reachable: the networks "
     "10.99.0.0/16 and the domains corp.example"),
])
def test_AC_14_AC_15_the_briefing(sb, env, said):
    assert said in stage(sb, "vpn", VPN_SERVICES="anyconnect", VPN_AC_SERVER="vpn.example", **env).prompt


def test_the_root_stage_runs_each_service_listed(sb, tmp_path):
    plugin = tmp_path / "vpn"
    plugin.mkdir()
    (plugin / "container").mkdir()
    (plugin / "root-init.sh").write_text((REPO / "plugins/vpn/root-init.sh").read_text())
    for kind in ("netbird", "anyconnect"):
        (plugin / f"container/{kind}-root.sh").write_text(f"echo ran {kind}\n")
    done = sb.sh(f". {plugin}/root-init.sh", PLUGIN_DIR=plugin, VPN_SERVICES="anyconnect netbird").ok()
    assert done.out == "ran anyconnect\nran netbird\n"


def test_the_script_runs_read_only_as_the_image_ships_it(rooted, tmp_path):
    """openconnect runs its --script with `/bin/sh -c`; in the image the script is mode 444 (only a
    plugin's bin/ is executable), so what the root stage passes must run it all the same."""
    _, argv, _ = rooted()
    plugin = tmp_path / "plugin"
    (plugin / "container").mkdir(parents=True)
    copy = plugin / "container/anyconnect-script.sh"
    copy.write_text("echo ran\n")
    copy.chmod(0o444)
    command = argv[argv.index("--script") + 1].replace("/opt/plugins/vpn", str(plugin))
    done = subprocess.run(["/bin/sh", "-c", command], capture_output=True, text=True, timeout=30)
    assert (done.returncode, done.stdout) == (0, "ran\n"), done.stderr
