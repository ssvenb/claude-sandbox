"""Acceptance tests of REQUIREMENTS.md's Web UI › Installation and launch and › Google sign-in, and of
SECURITY.md's Web UI › Installation and launch and › Google sign-in: the web driver's install hook
(drivers/web/setup.sh), serve.sh and serve-oauth.py, each run as a command with stand-ins on its PATH
(curl, node, npm, uv, oauth2-proxy) and asked by its exit status, its output and the files it leaves."""
import hashlib
import io
import os
import platform
import shutil
import signal
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import pytest
from support.harness import REPO

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the install hook and the launchers run as a user that is not root")

WEB = REPO / "drivers/web"
SECRETS = {"OAUTH2_PROXY_CLIENT_ID": "id", "OAUTH2_PROXY_CLIENT_SECRET": "secret",
           "OAUTH2_PROXY_COOKIE_SECRET": "0123456789abcdef0123456789abcdef"}
# What the scripts and the stand-ins run, besides what each test stands in: never node, npm, npx, uv
# or oauth2-proxy of this machine.
TOOLS = ("bash", "sh", "env", "uname", "tr", "awk", "rm", "mkdir", "tar", "gzip", "ln", "cat", "dirname",
         "basename", "readlink", "realpath", "sha256sum", "shasum", "grep", "sed", "head", "tail", "cut",
         "mktemp", "mv", "cp", "find", "xargs", "sleep", "kill", "printf", "echo", "test", "[", "true",
         "false", "chmod", "ls", "sort", "wc", "touch", "id", "stat", "date", "tee", "pwd", "expr", "od")


def tools(where: Path) -> Path:
    """A directory of links to TOOLS, the PATH's last entry."""
    where.mkdir(parents=True, exist_ok=True)
    for name in TOOLS:
        found = shutil.which(name)
        if found and not (where / name).exists():
            (where / name).symlink_to(found)
    return where


def stub(path: Path, body: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)
    return path


def recorded(path: Path) -> list[list[str]]:
    """The argv a stand-in wrote (an argument a line), as the one call it records, if it ran."""
    return [path.read_text().splitlines()] if path.exists() else []


def wait_for(test, within=10.0):
    end = time.monotonic() + within
    while time.monotonic() < end:
        if test():
            return True
        time.sleep(0.05)
    return test()


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:  # a zombie counts as gone
        return Path(f"/proc/{pid}/stat").read_text().split(")")[-1].split()[0] != "Z"
    except OSError:
        return False


# ---------------------------------------------------------------- serve-oauth.py

SERVER_WROTE = 'while [ ! -s "$REC/server.pid" ]; do sleep 0.05; done\n'  # its last word: "$REC/server" is there by then


class OAuth:
    """serve-oauth.py, copied beside a stand-in serve.sh (the checkout's src/ beside them, as a
    checkout has it), with a stand-in oauth2-proxy on its PATH.
    Each writes its argv (a line) and its pid to the record directory; then serve.sh sleeps and
    oauth2-proxy ends with PROXY_EXIT (both overridable by SERVER_DO / PROXY_DO), once serve.sh has
    written its own: serve-oauth.py stops it as soon as oauth2-proxy has ended."""

    def __init__(self, tmp: Path):
        self.tmp, self.rec = tmp, tmp / "rec"
        self.rec.mkdir()
        self.dir = tmp / "drivers/web"
        self.dir.mkdir(parents=True)
        shutil.copy(WEB / "serve-oauth.py", self.dir / "serve-oauth.py")
        # What it imports beside it, as in the checkout it runs from: the checkout's src/ (common.host,
        # the driver interface: LOG-01).
        (tmp / "src").symlink_to(WEB.parents[1] / "src", target_is_directory=True)
        stub(self.dir / "serve.sh", 'printf "%s\\n" "$@" >"$REC/server"\n'
                                    'echo $$ >"$REC/server.pid"\n'
                                    'eval "${SERVER_DO:-exec sleep 60}"\n')
        self.bin = tmp / "bin"
        stub(self.bin / "oauth2-proxy", 'printf "%s\\n" "$@" >"$REC/proxy"\n'
                                        'echo $$ >"$REC/proxy.pid"\n'
                                        + SERVER_WROTE + 'eval "${PROXY_DO:-exit ${PROXY_EXIT:-0}}"\n')
        self.tools = tools(tmp / "tools")

    def run(self, *args, proxy=True, env=None, secrets=True, timeout=30):
        e = {k: v for k, v in os.environ.items() if not k.startswith(("OAUTH2_PROXY_", "SANDBOX_"))}
        e["PATH"] = (f"{self.bin}:" if proxy else "") + str(self.tools)
        e["REC"] = str(self.rec)
        if secrets:
            e.update(SECRETS)
        e.update(env or {})
        return subprocess.run([sys.executable, str(self.dir / "serve-oauth.py"), *args], env=e,
                              capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)

    def server(self):
        return recorded(self.rec / "server")

    def proxy(self):
        return recorded(self.rec / "proxy")

    def started(self):
        return (self.rec / "server").exists() or (self.rec / "proxy").exists()


