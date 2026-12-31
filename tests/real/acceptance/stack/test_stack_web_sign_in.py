"""The web UI behind the Google sign-in, oauth2-proxy from its own image in a container of its own, as `./install.sh --sign-in HOST` brings it up (step 5.10 of stage 5; REQUIREMENTS.md › Services › The services' containers: STK-02, STK-06, STK-10, STK-30, STK-31, STK-35, STK-36, STK-46, STK-47; › Web UI › Google sign-in: WEB-15 to WEB-17, WEB-19, WEB-20, WEB-120, WEB-276,
WEB-300, WEB-337, WEB-338; › The runs' networks: NET-09, NET-11; SECURITY.md: INST-95, INST-157, SEC-110, SEC-122, SEC-124, SEC-133, WEB-22). On a host of the test's own with a real Docker (web_stack.py), one for the file, with a session that has a demo and VS Code; Google is played there (web_google.py). What install.sh refuses of
the flags: test_web_options_sign_in.py. The image is fetched from its own registry, as Docker Compose fetches it.

It shows what step 5.10 rests on (ARCHITECTURE.md, To be shown first in stage 5): the web UI, WebSockets, a demo by its subdomain and an answer that begins late work through both programs, the demo and VS Code get no cookie of the sign-in's, and nothing gets past it."""
import json
import re
import threading

import pytest


from acceptance import stack_host
from real.acceptance.stack import web_google, web_stack
from acceptance.stack_host import HOME, NAME, UID, Up
from real.acceptance.stack.stack_runs import container, names
from acceptance.stack_stub import DRIVERS
from acceptance.vscode_code import WS as VSCODES_WORD
from real.acceptance.stack.web_stack import DEMO, DEMOS, DRIVER, MARK, SERVER, SIGN_IN, WEB, Answer, addresses, answered, asked, beside, bounded, has, mounts, network, opens, places, published, settled, types, update_command, web_run, without_runs

HOST, PORT, DOMAIN = "box.example.com", 4443, "example.org"
AT = f"{HOST}:{PORT}"
CLIENT = {"OAUTH2_PROXY_CLIENT_ID": "an-id-of-nobodys", "OAUTH2_PROXY_CLIENT_SECRET": "a-secret-of-nobodys", "OAUTH2_PROXY_COOKIE_SECRET": "0123456789abcdef0123456789abcdef"}
PROXIED = {"HTTPS_PROXY": web_google.PROXY, "no_proxy": "of-nobodys.example", "MY_SECRET": "of-nina-alone"}
TLS = (f"{HOME}/tls/box.crt", f"{HOME}/tls/box.key")
FLAGS = ("--sign-in", HOST, "--sign-in-port", str(PORT), "--sign-in-domain", DOMAIN, "--sign-in-flag=--cookie-expire=1h", "--tls-cert", TLS[0], "--tls-key", TLS[1], *(w for n in PROXIED for w in ("--env", n)))
ENV = {**CLIENT, **PROXIED}
MINE = f"nina@{DOMAIN}"
BLOCK, UNBLOCK = "echo 127.0.0.1 quay.io cdn.quay.io cdn01.quay.io cdn02.quay.io cdn03.quay.io >>/etc/hosts", "sed '/quay.io/d' /etc/hosts >/tmp/hosts && cat /tmp/hosts >/etc/hosts"
# What the Docker daemon itself gets from the image's registry, of which it keeps nothing: the answer's status and text. Its resolver keeps /etc/hosts for a while, so neither BLOCK nor UNBLOCK holds for it at once.
LOOKS_UP = """import http.client, socket, sys
c = http.client.HTTPConnection("docker")
c.sock = socket.socket(socket.AF_UNIX)
c.sock.settimeout(100)
c.sock.connect("/var/run/docker.sock")
c.request("GET", f"/distribution/{sys.argv[1]}/json")
r = c.getresponse()
print(r.status, r.read().decode())"""


def certificate(host) -> None:
    """A certificate and its key at TLS, others each time."""
    host.sh(f"""mkdir -p {HOME}/tls && cd {HOME}/tls && openssl req -x509 -newkey rsa:2048 -nodes -keyout box.key -out box.crt -days 2 -subj '/CN={HOST}' -addext 'subjectAltName=DNS:{HOST},DNS:*.{HOST}' 2>/dev/null && chmod 600 box.key""", user=NAME)


def its_certificate(host) -> str:
    return host.sh(f"echo | openssl s_client -connect 127.0.0.1:{PORT} -servername {HOST} 2>/dev/null | openssl x509 -noout -fingerprint -sha256").strip()


