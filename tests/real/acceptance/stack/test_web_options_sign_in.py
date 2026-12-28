"""What install.sh takes, refuses and hands root's program of the web UI's Google sign-in, for step 5.10 of stage 5 (REQUIREMENTS.md › Web UI › Google sign-in: WEB-15, WEB-16, WEB-120, WEB-247, WEB-276, WEB-337, WEB-338; › Services › The services' containers: STK-28, STK-35;
› Installation and running: INST-55, INST-61, INST-161; SECURITY.md: INST-157, SEC-77, SEC-124), over a host of stand-ins (web_installing.py). ARCHITECTURE.md gives the option as `web: {sign_in: {…}}` and leaves open what the fields within are called: so what is looked for is each value, among those of `sign_in`. That the sign-in then runs by them, on a real
Docker and against a stand-in for Google: test_stack_web_sign_in.py."""
# ruff: noqa: F811  `own` is a fixture that comes from web_installing.py
import json
import os
import re

import pytest

from acceptance.installers import tree
from real.acceptance.stack.web_installing import built, flags, handed, ok, own, refused, said_of, web  # noqa: F401,F811  own: a fixture

pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="install.sh runs as a user that is not root")
HOST = "box.example.com"
SECRETS = {"OAUTH2_PROXY_CLIENT_ID": "the-clients-id.apps.example", "OAUTH2_PROXY_CLIENT_SECRET": "the-clients-secret", "OAUTH2_PROXY_COOKIE_SECRET": "0123456789abcdef0123456789abcdef"}


def values(what) -> list:
    """Every value in it that is no list and no object."""
    if isinstance(what, dict):
        return [v for its in what.values() for v in values(its)]
    return [v for its in what for v in values(its)] if isinstance(what, list) else [what]


def sign_in(user) -> list[str]:
    """The values of the sign-in's options, as text."""
    its = web(user)
    assert set(its) == {"sign_in"} and isinstance(its["sign_in"], dict), f"STK-28, INST-157: `web` has {sorted(its)}, not the sign-in alone"
    return [str(v) for v in values(its["sign_in"])]


@pytest.fixture
def tls(own):
    """A certificate's file and its key's: (paths, contents)."""
    files = own.tmp / "box.crt", own.tmp / "box.key"
    texts = "-----BEGIN CERTIFICATE-----\nof-the-box\n-----END CERTIFICATE-----\n", "-----BEGIN PRIVATE KEY-----\nof-the-box-alone\n-----END PRIVATE KEY-----\n"
    for file, text in zip(files, texts, strict=True):
        file.write_text(text)
        file.chmod(0o600)
    return files, texts


# --- what is handed over: WEB-15, WEB-16, WEB-337, WEB-338, INST-157 --------------------------------------------------------------------------------------------------------

def test_WEB_16_WEB_337_INST_157_the_sign_in_is_handed_over_in_the_place_of_an_address(own):
    """WEB-16, WEB-337, INST-157, STK-28: `--sign-in HOST` with the three variables set: `web` is the sign-in and nothing else, no address, port or ports for demos of the web server's: HOST, the port 4180, the domain levatioai.com and the three values, each as it is. The web server's image is built as ever."""
    ok(own.go("--sign-in", HOST, **SECRETS))
    its = sign_in(own)
    assert {HOST, "4180", "levatioai.com", *SECRETS.values()} <= set(its), f"WEB-16: {its}"
    assert "127.0.0.1" not in its and "8787" not in its, f"INST-157: {its}"
    assert built(own, "claude-sandbox-web-server"), "STK-34"


def test_WEB_16_its_port_and_domain_are_the_flags(own):
    """WEB-16: `--sign-in-port 4443 --sign-in-domain example.org`: these, and neither default."""
    ok(own.go("--sign-in", HOST, "--sign-in-port", "4443", "--sign-in-domain=example.org", **SECRETS))
    its = sign_in(own)
    assert {"4443", "example.org"} <= set(its) and not {"4180", "levatioai.com"} & set(its), f"WEB-16: {its}"


def test_WEB_276_WEB_338_the_certificate_and_its_key_are_handed_over_as_the_files_then_hold_them(own, tls):
    """WEB-276, WEB-338: `--tls-cert FILE --tls-key FILE`: what the two files hold is handed over; after the certificate was renewed the next run hands over the new one."""
    (cert, key), texts = tls
    given = ("--sign-in", HOST, "--tls-cert", str(cert), "--tls-key", str(key))
    ok(own.go(*given, **SECRETS))
    assert set(texts) <= set(sign_in(own)), f"WEB-338: {sign_in(own)}"
    cert.write_text(renewed := texts[0].replace("of-the-box", "renewed"))
    ok(own.go(*given, **SECRETS))
    assert renewed in sign_in(own) and texts[0] not in sign_in(own), "WEB-338: the certificate of before"