@pytest.fixture
def oauth(tmp_path):
    return OAuth(tmp_path)


def test_WEB_15_WEB_16_serve_oauth_runs_the_server_on_loopback_8786_and_the_proxy_on_4180(oauth):
    """WEB-15, WEB-16: `serve-oauth.py --host box.example.com`, the three variables set: the web UI
    server on 127.0.0.1:8786, oauth2-proxy with Google sign-in on 0.0.0.0:4180 in front of it, the
    permitted domain levatioai.com."""
    done = oauth.run("--host", "box.example.com")
    assert done.returncode == 0, done.stderr
    [server] = oauth.server()
    assert server[server.index("--port") + 1] == "8786", server
    assert server[server.index("--bind") + 1] == "127.0.0.1", server
    [proxy] = oauth.proxy()
    assert "--provider=google" in proxy, proxy
    assert "--http-address=0.0.0.0:4180" in proxy, proxy
    assert "--upstream=http://127.0.0.1:8786/" in proxy, proxy
    assert "--email-domain=levatioai.com" in proxy, proxy
    assert "--redirect-url=https://box.example.com/oauth2/callback" in proxy, proxy


def test_WEB_15_WEB_16_port_domain_and_upstream_port_are_taken(oauth):
    """WEB-15, WEB-16: `--port 4443 --domain example.org`, SANDBOX_WEB_UPSTREAM_PORT=9001: the proxy on
    0.0.0.0:4443 lets example.org through to the server on 127.0.0.1:9001."""
    done = oauth.run("--host", "box.example.com", "--port", "4443", "--domain", "example.org",
                     env={"SANDBOX_WEB_UPSTREAM_PORT": "9001"})
    assert done.returncode == 0, done.stderr
    [server] = oauth.server()
    assert server[server.index("--port") + 1] == "9001", server
    assert server[server.index("--bind") + 1] == "127.0.0.1", server
    [proxy] = oauth.proxy()
    assert "--http-address=0.0.0.0:4443" in proxy, proxy
    assert "--upstream=http://127.0.0.1:9001/" in proxy, proxy
    assert "--email-domain=example.org" in proxy, proxy


@pytest.mark.parametrize("rest", [
    ["--cookie-expire=1h"],
    ["--cookie-expire=1h", "--banner=hello", "--reverse-proxy"],
    ["--cookie-refresh=30m", "--prompt=select_account", "--footer=-", "--reverse-proxy=true",
     "--request-logging=false", "--auth-logging", "--standard-logging", "--silence-ping-logging"],
], ids=["one", "three", "each-name"])
def test_WEB_120_arguments_after_the_double_dash_go_on_to_oauth2_proxy(oauth, rest):
    """WEB-120, SEC-77: what comes after `--` and SEC-77 allows (`--NAME=VALUE` of its ten names,
    `--NAME` alone of its last five) is passed on to oauth2-proxy."""
    done = oauth.run("--host", "box.example.com", "--", *rest)
    assert done.returncode == 0, done.stderr
    [proxy] = oauth.proxy()
    for arg in rest:
        assert arg in proxy, proxy


@pytest.mark.parametrize("tls, rest", [
    (False, []), (False, ["--cookie-expire=1h", "--reverse-proxy"]), (True, []),
], ids=["plain", "with-rest", "tls"])
def test_WEB_300_serve_oauth_gives_oauth2_proxy_an_upstream_timeout_of_200s(oauth, tmp_path, tls, rest):
    """WEB-300: serve-oauth.py, of its own (nothing after `--` asking for it), starts oauth2-proxy with
    `--upstream-timeout=200s` (and no other upstream timeout from its argv or environment)."""
    args = ["--host", "box.example.com"]
    if tls:
        cert, key = tls_files(tmp_path)
        args += ["--tls-cert", str(cert), "--tls-key", str(key)]
    if rest:
        args += ["--", *rest]
    done = oauth.run(*args, env={"PROXY_DO": ENV_DUMP})
    assert done.returncode == 0, done.stderr
    [proxy] = oauth.proxy()
    assert "--upstream-timeout=200s" in proxy, proxy
    assert effective(proxy, proxy_env(oauth), "upstream-timeout") == "200s", proxy