@pytest.fixture(scope="module")
def host():
    stack_host.needed()
    h = web_stack.WebHost()
    try:
        web_stack.with_a_run(h)
        web_google.play(h)
        certificate(h)
        h.prepared = h.install_host()
        assert h.prepared.status == 0, h.prepared.said
        h.first = h.install_web()  # without the sign-in; then with it, while its image cannot be had (STK-35)
        h.before = h.ids()
        [image] = [its["containers"]["sign-in"]["image"] for its in DRIVERS.values() if "sign-in" in its.get("containers", {})]
        looked = lambda: h.python(LOOKS_UP, image, user="root")  # noqa: E731
        h.sh(BLOCK)
        assert h.until(lambda: "127.0.0.1" in looked(), 60), f"the check itself: the daemon reaches the registry still: {looked()}"
        h.unfetched = h.install_web(*FLAGS, env=ENV)
        h.after = h.ids()
        h.page = asked(h, "/")
        h.sh(UNBLOCK)
        assert h.until(lambda: looked().startswith("200 "), 120), f"the check itself: the daemon does not reach the registry again: {looked()}"
        h.installed = h.install_web(*FLAGS, env=ENV)
        h.left_out = ()
        h.cookie = ""
        yield h
    finally:
        h.close()


@pytest.fixture
def stack(host):
    yield Up(host)


@pytest.fixture
def cookie(host) -> str:
    """What the browser of NAME, signed in once for the file, sends."""
    assert Up(host).installed.status == 0
    if not host.cookie:
        host.cookie = web_google.signed_in(host, AT, MINE, PORT)
        assert "_oauth2_proxy" in host.cookie, f"WEB-15: the sign-in lets nobody in: {host.run(f'docker logs --tail 20 {SIGN_IN}').said}; Google was asked by {web_google.connected(host)}"
    return host.cookie


@pytest.fixture
def run(host, cookie):
    """The file's session, up, its demo and its VS Code, which starts as it is first asked for, known to the web UI."""
    s = web_run(host)
    for path, name in (("/", f"{s.run}-{DEMO}.{AT}"), (s.page, AT)):
        last = answered(host, path, name, within=180, port=PORT, tls=True, headers=[("Cookie", cookie)])
        assert last.status == 200, f"WEB-20, WEB-108: {name}{path}: {last}\n{host.run(f'docker logs --tail 30 {WEB}').said}"
    return s


def at_sign_in(host, path: str = "/", name: str = AT, cookie: str = "", headers=(), **more) -> Answer:
    return asked(host, path, name, port=PORT, tls=True, headers=[*headers, *([("Cookie", cookie)] if cookie else [])], **more)


# --- STK-35: its image ----------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_35_an_image_that_cannot_be_fetched_stops_install_sh_and_the_stack_goes_on_as_it_was(host):
    """STK-35: the stack runs without a sign-in, and the registry of oauth2-proxy's image is not to be reached: `./install.sh --sign-in …` ends with status 1, naming the image; every container is the one of before, the web UI where it was. Once the registry is there, the same command brings the sign-in up."""
    assert host.first.status == 0 and host.before, host.first.said[-2500:]
    assert host.unfetched.status == 1 and re.search(r"oauth2-proxy[^\s]*@sha256:[0-9a-f]{64}", host.unfetched.said), f"STK-35: exit status {host.unfetched.status}: {host.unfetched.said[-2000:]}"
    assert host.after == host.before and MARK in host.page.body, f"STK-35: made anew: {[n for n in host.before if host.after.get(n) != host.before[n]]}; {host.page}"
    assert host.installed.status == 0, host.installed.said[-2500:]
    assert re.search(r"oauth2-proxy[^\s]*@sha256:[0-9a-f]{64}$", container(host, SIGN_IN)["Config"]["Image"]), f"STK-35: {container(host, SIGN_IN)['Config']['Image']}"


# --- what is published, and who gets to it (SEC-133) ---------------------------------------------------------------------------------------------------------------------------------

def test_INST_157_WEB_337_STK_10_the_sign_ins_port_alone_is_published(stack):
    """INST-157, WEB-337, STK-44, STK-10, WEB-276: Docker publishes the sign-in's port on every address, and neither the web server's nor the web driver's anywhere, no demo's either; it answers over HTTPS and gives no page over plain HTTP."""
    assert set(published(stack, SIGN_IN)) == {PORT} and published(stack, SIGN_IN)[PORT] & {"0.0.0.0", ""}, f"WEB-337: {published(stack, SIGN_IN)}"
    assert published(stack, SERVER) == {} and published(stack, WEB) == {}, f"INST-157: {published(stack, SERVER)} {published(stack, WEB)}"
    own = ["127.0.0.1", *(a for a in stack.sh("hostname -I").split() if ":" not in a)]
    assert set(opens(stack, [(a, p) for a in own for p in (PORT, 8787, 4180, *DEMOS)])) == {(a, PORT) for a in own}, "INST-157: another port of the web UI's is open"
    plain = asked(stack, "/", AT, port=PORT)
    assert MARK not in plain.body and "location" not in {k.lower() for k, _ in plain.headers}, f"WEB-276: it answers over plain HTTP: {plain}"


