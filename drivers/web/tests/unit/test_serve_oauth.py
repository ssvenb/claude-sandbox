"""drivers/web/serve-oauth.py: what it refuses to let oauth2-proxy be told (SEC-77), and in which order."""
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("serve_oauth", Path(__file__).parents[2] / "serve-oauth.py")
serve_oauth = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve_oauth)


@pytest.mark.parametrize("rest, name", [
    (["--provider=github"], "--provider"), (["--cookie-expire=1h", "--upstream", "file:///etc/"], "--upstream"),
    (["--skip-jwt-bearer-tokens"], "--skip-jwt-bearer-tokens"), (["--trusted-ip=0.0.0.0/0"], "--trusted-ip"),
])
def test_a_flag_it_sets_itself_after_the_double_dash_is_named(rest, name):
    assert serve_oauth.overridden(rest, {}) == name


@pytest.mark.parametrize("name", sorted(serve_oauth.LOCKED.values()))
def test_a_variable_that_overrides_what_it_sets_is_named(name):
    assert serve_oauth.overridden([], {name: "x"}) == name


def test_other_flags_and_the_three_variables_pass():
    env = dict.fromkeys(serve_oauth.SECRETS, "x") | {"OAUTH2_PROXY_COOKIE_EXPIRE": "1h"}
    assert serve_oauth.overridden(["--cookie-expire=1h", "--skip-provider-button"], env) == ""


def test_the_refusal_comes_after_the_arguments_and_before_oauth2_proxy_is_looked_for(monkeypatch, capsys):
    monkeypatch.setattr(serve_oauth.shutil, "which", lambda _: pytest.fail("looked for oauth2-proxy first"))
    assert serve_oauth.main(["--bogus"]) == 2 and "--bogus" in capsys.readouterr().err
    assert serve_oauth.main(["--host", "box.example.com", "--", "--provider", "github"]) == 2
    assert "--provider" in capsys.readouterr().err


def test_an_empty_http_address_that_only_turns_plain_http_off_passes():
    """SEC-77 (#411): the box's unit runs oauth2-proxy on HTTPS alone with `--http-address=`."""
    assert serve_oauth.overridden(["--https-address=0.0.0.0:443", "--http-address="], {}) == ""
    assert serve_oauth.overridden(["--http-address=0.0.0.0:80"], {}) == "--http-address"
    assert serve_oauth.overridden([], {"OAUTH2_PROXY_HTTP_ADDRESS": ""}) == "OAUTH2_PROXY_HTTP_ADDRESS"