@pytest.mark.parametrize("rest", [["--upstream-timeout=1s"], ["--upstream-timeout", "1s"]],
                         ids=lambda r: " ".join(r))
def test_WEB_300_SEC_77_upstream_timeout_after_the_double_dash_stays_refused(oauth, rest):
    """WEB-300, SEC-77, WEB-120: the flag is serve-oauth.py's own, not one passed on after `--`:
    given there it is refused (status 2, named, neither server started)."""
    done = oauth.run("--host", "box.example.com", "--", *rest)
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert "--upstream-timeout" in done.stderr, done.stderr
    assert not oauth.started()


def tls_files(where: Path) -> tuple[Path, Path]:
    """A certificate and a key file (their content is oauth2-proxy's to read, here a stand-in's)."""
    cert, key = where / "box.crt", where / "box.key"
    cert.write_text("-----BEGIN CERTIFICATE-----\nstand-in\n-----END CERTIFICATE-----\n")
    key.write_text("-----BEGIN PRIVATE KEY-----\nstand-in\n-----END PRIVATE KEY-----\n")
    key.chmod(0o600)
    return cert, key


def effective(argv: list[str], env: dict, flag: str, default=None):
    """What oauth2-proxy takes for `flag` (e.g. "http-address") from its argv (the last of `--flag=V`
    or `--flag V`, flags winning) or else its environment (OAUTH2_PROXY_FLAG), else `default`."""
    found = None
    for i, arg in enumerate(argv):
        if arg.startswith(f"--{flag}="):
            found = arg.split("=", 1)[1]
        elif arg == f"--{flag}" and i + 1 < len(argv):
            found = argv[i + 1]
    if found is not None:
        return found
    return env.get("OAUTH2_PROXY_" + flag.upper().replace("-", "_"), default)


def proxy_env(oauth) -> dict:
    """The environment the stand-in oauth2-proxy was started with (ENV_DUMP, its PROXY_DO, wrote it)."""
    lines = (oauth.rec / "proxy.env").read_text().split("\0")
    return dict(line.split("=", 1) for line in lines if "=" in line)


ENV_DUMP = 'env -0 >"$REC/proxy.env"; exit 0'


@pytest.mark.parametrize("port", [None, "4443"])
def test_WEB_276_WEB_19_tls_cert_and_key_run_oauth2_proxy_over_https_alone(oauth, tmp_path, port):
    """WEB-276, WEB-19, WEB-15: `--tls-cert FILE --tls-key FILE`: oauth2-proxy listens over HTTPS on
    0.0.0.0 at the proxy port (4180, or --port's) with that certificate and key, and has no plain-HTTP
    listener (its HTTP address empty: oauth2-proxy's own default, 127.0.0.1:4180, would be one)."""
    cert, key = tls_files(tmp_path)
    args = ["--host", "box.example.com", "--tls-cert", str(cert), "--tls-key", str(key)]
    args += ["--port", port] if port else []
    done = oauth.run(*args, env={"PROXY_DO": ENV_DUMP})
    assert done.returncode == 0, done.stderr
    [proxy] = oauth.proxy()
    env = proxy_env(oauth)
    https = effective(proxy, env, "https-address")
    assert https in (f"0.0.0.0:{port or 4180}", f":{port or 4180}"), (https, proxy)
    assert effective(proxy, env, "tls-cert-file") == str(cert), proxy
    assert effective(proxy, env, "tls-key-file") == str(key), proxy
    assert effective(proxy, env, "http-address", "127.0.0.1:4180") == "", f"a plain-HTTP listener is left: {proxy}"
    [server] = oauth.server()  # the web UI server as ever, on loopback behind it
    assert server[server.index("--bind") + 1] == "127.0.0.1", server