def test_NET_11_the_web_server_is_on_no_network_of_the_hosts(stack):
    """NET-11, NET-10: the web server shares one network with the sign-in alone and one with the web driver alone, both of which lead nowhere and have no address of the host's; the sign-in is on one more, by itself. Neither is on the services' or a run's."""
    server, sign_in, web = addresses(stack, SERVER), addresses(stack, SIGN_IN), addresses(stack, WEB)
    [signed], [shared] = set(server) & set(sign_in), set(server) & set(web)
    assert set(server) == {signed, shared} and len(sign_in) == 2, f"NET-11: the web server is on {sorted(server)}, the sign-in on {sorted(sign_in)}"
    [front] = set(sign_in) - {signed}
    members = {n: {m["Name"] for m in network(stack, n)["Containers"].values()} for n in (signed, shared, front)}
    assert members == {signed: {SERVER, SIGN_IN}, shared: {SERVER, WEB}, front: {SIGN_IN}}, f"NET-11: {members}"
    assert all(network(stack, n)["Internal"] for n in (signed, shared)), "NET-11: it leads outside"


def test_SEC_133_no_process_of_the_host_and_no_other_container_reaches_the_web_server(stack, run):
    """SEC-133, SEC-127: at every address and port of the web server's and the web driver's containers: from the sign-in's place on its networks the web server is reached. No process of the host is, NAME's, another user's or root's; no container on the services' network; nor the demo's, VS Code's or the agent's."""
    at_all = places(stack, SERVER, WEB)
    [signed] = set(addresses(stack, SERVER)) & set(addresses(stack, SIGN_IN))
    with beside(stack, "--network", f"container:{SIGN_IN}") as at:
        found = opens(stack, at_all, inside=at)
        assert found and {a for a, _ in found} == {addresses(stack, SERVER)[signed]}, f"SEC-127, the check itself: the sign-in reaches {found}"
    for user in (NAME, "otto", "root"):
        assert opens(stack, at_all, user=user) == [], f"SEC-133: a process of {user}'s reaches {opens(stack, at_all, user=user)}"
    for name in ("claude-sandbox-agent-1", "claude-sandbox-jobs-1", DRIVER, run.demo, run.vscode, run.agent):
        found = opens(stack, at_all, inside=name)
        assert found == [], f"SEC-133: {name} reaches {found}"


FORGED = {"nothing": [], "a user's name in a header": [("X-Forwarded-User", "nina"), ("X-Forwarded-Email", MINE), ("X-Auth-Request-Email", MINE), ("X-Forwarded-Access-Token", "x"), ("Remote-User", "nina")],
          "a cookie of its own making": [("Cookie", "_oauth2_proxy=bmluYUBleGFtcGxlLm9yZw==|1766700000|x")], "a token": [("Authorization", "Bearer eyJhbGciOiJub25lIn0.eyJlbWFpbCI6Im5pbmFAZXhhbXBsZS5vcmcifQ.")], "an address of the host's": [("X-Forwarded-For", "127.0.0.1"), ("X-Real-IP", "127.0.0.1")]}


@pytest.mark.parametrize("which", FORGED)
def test_SEC_133_WEB_15_who_is_not_signed_in_gets_nothing_whatever_the_request_brings(stack, run, which):
    """SEC-133, WEB-15, WEB-17: a page, a file, the API, VS Code's path and a demo's name, by GET, by POST and as a WebSocket: none is answered with anything of the web UI's: it is sent to Google, or refused."""
    for path, name in (("/", AT), ("/assets/app-1a2b3c.js", AT), ("/api/state", AT), (run.page, AT), ("/", f"{run.run}-{DEMO}.{AT}"), ("/", f"127.0.0.1:{PORT}")):
        for how in ({}, {"method": "POST", "body": "x"}, {"ws": True}):
            got = at_sign_in(stack, path, name, headers=FORGED[which], **how)
            assert got.status in (301, 302, 303, 307, 400, 401, 403) and MARK not in got.body and "demo" not in got.body, f"SEC-133: {which}: {how} {name}{path}: {got}"