def test_WEB_338_SEC_124_no_secret_is_said_kept_in_the_home_or_on_a_command_line(own, tls):
    """WEB-338, SEC-124: the client's secret, the cookie's and the TLS key go to root's program alone: they are in no line install.sh prints, in no command it runs, in no file of the home, and in nothing the images are built from."""
    (cert, key), texts = tls
    done = ok(own.go("--sign-in", HOST, "--tls-cert", str(cert), "--tls-key", str(key), **SECRETS))
    secrets = [SECRETS["OAUTH2_PROXY_CLIENT_SECRET"], SECRETS["OAUTH2_PROXY_COOKIE_SECRET"], "of-the-box-alone"]
    assert all(any(s in v for v in sign_in(own)) for s in secrets), "the check itself: they are not handed over"
    said = done.stdout + done.stderr + "\n".join(done.log)
    assert not [s for s in secrets if s in said], "SEC-124: a secret is said, or on a command line"
    kept = [p for p, (what, _, _) in tree(own.home).items() if isinstance(what, bytes) and any(s.encode() in what for s in secrets)]
    assert not kept, f"SEC-124: a secret is kept in {kept}"
    others = json.dumps([a for a in own.stack.asked if a["op"] != "stack.up"]) + "".join(str(b["args"]) for b in own.stack.built)
    assert not [s for s in secrets if s in others or any(s.encode() in (t or b"") for b in own.stack.built for t in b["files"].values())], "SEC-124: a secret is in what an image is built from"
    assert not [s for s in secrets if s in json.dumps({k: v for k, v in handed(own).items() if k != "web"})], "SEC-124: a secret is among the other options"


def test_STK_28_SEC_122_the_flags_have_the_files_paths_and_nothing_that_is_a_secret(own, tls):
    """STK-28, INST-161, SEC-122, SEC-124: `flags` has the sign-in's flags as they were typed: HOST, the port, the domain, the flag of oauth2-proxy's, and of the certificate and its key the paths; what the two files hold is not in it, nor a value of the three variables."""
    (cert, key), texts = tls
    ok(own.go("--sign-in", HOST, "--sign-in-port", "4443", "--sign-in-domain", "example.org", "--sign-in-flag=--banner=hello", "--tls-cert", str(cert), "--tls-key", str(key), **SECRETS))
    its = flags(own)
    assert {HOST, "4443", "example.org", "--banner=hello", str(cert), str(key)} <= set(its), f"INST-161: {its}"
    assert {"sign-in", "sign-in-port", "sign-in-domain", "sign-in-flag", "tls-cert", "tls-key"} <= {t.lstrip("-") for t in its}, f"INST-161: {its}"
    wrong = [s for s in (*SECRETS.values(), "of-the-box", "PRIVATE KEY", "CERTIFICATE") if [t for t in its if s in t]]
    assert not wrong, f"SEC-122, SEC-124: in the flags: {wrong}"
    assert texts[1] in sign_in(own), "the check itself: the key is not handed over"


# --- WEB-120, SEC-77: oauth2-proxy's own flags --------------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("flags", [["--cookie-expire=1h"], ["--cookie-refresh=30m", "--prompt=select_account", "--banner=hello", "--footer=-", "--reverse-proxy=true", "--request-logging=false", "--auth-logging", "--standard-logging", "--silence-ping-logging"]], ids=["one", "each name"])
def test_WEB_120_SEC_77_the_flags_that_may_be_go_on(own, flags):
    """WEB-120, SEC-77: `--sign-in-flag`, repeated, with `--NAME=VALUE` of the ten names, `--NAME` alone of the last five: each is handed over as it is, the last one of a list too."""
    words = [w for n, f in enumerate(flags) for w in ([f"--sign-in-flag={f}"] if n % 2 else ["--sign-in-flag", f])]
    ok(own.go("--sign-in", HOST, *words, **SECRETS))
    its = sign_in(own)
    assert not [f for f in flags if f not in its], f"WEB-120: {its}"