def test_WEB_276_WEB_120_flags_after_the_double_dash_go_on_with_tls(oauth, tmp_path):
    """WEB-276, WEB-120: with `--tls-cert` and `--tls-key`, what SEC-77 allows after `--` still goes on."""
    cert, key = tls_files(tmp_path)
    done = oauth.run("--host", "box.example.com", "--tls-cert", str(cert), "--tls-key", str(key),
                     "--", "--cookie-expire=1h", "--reverse-proxy")
    assert done.returncode == 0, done.stderr
    [proxy] = oauth.proxy()
    assert "--cookie-expire=1h" in proxy and "--reverse-proxy" in proxy, proxy


def test_WEB_276_without_tls_files_oauth2_proxy_listens_over_plain_http(oauth):
    """WEB-276 (its condition), WEB-15: neither `--tls-cert` nor `--tls-key`: oauth2-proxy listens over
    plain HTTP on 0.0.0.0 at the proxy port, with no HTTPS listener."""
    done = oauth.run("--host", "box.example.com", env={"PROXY_DO": ENV_DUMP})
    assert done.returncode == 0, done.stderr
    [proxy] = oauth.proxy()
    env = proxy_env(oauth)
    assert effective(proxy, env, "http-address") == "0.0.0.0:4180", proxy
    assert not effective(proxy, env, "https-address"), proxy


@pytest.mark.parametrize("args, named", [
    ([], "--host"),
    (["--port", "4180"], "--host"),
    (["--host", "box.example.com", "--cookie-expire=1h"], "--cookie-expire=1h"),
    (["--host", "box.example.com", "--bogus", "x"], "--bogus"),
    (["--host"], "--host"),
    (["--host", "box.example.com", "--tls-cert"], "--tls-cert"),
    (["--host", "box.example.com", "--tls-key"], "--tls-key"),
    (["--host", "box.example.com", "--tls-cert-file", "/x"], "--tls-cert-file"),
])
def test_WEB_247_missing_host_or_an_unknown_argument_stops_with_status_2(oauth, args, named):
    """WEB-247: no `--host`, or an argument before `--` other than --host/--port/--domain/--tls-cert/
    --tls-key with its value: status 2, an error naming it, neither server started."""
    done = oauth.run(*args)
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert named in done.stderr, done.stderr
    assert not oauth.started()


@pytest.mark.parametrize("given", ["--tls-cert", "--tls-key"])
def test_WEB_247_only_one_of_tls_cert_and_tls_key_stops_with_status_2(oauth, given, tmp_path):
    """WEB-247: `--tls-cert FILE` without `--tls-key FILE`, or the other way round: status 2, an error
    naming it, neither server started."""
    cert, _ = tls_files(tmp_path)
    done = oauth.run("--host", "box.example.com", given, str(cert))
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert "--tls-cert" in done.stderr or "--tls-key" in done.stderr, done.stderr
    assert not oauth.started()


def test_WEB_247_comes_before_WEB_248(oauth):
    """WEB-247, WEB-248: no `--host` and no oauth2-proxy: WEB-247's stop (status 2, naming --host)."""
    done = oauth.run(proxy=False)
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert "--host" in done.stderr, done.stderr


def test_WEB_248_oauth2_proxy_not_installed_stops_with_status_1_naming_where_to_get_it(oauth):
    """WEB-248: oauth2-proxy is not on PATH: status 1, an error naming where to get it, neither server
    started; it comes before WEB-256 (the variables unset too)."""
    done = oauth.run("--host", "box.example.com", proxy=False, secrets=False)
    assert done.returncode == 1, (done.returncode, done.stderr)
    assert "oauth2-proxy" in done.stderr and "https://" in done.stderr, done.stderr
    assert not oauth.started()


@pytest.mark.parametrize("missing", sorted(SECRETS))
def test_WEB_256_a_variable_of_WEB_16_not_set_stops_with_status_2_naming_it(oauth, missing):
    """WEB-256: one of the three variables of WEB-16 not set: status 2, an error naming it, neither
    server started."""
    done = oauth.run("--host", "box.example.com", env={missing: ""})
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert missing in done.stderr, done.stderr
    assert not oauth.started()


def test_WEB_246_the_proxy_ending_stops_the_server_with_its_status(oauth):
    """WEB-246: oauth2-proxy ends with status 3: serve-oauth.py stops the web UI server and exits 3."""
    done = oauth.run("--host", "box.example.com", env={"PROXY_EXIT": "3"})
    assert done.returncode == 3, (done.returncode, done.stderr)
    pid = int((oauth.rec / "server.pid").read_text())
    assert wait_for(lambda: not alive(pid)), "the web UI server was left running"