# --- signed in -----------------------------------------------------------------------------------------------------------------------------------------------------------

def test_WEB_15_WEB_20_signed_in_the_web_ui_and_a_demos_subdomain_work(stack, cookie, run):
    """WEB-15, WEB-16, WEB-20, WEB-22, WEB-337, SET-34, SET-40: signed in once: the page and the API, which takes the browser's Host and Origin; and on `<RUN_ID>-<port>.<HOST>` the demo, by the same cookie, which it does not get: a request has its other cookies alone, in every spelling of the sign-in's; its Host as the browser sent it. A WebSocket of the demo's too."""
    assert MARK in at_sign_in(stack, "/", cookie=cookie).body and at_sign_in(stack, "/api/state", cookie=cookie, headers=[("Origin", f"https://{AT}")]).status == 200, "WEB-15"
    assert "SANDBOX_WEB_SUBDOMAINS=1" in container(stack, WEB)["Config"]["Env"], "SET-34"
    name = f"{run.run}-{DEMO}.{AT}"
    more = f"{cookie}; mine=1; _oauth2_proxy_0=x; _oauth2_proxy_csrf_ab=y; other=2"
    got = answered(stack, "/x", name, port=PORT, tls=True, headers=[("Cookie", more)])
    assert got.status == 200, f"WEB-20: {got}"
    asked_ = json.loads(got.body)
    kept = [c.strip() for k, v in asked_["headers"] if k.lower() == "cookie" for c in v.split(";")]
    assert asked_["demo"] == f"{run.run}-{DEMO}" and {k.lower(): v for k, v in asked_["headers"]}["host"] == name and kept == ["mine=1", "other=2"] and "_oauth2_proxy" not in got.body, f"WEB-22: {asked_}"
    got = at_sign_in(stack, "/ws", name, cookie=more, ws=True)
    assert (got.status, got.body) == (101, "ready"), f"WEB-20: a WebSocket: {got}"
    assert at_sign_in(stack, "/", f"0a1b2c-1.{AT}", cookie=cookie).status == 502, "SEC-112"


def test_WEB_341_WEB_20_the_type_of_a_demos_answer_comes_through_the_sign_in_as_the_demo_gave_it(stack, cookie, run):
    """WEB-341, WEB-20: the Content-Type of a demo's answers, one that names no charset among them, through the sign-in, the web server and the web driver: byte for byte."""
    assert not (other := types(lambda path: at_sign_in(stack, path, f"{run.run}-{DEMO}.{AT}", cookie=cookie))), f"WEB-341: {other}"


def test_WEB_335_the_command_that_updates_it_has_the_flags_and_no_secret(stack, cookie):
    """WEB-335, SEC-124: `./install.sh` as the web UI gives it has the sign-in's flags with their values, the names of the three variables that it takes besides and of those that `--env` named, and the value of none."""
    answer = at_sign_in(stack, "/api/server", cookie=cookie)
    words = update_command(answer)
    given = [("--sign-in", HOST), ("--sign-in-port", str(PORT)), ("--sign-in-domain", DOMAIN), ("--sign-in-flag", "--cookie-expire=1h"), ("--tls-cert", TLS[0]), ("--tls-key", TLS[1]), *(("--env", n) for n in PROXIED)]
    lacking = [*(g for g in given if not has(words, *g)), *(n for n in CLIENT if n not in answer.body)]
    assert not lacking, f"WEB-335: without {lacking}: {answer.body}"
    assert not [v for v in (*CLIENT.values(), PROXIED["MY_SECRET"], "PRIVATE KEY") if v in answer.body], f"SEC-124: a secret is in {answer.body}"


def test_WEB_22_vs_code_gets_no_cookie_of_the_sign_ins(stack, cookie, run):
    """WEB-22, WEB-108: VS Code, under the web UI's own name, answers a request and a WebSocket; what comes to it has the browser's other cookies alone."""
    got = answered(stack, f"{run.page}?folder=/workspace", AT, within=180, port=PORT, tls=True, headers=[("Cookie", f"{cookie}; mine=1; _oauth2_proxy_csrf=y")])
    assert got.status == 200 and got.body.startswith("GET "), f"WEB-108: {got}"
    assert "_oauth2_proxy" not in got.body and re.search(r"(?im)^cookie: mine=1\r?$", got.body), f"WEB-22: {got.body}"
    ws = at_sign_in(stack, f"{run.page}ws", cookie=f"{cookie}; mine=1", ws=True)
    assert (ws.status, ws.body) == (101, VSCODES_WORD), f"WEB-108: {ws}"