# What would set the provider, who may sign in, where a request goes, the cookie or an address, or let a request through without a sign-in; any other flag there is; an allowed name in another form; no flag at all.
REFUSED = ["--provider=github", "--email-domain=*", "--upstream=http://127.0.0.1:22/", "--upstream-timeout=1s", "--cookie-name=x", "--cookie-domain=.example.org", "--cookie-secure=false", "--redirect-url=https://evil.example.org/", "--http-address=0.0.0.0:80", "--https-address=:443", "--skip-auth-regex=.*",
           "--skip-auth-route=GET=^/", "--trusted-ip=0.0.0.0/0", "--skip-jwt-bearer-tokens", "--authenticated-emails-file=/tmp/emails", "--whitelist-domain=.evil.example.org", "--pass-access-token=true", "--config=/tmp/x", "--alpha-config=/tmp/x", "--client-id=other", "--tls-cert-file=/x", "--ping-path=/api",
           "--api-route=^/api", "--htpasswd-file=/tmp/x", "--cookie-expire", "--prompt", "--banner", "--footer", "--cookie-refresh", "-cookie-expire=1h", "cookie-expire=1h", "--", "box", "--Cookie-Expire=1h", "--cookie_expire=1h"]


@pytest.mark.parametrize("flag", REFUSED)
def test_SEC_77_a_flag_that_may_not_be_stops_it_naming_it(own, flag):
    """SEC-77: exit status 1, naming the flag, with the stack as it was, though one before it may be."""
    refused(own, flag.split("=")[0], args=("--sign-in", HOST, "--sign-in-flag=--cookie-expire=1h", f"--sign-in-flag={flag}"), **SECRETS)


def test_SEC_77_the_first_that_may_not_be_is_named(own):
    """SEC-77: two flags it refuses: the message names the first."""
    refused(own, "--whitelist-domain", args=("--sign-in", HOST, "--sign-in-flag=--reverse-proxy", "--sign-in-flag=--whitelist-domain=.evil.example.org", "--sign-in-flag=--https-address=:443"), **SECRETS)


VARIABLES = ["OAUTH2_PROXY_PROVIDER", "OAUTH2_PROXY_EMAIL_DOMAINS", "OAUTH2_PROXY_UPSTREAMS", "OAUTH2_PROXY_SKIP_AUTH_ROUTES", "OAUTH2_PROXY_CLIENT_SECRET_FILE", "OAUTH2_PROXY_HTTP_ADDRESS", "OAUTH2_PROXY_COOKIE_EXPIRE", "OAUTH2_PROXY_REVERSE_PROXY", "OAUTH2_PROXY_ANYTHING"]


@pytest.mark.parametrize("name", VARIABLES)
def test_SEC_77_a_variable_of_oauth2_proxys_other_than_the_three_stops_it_naming_it(own, name):
    """SEC-77: with `--sign-in`, an `OAUTH2_PROXY_*` variable other than the three of WEB-16 in install.sh's environment, one of a flag that `--sign-in-flag` takes among them: exit status 1, naming it."""
    refused(own, name, args=("--sign-in", HOST), **SECRETS, **{name: "1h"})


def test_SEC_77_without_the_sign_in_such_a_variable_is_no_matter(own):
    """SEC-77 ("while `--sign-in` is given"): the same variable without `--sign-in`: install.sh goes on, on loopback, and hands nothing of it over."""
    ok(own.go(OAUTH2_PROXY_PROVIDER="github-of-mine", **SECRETS))
    assert "sign_in" not in web(own) and "github-of-mine" not in json.dumps(handed(own)) and SECRETS["OAUTH2_PROXY_CLIENT_SECRET"] not in json.dumps(handed(own))


# --- what stops it: WEB-247, WEB-338, INST-61, STK-35 ---------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("given", ["--tls-cert", "--tls-key"])
def test_WEB_247_one_of_the_two_files_alone_stops_it(own, tls, given):
    """WEB-247: exit status 1, naming the flag that is given."""
    refused(own, given, args=("--sign-in", HOST, given, str(tls[0][0])), **SECRETS)


@pytest.mark.parametrize("args", [("--sign-in-port", "4443"), ("--sign-in-domain", "example.org"), ("--sign-in-flag=--cookie-expire=1h",), ("--tls-cert", "@cert", "--tls-key", "@key")], ids=lambda a: a[0].split("=")[0])
def test_WEB_247_a_flag_of_the_sign_ins_without_it_stops_it_naming_it(own, tls, args):
    """WEB-247: `--sign-in-port`, `--sign-in-domain`, `--sign-in-flag`, or the certificate and its key, without `--sign-in`: exit status 1, naming it."""
    refused(own, args[0].split("=")[0], args=[{"@cert": str(tls[0][0]), "@key": str(tls[0][1])}.get(a, a) for a in args], **SECRETS)