def test_WEB_246_the_server_ending_by_a_signal_stops_the_proxy_with_128_plus_it(oauth):
    """WEB-246: the web UI server ends by SIGKILL (9): serve-oauth.py stops oauth2-proxy and exits 137."""
    done = oauth.run("--host", "box.example.com",
                     env={"PROXY_DO": "exec sleep 60",
                          "SERVER_DO": 'while [ ! -s "$REC/proxy.pid" ]; do sleep 0.05; done; kill -9 $$'})
    assert done.returncode == 128 + signal.SIGKILL, (done.returncode, done.stderr)
    pid = int((oauth.rec / "proxy.pid").read_text())
    assert wait_for(lambda: not alive(pid)), "oauth2-proxy was left running"


# Each is an argument after `--` other than what SEC-77 allows: what once set the provider, email
# domains, upstreams, cookie name or domain, redirect URL, HTTP address, or let a request through
# without sign-in; any other flag of oauth2-proxy's; an allowed name in another form; a bare word.
REFUSED_ARGS = [
    ["--provider=github"], ["--provider", "github"],
    ["--email-domain=*"], ["--email-domain", "*"],
    ["--upstream=http://127.0.0.1:22/"], ["--upstream", "file:///etc/"],
    ["--cookie-name=x"], ["--cookie-domain=.example.org"],
    ["--redirect-url=https://evil.example.org/oauth2/callback"],
    ["--http-address=0.0.0.0:80"], ["--http-address", "0.0.0.0:80"],
    ["--skip-auth-regex=.*"], ["--skip-auth-route=GET=^/"], ["--trusted-ip=0.0.0.0/0"],
    ["--skip-jwt-bearer-tokens"], ["--skip-jwt-bearer-tokens=true"],
    ["--authenticated-emails-file=/tmp/emails"],
    # not on the allowlist, though none of the above
    ["--http-address="],                     # once let through (#411); --tls-cert/--tls-key now (WEB-276)
    ["--https-address=:443"], ["--tls-cert-file=/etc/box.crt"], ["--tls-key-file=/etc/box.key"],
    ["--whitelist-domain=.evil.example.org"], ["--cookie-secure=false"], ["--cookie-samesite=none"],
    ["--pass-access-token=true"], ["--set-xauthrequest"], ["--skip-provider-button=false"],
    ["--config=/tmp/oauth2-proxy.cfg"], ["--alpha-config=/tmp/alpha.yaml"], ["--client-id=other"],
    ["--google-group=admins"], ["--allowed-group=admins"], ["--api-route=^/api"], ["--ping-path=/api"],
    ["--custom-templates-dir=/tmp"], ["--display-htpasswd-form=true"], ["--htpasswd-file=/tmp/htpasswd"],
    # an allowed name, but not in an allowed form
    ["--cookie-expire", "1h"], ["--cookie-expire"], ["--prompt"], ["--banner"], ["--footer"],
    ["--cookie-refresh"],
    # not a flag
    ["box"], ["-cookie-expire=1h"], ["--"],
]


@pytest.mark.parametrize("rest", REFUSED_ARGS, ids=lambda r: " ".join(r))
def test_SEC_77_an_argument_after_the_double_dash_not_allowed_is_refused(oauth, rest):
    """SEC-77: an argument after `--` other than `--NAME=VALUE` of cookie-expire, cookie-refresh,
    prompt, banner, footer, reverse-proxy, request-logging, auth-logging, standard-logging,
    silence-ping-logging, or `--NAME` alone of the last five: status 2, an error naming it, neither
    server started (an allowed one before it changes nothing)."""
    done = oauth.run("--host", "box.example.com", "--", "--cookie-expire=1h", *rest)
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert rest[0].split("=")[0] in done.stderr, done.stderr
    assert not oauth.started()


def test_SEC_77_the_first_argument_not_allowed_is_named(oauth):
    """SEC-77: two arguments after `--` it refuses: the error names the first."""
    done = oauth.run("--host", "box.example.com", "--", "--reverse-proxy", "--whitelist-domain=.evil.example.org",
                     "--https-address=:443")
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert "--whitelist-domain" in done.stderr, done.stderr
    assert not oauth.started()