def test_WEB_300_WEB_341_an_answer_that_begins_late_and_a_quiet_stream_arrive_through_both(stack, cookie, run):
    """WEB-300, WEB-341: a demo's answer that begins after 190 s arrives; so does the second event of a stream on which nothing came for as long, and the first is there while it is quiet (test_stack_web.py has that)."""
    found = {}
    name = f"{run.run}-{DEMO}.{AT}"
    assert answered(stack, "/", name, port=PORT, tls=True, headers=[("Cookie", cookie)]).status == 200, "the check itself"

    def late():
        found["late"] = at_sign_in(stack, "/slow/190", name, cookie=cookie, within=300).status

    def events():
        found["events"] = at_sign_in(stack, "/events/2/190", name, cookie=cookie, within=300).body.count("data: ")
    each = [threading.Thread(target=f) for f in (late, events)]
    [t.start() for t in each], [t.join() for t in each]
    assert found == {"late": 200, "events": 2}, f"WEB-300: {found}"


@pytest.mark.parametrize("email", ["nina@example.com", f"nina@sub.{DOMAIN}", f"nina@{DOMAIN}.example", f"nina@not{DOMAIN}"])
def test_WEB_17_an_account_of_another_domain_is_not_let_through(stack, email):
    """WEB-17, WEB-16: Google knows the account and its domain is not the one of `--sign-in-domain`: no cookie that signs it in, and none of the web UI."""
    got = web_google.signed_in(stack, AT, email, PORT)
    assert "_oauth2_proxy" not in got or at_sign_in(stack, "/api/state", cookie=got).status in (302, 401, 403), f"WEB-17: {email} is signed in"


def test_WEB_120_a_flag_that_is_allowed_reaches_the_sign_in(stack):
    """WEB-120: `--sign-in-flag=--cookie-expire=1h`: the cookie that signs in is good for an hour, not for oauth2-proxy's week."""
    first = at_sign_in(stack, "/")
    state = re.search(r"[?&]state=([^&]+)", first.get("Location"))[1]
    csrf = "; ".join(f"{k}={v}" for k, v in web_google.cookies(first).items())
    done = at_sign_in(stack, f"/oauth2/callback?code={web_google.code(MINE)}&state={state}", cookie=csrf)
    [until] = [m[1] for k, v in done.headers if k.lower() == "set-cookie" and v.startswith("_oauth2_proxy=") and (m := re.search(r"(?i)max-age=(\d+)", v) or re.search(r"(?i)expires=([^;]+)", v))]
    left = int(until) if until.isdigit() else int(stack.sh(f"echo $(( $(date -d '{until}' +%s) - $(date +%s) ))"))
    assert 0 < left <= 3600, f"WEB-120: the cookie is good for {left} s"


def test_STK_06_STK_08_the_web_server_and_the_sign_in_are_ready_as_long_as_each_answers(stack):
    """STK-06, STK-08: every process of the web server's container and of the sign-in's is stopped in its tracks (SIGSTOP), so that neither answers at its port: both run still, and `stack.status` says of both, and of no other container, that it is not ready; going on, they are ready again."""
    say = lambda: {n: (c["running"], c["ready"]) for n, c in stack.ask("stack.status")["result"]["containers"].items()}  # noqa: E731
    everyone = say()
    assert set(everyone.values()) == {(True, True)} and {"web-server", "sign-in"} <= set(everyone), f"STK-06: {everyone}"
    pids = " ".join(p for name in (SERVER, SIGN_IN) for p in stack.sh(f"docker top {name} -eo pid").split()[1:])
    stack.sh(f"kill -STOP {pids}")
    try:
        wanted = {**everyone, "web-server": (True, False), "sign-in": (True, False)}
        assert stack.until(lambda: say() == wanted, 180, 2), f"STK-06: neither answers, and `stack.status` says {say()}"
    finally:
        stack.sh(f"kill -CONT {pids}")
    assert stack.until(lambda: say() == everyone, 180, 2), f"STK-06: not ready again: {say()}"


# --- what its container is and has -----------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_36_NET_09_INST_95_it_has_the_proxy_variables_alone_and_reaches_google_by_them(stack, cookie):
    """STK-36, NET-09, INST-95, STK-16: of the environment file its container has the proxy variables that `--env` named, and no other, the host's name least of all; no other container has them in its environment. By them it reached Google through the host's proxy, whose certificate an authority of the host's store signed."""
    env = dict(e.split("=", 1) for e in container(stack, SIGN_IN)["Config"]["Env"])
    assert {k: env.get(k) for k in ("HTTPS_PROXY", "no_proxy")} == {k: PROXIED[k] for k in ("HTTPS_PROXY", "no_proxy")} and "HTTP_PROXY" not in env, f"STK-36: {sorted(env)}"
    assert not {"MY_SECRET", "SANDBOX_HOST_NAME", "SANDBOX_SETTINGS_DIR"} & set(env), f"STK-36: {sorted(env)}"
    others = [n for n in names(stack) if n != SIGN_IN and web_google.PROXY in json.dumps(container(stack, n)["Config"]["Env"])]
    assert not others, f"INST-95: in the environment of {others}"
    assert [n for n in web_google.connected(stack) if n.endswith("googleapis.com")], f"STK-36: the proxy was asked for {web_google.connected(stack)}"