@pytest.mark.parametrize("missing", sorted(SECRETS))
def test_WEB_338_a_variable_that_is_not_set_stops_it_naming_it(own, missing):
    """WEB-338: exit status 1, naming the variable, and no value of the others."""
    said = refused(own, missing, args=("--sign-in", HOST), **{k: v for k, v in SECRETS.items() if k != missing})
    assert not [v for v in SECRETS.values() if v in said], f"SEC-124: {said}"


@pytest.mark.parametrize("which", [0, 1], ids=["the certificate", "its key"])
@pytest.mark.parametrize("how", ["is not there", "cannot be read", "is a directory"])
def test_WEB_338_a_file_that_cannot_be_read_stops_it_naming_it(own, tls, which, how):
    """WEB-338: exit status 1, naming the file."""
    (cert, key), _ = tls
    file = (cert, key)[which]
    if how == "cannot be read":
        file.chmod(0)
    else:
        file.unlink()
        if how == "is a directory":
            file.mkdir()
    refused(own, str(file), args=("--sign-in", HOST, "--tls-cert", str(cert), "--tls-key", str(key)), **SECRETS)


@pytest.mark.parametrize("args", [("--bind", "127.0.0.1", "--sign-in", HOST), ("--sign-in", HOST, "--bind=127.0.0.1")], ids=["--bind first", "--sign-in first"])
def test_INST_61_bind_and_the_sign_in_exclude_each_other(own, args):
    """INST-61: both given, in either order: exit status 1, naming both, before anything is changed: nothing in the home, nothing asked of the broker that changes something."""
    before = tree(own.home)
    refused(own, "--bind", "--sign-in", args=args, **SECRETS)
    assert tree(own.home) == before and not [op for op in own.stack.ops() if op.startswith(("image.", "stack."))], f"INST-61: {own.stack.ops()}"


def test_STK_35_an_image_that_cannot_be_fetched_stops_it_with_what_roots_program_says(own):
    """STK-35: `stack.up` answers `failed`, naming the sign-in's image and why: install.sh says that and ends with exit status 1."""
    why = "the sign-in's image quay.io/oauth2-proxy/oauth2-proxy@sha256:" + "0" * 64 + " cannot be fetched: dial tcp: i/o timeout"
    own.stack.fails["stack.up"] = {"error": why}
    done = own.go("--sign-in", HOST, **SECRETS)
    assert done.returncode == 1 and why in done.stderr.rpartition("❌ install.sh: ")[2], f"STK-35: exit status {done.returncode}: {done.stderr[-1500:]}"


def test_INST_55_INST_26_the_web_driver_skipped_its_sign_in_is_ignored(own):
    """INST-55, INST-26: `--skip web` with `--sign-in` and none of the three variables set: said and ignored, exit status 0, and nothing of a sign-in is handed over."""
    done = ok(own.go("--skip", "web", "--sign-in", HOST))
    assert said_of(done, "--sign-in") and "web" in (handed(own).get("without") or ()) and "sign_in" not in json.dumps(handed(own)), f"INST-55: {handed(own)}"


# --- INST-161 ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

def test_INST_161_INST_157_a_run_without_it_says_what_is_left_out_and_puts_the_web_ui_back_on_loopback(own, tls):
    """INST-161, INST-109: a run with the sign-in, its port, its domain, a flag, a certificate and its key, then a plain one: a line for each with its value, that it is to be given again; no secret in any; the web UI is on loopback, without a sign-in."""
    (cert, key), texts = tls
    own.stack.secrets = {*SECRETS.values(), *texts}
    ok(own.go("--sign-in", HOST, "--sign-in-port", "4443", "--sign-in-domain", "example.org", "--sign-in-flag=--banner=hello", "--tls-cert", str(cert), "--tls-key", str(key), **SECRETS))
    done = ok(own.go())
    for flag, value in (("--sign-in", HOST), ("--sign-in-port", "4443"), ("--sign-in-domain", "example.org"), ("--sign-in-flag", "--banner=hello"), ("--tls-cert", str(cert)), ("--tls-key", str(key))):
        lines = [ln for ln in said_of(done, flag, value) if re.search(r"\bagain\b", ln)]
        assert len(lines) == 1, f"INST-161: not one line for {flag} {value}: {lines}\n{done.stdout[-2000:]}{done.stderr[-800:]}"
    assert not [v for v in (*SECRETS.values(), "of-the-box-alone") if v in done.stdout + done.stderr], "INST-161: a secret is said"
    its = web(own)
    assert (its.get("address"), its.get("port")) == ("127.0.0.1", 8787) and "sign_in" not in its, f"INST-109: {its}"