REFUSED_VARIABLES = {
    "OAUTH2_PROXY_PROVIDER": "github", "OAUTH2_PROXY_EMAIL_DOMAINS": "*",
    "OAUTH2_PROXY_UPSTREAMS": "http://127.0.0.1:22/", "OAUTH2_PROXY_COOKIE_NAME": "x",
    "OAUTH2_PROXY_COOKIE_DOMAINS": ".example.org", "OAUTH2_PROXY_REDIRECT_URL": "https://evil.example.org/",
    "OAUTH2_PROXY_HTTP_ADDRESS": "0.0.0.0:80", "OAUTH2_PROXY_SKIP_AUTH_ROUTES": "^/",
    "OAUTH2_PROXY_SKIP_AUTH_REGEX": ".*", "OAUTH2_PROXY_TRUSTED_IPS": "0.0.0.0/0",
    "OAUTH2_PROXY_SKIP_JWT_BEARER_TOKENS": "true", "OAUTH2_PROXY_AUTHENTICATED_EMAILS_FILE": "/tmp/emails",
    # not on the allowlist, though none of the above
    "OAUTH2_PROXY_HTTPS_ADDRESS": ":443", "OAUTH2_PROXY_TLS_CERT_FILE": "/etc/box.crt",
    "OAUTH2_PROXY_TLS_KEY_FILE": "/etc/box.key", "OAUTH2_PROXY_WHITELIST_DOMAINS": ".evil.example.org",
    "OAUTH2_PROXY_COOKIE_SECURE": "false", "OAUTH2_PROXY_PASS_ACCESS_TOKEN": "true",
    "OAUTH2_PROXY_SET_XAUTHREQUEST": "true", "OAUTH2_PROXY_GOOGLE_GROUPS": "admins",
    "OAUTH2_PROXY_CLIENT_SECRET_FILE": "/tmp/secret", "OAUTH2_PROXY_ANYTHING": "x",
}


@pytest.mark.parametrize("name", sorted(REFUSED_VARIABLES))
def test_SEC_77_an_OAUTH2_PROXY_variable_not_allowed_is_refused(oauth, name):
    """SEC-77: an OAUTH2_PROXY_* variable set other than the three of WEB-16 and the allowed flags'
    own: status 2, an error naming it, neither server started."""
    done = oauth.run("--host", "box.example.com", env={name: REFUSED_VARIABLES[name]})
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert name in done.stderr, done.stderr
    assert not oauth.started()


ALLOWED_VARIABLES = {
    "OAUTH2_PROXY_COOKIE_EXPIRE": "1h", "OAUTH2_PROXY_COOKIE_REFRESH": "30m",
    "OAUTH2_PROXY_PROMPT": "select_account", "OAUTH2_PROXY_BANNER": "hello", "OAUTH2_PROXY_FOOTER": "-",
    "OAUTH2_PROXY_REVERSE_PROXY": "true", "OAUTH2_PROXY_REQUEST_LOGGING": "false",
    "OAUTH2_PROXY_AUTH_LOGGING": "false", "OAUTH2_PROXY_STANDARD_LOGGING": "true",
    "OAUTH2_PROXY_SILENCE_PING_LOGGING": "true",
}


def test_SEC_77_the_allowed_flags_own_variables_are_let_through(oauth):
    """SEC-77: the OAUTH2_PROXY_* variables of the ten allowed flags (and the three of WEB-16) set:
    serve-oauth.py goes on and starts both."""
    done = oauth.run("--host", "box.example.com", env=ALLOWED_VARIABLES)
    assert done.returncode == 0, done.stderr
    assert oauth.server() and oauth.proxy()


def test_SEC_77_comes_before_WEB_248(oauth):
    """SEC-77, WEB-248: a refused argument and no oauth2-proxy: SEC-77's stop (status 2, naming it)."""
    done = oauth.run("--host", "box.example.com", "--", "--provider=github", proxy=False)
    assert done.returncode == 2, (done.returncode, done.stderr)
    assert "--provider" in done.stderr, done.stderr


# ---------------------------------------------------------------- serve.sh

def checkout(tmp: Path, venv=True) -> Path:
    """A checkout with serve.sh and, where `venv`, a stand-in .venv/bin/python that records its argv."""
    shutil.copy(WEB / "serve.sh", tmp / "serve.sh")
    (tmp / "drivers/web").mkdir(parents=True)
    shutil.move(tmp / "serve.sh", tmp / "drivers/web/serve.sh")
    (tmp / "rec").mkdir()
    if venv:
        stub(tmp / ".venv/bin/python", 'printf "%s\\n" "$@" >"$REC/python"\n')
    return tmp