def test_SEC_124_WEB_338_SEC_110_its_secrets_are_its_own_and_in_no_definition(stack, cookie):
    """SEC-124, WEB-338, SEC-110: the client's secret, the cookie's and the TLS key are in files that are mounted read-only in the sign-in's container, 0400 and NAME's; in no other container, in no definition, label or environment, in no line of the journal, not in what `stack.status` says; on the host root alone reads them.
    The sign-in has neither the services' key nor a token nor the environment file; and it is NAME's, with nothing to gain."""
    bounded(stack, SIGN_IN)
    its = mounts(stack, SIGN_IN)
    assert its and not any(its.values()) and not [at for at in its if at.endswith(("service.key", ".token", "/environment"))], f"SEC-124: {its}"
    secrets = [CLIENT["OAUTH2_PROXY_CLIENT_SECRET"], CLIENT["OAUTH2_PROXY_COOKIE_SECRET"], stack.sh(f"sed -n 2p {TLS[1]}", user=NAME).strip()]
    pids = {n: container(stack, n)["State"]["Pid"] for n in names(stack)}
    for secret in secrets:
        found = stack.sh(f"grep -rlF -- '{secret}' /var/lib/claude-sandbox /etc/claude-sandbox 2>/dev/null; true").splitlines()
        assert found, "STK-29: root's program keeps it nowhere"
        for file in found:
            for who in (NAME, "otto"):
                assert stack.run(f"cat {file}", user=who).status != 0, f"SEC-124: {who} reads {file}"
        for at in its:
            for line in stack.sh(f"grep -rlF -- '{secret}' /proc/{pids[SIGN_IN]}/root{at} | xargs -r stat -L -c '%a %u'").splitlines():
                assert line == f"400 {UID}", f"SEC-124: {line}"
        for name, pid in pids.items():
            assert secret not in json.dumps(container(stack, name)), f"SEC-124: in the definition of {name}"
            assert secret not in stack.sh(f"tr '\\0' ' ' </proc/{pid}/environ; tr '\\0' ' ' </proc/{pid}/cmdline"), f"SEC-124: in the environment or the command line of {name}"
            if name != SIGN_IN:
                there = [at for at in mounts(stack, name) if stack.run(f"grep -rqF -- '{secret}' /proc/{pid}/root{at}").status == 0 and not at.startswith(f"{HOME}/tls")]
                assert not there, f"SEC-124: {name} has it, at {there}"
        assert secret not in json.dumps(stack.ask("stack.status")), "STK-08: `stack.status` says it"
        assert stack.run(f"journalctl --no-pager -o cat | grep -cF -- '{secret}'").said.strip() == "0", "SEC-124: it is in the journal"


def test_SEC_77_SEC_122_an_option_of_the_sign_in_that_is_not_to_be_is_refused(stack):
    """SEC-143, SEC-122, SEC-77: root's program is handed what install.sh hands it, but for one thing: a flag that is not allowed, a port that is one of the stack's own, a field more: refused, and nothing is another."""
    stack.sh("cat >/tmp/relay.py; rm -f /tmp/relay.sock /tmp/relay.json; systemd-run --user --quiet --collect --unit cs-relay python3 -I /tmp/relay.py", user=NAME, input=RELAY)
    try:
        assert stack.until(lambda: stack.run("test -S /tmp/relay.sock").status == 0, 30), "the check itself: the relay does not run"
        done = stack.install_web(*FLAGS, env={**ENV, "CLAUDE_SANDBOX_STACK": "/tmp/relay.sock"})
    finally:
        stack.sh("systemctl --user stop cs-relay", user=NAME)
    assert done.status == 0, f"the check itself: {done.said[-1500:]}"
    given = json.loads(stack.sh("cat /tmp/relay.json", user=NAME))
    before, its = stack.ids(), given["web"]["sign_in"]
    [flags] = [k for k, v in its.items() if isinstance(v, list) and "--cookie-expire=1h" in v]
    [port] = [k for k, v in its.items() if v in (PORT, str(PORT))]
    kind = type(its[port])
    for wrong in ({flags: ["--upstream=http://127.0.0.1:22/"]}, {flags: ["--skip-auth-regex=.*"]}, {flags: ["--cookie-expire=1h\nupstreams = []"]}, {port: kind(17810)}, {port: kind(80)}, {"volumes": ["/:/host"]}):
        said = stack.ask("stack.up", **{**given, "web": {"sign_in": {**its, **wrong}}})
        assert said.get("refused") is True, f"SEC-122: {wrong}: {said}"
        assert stack.ids() == before, f"SEC-122: {wrong}: refused, and something is another"
    assert at_sign_in(stack, "/ping").status == 200


