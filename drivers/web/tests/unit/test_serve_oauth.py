"""drivers/web/serve-oauth.py: what it lets oauth2-proxy be told (SEC-77's allowlist), its TLS options
(WEB-276, WEB-247), and in which order it refuses."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("serve_oauth", Path(__file__).parents[2] / "serve-oauth.py")
serve_oauth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve_oauth)


@pytest.mark.parametrize("rest, name", [
    (["--provider=github"], "--provider"), (["--cookie-expire=1h", "--upstream", "file:///etc/"], "--upstream"),
    (["--skip-jwt-bearer-tokens"], "--skip-jwt-bearer-tokens"), (["--http-address="], "--http-address"),
    (["--config=/tmp/x"], "--config"), (["--redeem-url=https://evil"], "--redeem-url"),
    (["--cookie-expire"], "--cookie-expire"), (["--cookie-expire", "1h"], "--cookie-expire"),
    (["box"], "box"), (["--"], "--"), (["-prompt=x"], "-prompt"),
    (["--reverse-proxy", "--htpasswd-file=/x", "--https-address=:443"], "--htpasswd-file"),
])
def test_the_first_flag_not_allowed_after_the_double_dash_is_named(rest, name):
    assert serve_oauth.refused(rest, {}) == name


@pytest.mark.parametrize("name", ["OAUTH2_PROXY_PROVIDER", "OAUTH2_PROXY_HTTP_ADDRESS", "OAUTH2_PROXY_CONFIG",
                                  "OAUTH2_PROXY_TLS_CERT_FILE", "OAUTH2_PROXY_ANYTHING"])
def test_a_variable_not_allowed_is_named_even_empty(name):
    assert serve_oauth.refused([], {name: ""}) == name


def test_the_allowed_flags_and_their_variables_and_the_three_pass():
    rest = [f"--{flag}=x" for flag in serve_oauth.ALLOWED] + [f"--{flag}" for flag in serve_oauth.SWITCHES]
    env = dict.fromkeys(serve_oauth.SECRETS, "x") | dict.fromkeys(map(serve_oauth.variable, serve_oauth.ALLOWED), "1")
    assert serve_oauth.refused(rest, env | {"PATH": "/bin"}) == ""
    assert serve_oauth.variable("silence-ping-logging") == "OAUTH2_PROXY_SILENCE_PING_LOGGING"


def test_the_refusal_comes_after_the_arguments_and_before_oauth2_proxy_is_looked_for(monkeypatch, capsys):
    monkeypatch.setattr(serve_oauth.shutil, "which", lambda _: pytest.fail("looked for oauth2-proxy first"))
    assert serve_oauth.main(["--bogus"]) == 2 and "--bogus" in capsys.readouterr().err
    assert serve_oauth.main(["--host", "box.example.com", "--", "--provider", "github"]) == 2
    assert "--provider" in capsys.readouterr().err


def test_tls_cert_and_key_are_taken_together():
    opts, rest = serve_oauth.parse(["--host", "h", "--tls-cert", "c", "--tls-key", "k", "--", "--prompt=x"])
    assert (opts["tls-cert"], opts["tls-key"], rest) == ("c", "k", ["--prompt=x"])
    for one in (["--tls-cert", "c"], ["--tls-key", "k"]):
        assert "--tls-cert" in serve_oauth.parse(["--host", "h", *one])
    assert "--tls-key" in serve_oauth.parse(["--host", "h", "--tls-key"])


class Started(Exception):
    pass


def proxy_argv(monkeypatch, argv):
    """The oauth2-proxy command line main() starts (the server's start stood in for)."""
    started = []
    monkeypatch.setattr(serve_oauth.shutil, "which", lambda _: "/bin/oauth2-proxy")
    for name in serve_oauth.SECRETS:
        monkeypatch.setenv(name, "x")

    def popen(cmd, env):
        started.append(cmd)
        if cmd[0] == "oauth2-proxy":
            raise Started
        return type("Child", (), {"pid": -1, "poll": lambda self: 0})()
    monkeypatch.setattr(serve_oauth.subprocess, "Popen", popen)
    with pytest.raises(Started):
        serve_oauth.main(argv)
    return started[-1]


def test_with_tls_files_oauth2_proxy_serves_https_alone(monkeypatch):
    cmd = proxy_argv(monkeypatch, ["--host", "h", "--port", "443", "--tls-cert", "/c", "--tls-key", "/k"])
    assert {"--https-address=0.0.0.0:443", "--tls-cert-file=/c", "--tls-key-file=/k"} <= set(cmd)
    http = [a for a in cmd if a.startswith("--http-address=")]
    assert http[-1] == "--http-address=", cmd


def test_without_tls_files_oauth2_proxy_serves_plain_http(monkeypatch):
    cmd = proxy_argv(monkeypatch, ["--host", "h"])
    assert "--http-address=0.0.0.0:4180" in cmd and not any(a.startswith("--https-address") for a in cmd)


@pytest.mark.parametrize("argv", [["--host", "h"], ["--host", "h", "--", "--cookie-expire=1h"]])
def test_oauth2_proxy_waits_200s_for_the_server(monkeypatch, argv):
    """WEB-300: serve-oauth.py's own --upstream-timeout=200s, the last word on it."""
    cmd = proxy_argv(monkeypatch, argv)
    assert [a for a in cmd if a.startswith("--upstream-timeout")] == ["--upstream-timeout=200s"]