def serve_sh(root: Path, path: str, env=None):
    e = {**{k: v for k, v in os.environ.items() if not k.startswith("SANDBOX_")}, "PATH": path,
         "REC": str(root / "rec"), **(env or {})}
    return subprocess.run([str(root / "drivers/web/serve.sh"), "--port", "9999"], env=e, capture_output=True,
                          text=True, timeout=30, stdin=subprocess.DEVNULL)


@pytest.mark.parametrize("fails", [False, True], ids=["uv syncs", "uv fails"])
def test_WEB_08_serve_sh_syncs_the_uv_environment_first_and_stops_if_that_fails(tmp_path, fails):
    """WEB-08: uv installed: serve.sh first syncs the checkout's uv environment with its lock file
    (`uv sync --frozen` on the checkout), then starts the server; where that sync fails, it stops with
    status 1, the server not started."""
    root = checkout(tmp_path)
    bin_ = tmp_path / "bin"
    stub(bin_ / "uv", f'printf "%s\\n" "$@" >"$REC/uv"\nexit {1 if fails else 0}\n')
    done = serve_sh(root, f"{bin_}:{tools(tmp_path / 'tools')}")
    [uv] = recorded(root / "rec/uv")
    assert uv[0] == "sync" and "--frozen" in uv, uv
    assert Path(uv[uv.index("--project") + 1]).resolve() == root.resolve(), uv
    if fails:
        assert done.returncode == 1, (done.returncode, done.stderr)
        assert not (root / "rec/python").exists(), "the server started though the sync failed"
    else:
        assert done.returncode == 0, done.stderr
        [python] = recorded(root / "rec/python")
        assert python[0].endswith("drivers/web/main.py") and python[1:] == ["--port", "9999"], python


def test_WEB_245_no_uv_and_no_uv_environment_stops_naming_uv(tmp_path):
    """WEB-245: uv is not installed and the checkout has no uv environment: serve.sh stops with an
    error naming uv, status 1."""
    root = checkout(tmp_path, venv=False)
    done = serve_sh(root, str(tools(tmp_path / "tools")))
    assert done.returncode == 1, (done.returncode, done.stderr)
    assert "uv" in done.stderr, done.stderr


# ---------------------------------------------------------------- setup.sh (the install hook)

def node_arch() -> str:
    return {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine(), platform.machine())


NODE = 'case "$1" in -p) echo 1 ;; --version|-v) echo v22.99.0 ;; esac\n'
NPM = 'echo "$(pwd) $*" >>"$REC/npm"\ncase "$1" in --version|-v) echo 10.99.0 ;; esac\nexit 0\n'


def node_tarball(where: Path) -> tuple[str, bytes]:
    """A stand-in Node 22 release for this machine: (its file name, its bytes): bin/node, npm, npx."""
    name = f"node-v22.99.0-{platform.system().lower()}-{node_arch()}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for tool, body in (("node", NODE), ("npm", NPM), ("npx", "exit 0\n")):
            data = ("#!/bin/sh\n" + body).encode()
            info = tarfile.TarInfo(f"{name}/bin/{tool}")
            info.size, info.mode = len(data), 0o755
            tar.addfile(info, io.BytesIO(data))
    return f"{name}.tar.gz", buf.getvalue()


class Hook:
    """The web driver's install hook, as install.sh runs it, in a HOME of its own, with SANDBOX a
    checkout holding web/ alone, and a stand-in curl serving nodejs.org from `dist`."""

    def __init__(self, tmp: Path):
        self.tmp, self.home, self.rec, self.dist = tmp, tmp / "home", tmp / "rec", tmp / "dist"
        for d in (self.home, self.rec, self.dist, tmp / "checkout/web"):
            d.mkdir(parents=True)
        self.bin = tmp / "bin"
        # curl -fsSL URL: the file of that name in dist, else fail (as -f does on a 404).
        stub(self.bin / "curl", 'for u; do url=$u; done\necho "$url" >>"$REC/curl"\n'
                                'f="$DIST/${url##*/}"\n[ -f "$f" ] || exit 22\ncat "$f"\n')
        self.tools = tools(tmp / "tools")

    def release(self, good=True):
        name, data = node_tarball(self.dist)
        (self.dist / name).write_bytes(data)
        digest = hashlib.sha256(data if good else data + b"tampered").hexdigest()
        other = f"node-v22.99.0-{'darwin' if platform.system() != 'Darwin' else 'linux'}-{node_arch()}.tar.gz"
        (self.dist / "SHASUMS256.txt").write_text(f"{'0' * 64}  {other}\n{digest}  {name}\n")
        return name

    def run(self, yes=True, extra_path=None):
        env = {k: v for k, v in os.environ.items() if k not in ("SHELL", "INSTALL_YES") and not k.startswith("SANDBOX")}
        env.update({"HOME": str(self.home), "SANDBOX": str(self.tmp / "checkout"), "REC": str(self.rec),
                    "DIST": str(self.dist), "INSTALL_YES": "1" if yes else "0",
                    "PATH": ":".join([*([str(extra_path)] if extra_path else []), str(self.bin), str(self.tools)])})
        return subprocess.run(["bash", str(WEB / "setup.sh")], env=env, capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)