RELAY = r"""
import json, socket, threading
server = socket.socket(socket.AF_UNIX); server.bind("/tmp/relay.sock"); server.listen(8)
def serve(c):
    with c, socket.socket(socket.AF_UNIX) as s:
        s.connect("/run/claude-sandbox-host/stack.sock")
        line = c.makefile("rb").readline()
        asked = json.loads(line or b"{}")
        if asked.get("op") == "stack.up" and asked.get("args"):
            open("/tmp/relay.json", "w").write(json.dumps(asked["args"]))
        s.sendall(line)
        while part := s.recv(1 << 16):
            c.sendall(part)
while True:
    threading.Thread(target=serve, args=(server.accept()[0],), daemon=True).start()
"""


def test_WEB_338_STK_06_a_renewed_certificate_takes_effect_with_the_next_install_sh(stack):
    """WEB-338, STK-06, INST-25: the certificate's files are others: the sign-in serves the old one until `./install.sh`, which makes its container anew and no other; a run with nothing changed makes none anew."""
    was, before = its_certificate(stack), stack.ids()
    assert was, "WEB-276: no certificate"
    assert stack.install_web(*FLAGS, env=ENV).status == 0 and stack.ids() == before, "INST-25: made anew though nothing changed"
    certificate(stack)
    assert its_certificate(stack) == was, "the check itself"
    done = stack.install_web(*FLAGS, env=ENV)
    assert done.status == 0, done.said[-2000:]
    now = stack.ids()
    assert its_certificate(stack) not in ("", was), "WEB-338: it serves the certificate of before"
    assert {n for n in now if now[n] != before.get(n)} == {"sign-in"}, f"STK-06: made anew: {[n for n in now if now[n] != before.get(n)]}"


# --- a boot, and without it --------------------------------------------------------------------------------------------------------------------------------------------------------

def test_STK_46_STK_28_STK_31_after_a_boot_it_is_there_by_the_options_it_had(stack):
    """STK-46, STK-28, STK-31, SEC-133: the machine boots: the sign-in is there, by the options and secrets it had, started by Docker alone, and there is no other way to the web UI. It is the container that is published, and the last of the stack: it waits for each other to have been started."""
    without_runs(stack.h)  # what a boot makes of a run is no matter here
    before = stack.h.ids()
    stack.reboot()
    web_google.play(stack.h)
    assert stack.until(lambda: at_sign_in(stack.h, "/ping").status == 200, 120), f"STK-46: no sign-in after the boot: {stack.h.docker('ps', '--all')}"
    settled(stack.h)
    assert stack.h.ids() == before, "STK-46: other containers than before the boot"
    assert opens(stack.h, [("127.0.0.1", 8787)]) == [] and published(stack.h, SERVER) == {}, f"INST-157: {published(stack.h, SERVER)}"
    its = json.loads(stack.h.sh(f"docker compose -f {stack_host.COMPOSE} config --format json"))["services"]
    after, left, how = set(), ["sign-in"], set()
    while left:  # what it waits for, and what these wait for
        for name, its_ in (its[left.pop()].get("depends_on") or {}).items():
            how.add(its_["condition"])
            if name not in after:
                after.add(name)
                left.append(name)
    assert after == set(its) - {"sign-in"} and how == {"service_started"}, f"STK-31: it waits for {sorted(after)}, {how}"


def test_STK_02_STK_47_INST_165_the_file_alone_says_all_whoever_uses_it(stack):
    """STK-02, STK-47, STK-06, INST-165, INST-18, INST-95: with a sign-in, its secrets, a port of its own and a proxy whose password has a `$` and what else Compose or YAML would read: the stack's command, `./install.sh` with the same flags, install-host.sh and the command again each find the same stack: no container is another. The proxy is in the sign-in's
    environment as it was given; the file has no value of a secret's."""
    odd = {**ENV, "HTTPS_PROXY": web_google.PROXY, "no_proxy": "a$HOME$$b${PATH}.example,#c: 'd' \"e\""}
    try:
        done = stack.install_web(*FLAGS, env=odd)
        assert done.status == 0, done.said[-2500:]
        env = dict(e.split("=", 1) for e in container(stack, SIGN_IN)["Config"]["Env"])
        assert env.get("no_proxy") == odd["no_proxy"], f"STK-02: {env.get('no_proxy')!r}"
        ids = stack.ids()
        assert "sign-in" in ids and set(ids) == set(stack.services)
        for who, does in {"the stack's command": lambda: stack.stack_up(), "install.sh": lambda: stack.install_web(*FLAGS, env=odd), "install-host.sh": lambda: stack.install_host(), "the command once more": lambda: stack.stack_up("--remove-orphans")}.items():
            done = does()
            assert done.status == 0 and stack.ids() == ids, f"STK-02: {who} brings up another stack: {[n for n, i in stack.ids().items() if ids.get(n) != i]}\n{done.said[-1500:]}"
        assert stack.sh(f"stat -c '%U %a' {stack_host.COMPOSE}").split() == ["root", "600"], "STK-02: the file"
        text = stack.sh(f"cat {stack_host.COMPOSE}")
        assert not [s for s in (CLIENT["OAUTH2_PROXY_CLIENT_SECRET"], CLIENT["OAUTH2_PROXY_COOKIE_SECRET"]) if s in text], "SEC-124: a secret is in the file"
    finally:
        assert stack.install_web(*FLAGS, env=ENV).status == 0


def test_STK_06_STK_47_a_secret_that_is_another_counts_whoever_brings_the_stack_up(stack):
    """STK-06, STK-02: the client's secret is another: `./install.sh` makes the sign-in's container anew, and no other, which has the new one; the stack's command after it makes none anew. A secret that root changed by hand, where it is kept: the next `stack.up` makes the containers that have it anew, and no other."""
    before, secret = stack.ids(), "another-secret-of-nobodys"
    try:
        assert (done := stack.install_web(*FLAGS, env={**ENV, "OAUTH2_PROXY_CLIENT_SECRET": secret})).status == 0, done.said[-2000:]
        now = stack.ids()
        assert {n for n in now if now[n] != before.get(n)} == {"sign-in"}, f"STK-06: made anew: {[n for n in now if now[n] != before.get(n)]}"
        pid = container(stack, SIGN_IN)["State"]["Pid"]
        assert [at for at in mounts(stack, SIGN_IN) if stack.run(f"grep -rqF -- {secret} /proc/{pid}/root{at}").status == 0], "SEC-124: its container has the one of before"
        assert stack.stack_up().status == 0 and stack.ids() == now, "STK-47: the command makes a container anew though nothing is another"
        stack.sh(f"echo '# a line more' >>{stack_host.ROOTS}/environment")
        assert "result" in stack.ask("stack.up")
        anew = {n for n, i in stack.ids().items() if now.get(n) != i}
        assert anew == {"jobs", "sweep", "web", "orchestrator"}, f"STK-06: a file of root's is another, and made anew were {sorted(anew)}"
    finally:
        assert stack.install_web(*FLAGS, env=ENV).status == 0


def test_INST_161_WEB_19_without_tls_it_listens_over_http_and_without_the_flag_it_is_gone(stack):
    """WEB-19, WEB-16, STK-30, INST-161: `--sign-in` without a certificate, for a TLS proxy in front: over plain HTTP at 4180, the default; whoever is not signed in is sent to Google. Then a run without it says which flags hold no longer, no secret's value among them, and the sign-in's container is gone, the web UI on loopback. (Last.)"""
    done = stack.h.install_web("--sign-in", HOST, "--env", "HTTPS_PROXY", env=ENV)
    assert done.status == 0, done.said[-2000:]
    got = asked(stack.h, "/", HOST, port=4180)
    assert got.status == 302 and "accounts.google.com" in got.get("Location"), f"WEB-19: {got}"
    done = stack.h.install_web()
    assert done.status == 0, done.said[-2000:]
    for flag, value in (("--sign-in", re.escape(HOST)), ("--env", "HTTPS_PROXY")):
        assert len([ln for ln in done.said.splitlines() if re.search(rf"(^|\W){flag}\W+{value}\b", ln)]) == 1, f"INST-161: {flag}: {done.said[-1500:]}"
    assert not [s for s in (*CLIENT.values(), web_google.PROXY) if s in done.said], "INST-161: a value is said"
    assert SIGN_IN not in names(stack.h) and MARK in asked(stack.h, "/").body, f"STK-30: {names(stack.h)}"