@pytest.fixture
def hook(tmp_path):
    return Hook(tmp_path)


def test_WEB_243_node_missing_with_yes_installs_node_22_into_local_node(hook):
    """WEB-243 (with SEC-78): no Node on PATH, install.sh given --yes: the hook downloads the current
    Node 22 from nodejs.org, which matches its SHA-256, installs it into ~/.local/node and links its
    node, npm and npx into ~/.local/bin; the pages are then built with it."""
    hook.release(good=True)
    done = hook.run(yes=True)
    assert done.returncode == 0, done.stdout + done.stderr
    urls = (hook.rec / "curl").read_text().split()
    assert any(u.startswith("https://nodejs.org/dist/latest-v22.x/") and u.endswith(".tar.gz") for u in urls), urls
    local = hook.home / ".local"
    for tool in ("node", "npm", "npx"):
        assert (local / "node/bin" / tool).is_file(), tool
        link = local / "bin" / tool
        assert link.is_symlink() and link.resolve() == (local / "node/bin" / tool).resolve(), tool
    assert any("ci" in line.split() for line in (hook.rec / "npm").read_text().splitlines())


def test_SEC_78_a_node_tarball_that_does_not_match_its_SHA_256_is_refused(hook):
    """SEC-78: the downloaded Node tarball does not match its SHA-256 in nodejs.org's SHASUMS256.txt:
    the hook stops with an error message and leaves nothing of it in ~/.local/node."""
    hook.release(good=False)
    done = hook.run(yes=True)
    assert done.returncode != 0, "the hook went on with a Node tarball that does not match its SHA-256"
    assert done.stderr.strip(), "no error message"
    node = hook.home / ".local/node"
    left = sorted(p.relative_to(node).as_posix() for p in node.rglob("*")) if node.exists() else []
    assert left == [], f"left in ~/.local/node: {left}"
    assert not (hook.home / ".local/bin/node").exists()
    assert not (hook.rec / "npm").exists(), "the pages were built with it"


def test_WEB_244_node_missing_without_yes_stops_naming_20_19_and_skip_web(hook):
    """WEB-244: no Node on PATH, install.sh not given --yes and no answer (stdin not a terminal): the
    hook stops with an error naming Node 20.19 and `--skip web`, downloading nothing."""
    hook.release(good=True)
    done = hook.run(yes=False)
    assert done.returncode != 0
    assert "20.19" in done.stderr and "--skip web" in done.stderr, done.stderr
    assert not (hook.home / ".local/node").exists()


def test_WEB_10_WEB_212_the_install_hook_builds_the_pages_with_npm_ci_and_npm_run_build(hook, tmp_path):
    """WEB-10, WEB-212: Node 20.19+ with npm on PATH: the install hook runs `npm ci` and then
    `npm run build` in web/, downloading no Node."""
    node = tmp_path / "node/bin"
    stub(node / "node", NODE)
    stub(node / "npm", NPM)
    done = hook.run(yes=True, extra_path=node)
    assert done.returncode == 0, done.stdout + done.stderr
    web = str((hook.tmp / "checkout/web").resolve())
    calls = [line.split() for line in (hook.rec / "npm").read_text().splitlines()]
    calls = [c[1:] for c in calls if c[0] == web and c[1:2] in (["ci"], ["run"])]
    assert [c[:2] if c[0] == "run" else c[:1] for c in calls] == [["ci"], ["run", "build"]], calls
    assert not (hook.rec / "curl").exists(), "Node was downloaded though one was there"
