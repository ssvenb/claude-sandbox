"""token-auth's host side: the tokens list run.sh resolves into one variable per kind
(src/interfaces/driver/host/config.py). Its kinds' host stages are in test_token_auth.py, beside
this; what mints and refreshes their tokens is the credentials service (src/services/credentials)."""
import json
import re

import pytest
from support.harness import REPO, driver

from interfaces.driver.host import auth, config
from interfaces.plugin.host import plugins

# --- the tokens list: one variable per kind ---------------------------------------------------------

def tokens(sb, value, **env):
    """The variables the tokens set, which the role assigns the project's group, or the refusal's message."""
    sb.config({"plugins": {"token-auth": {"tokens": value}}})
    env = sb._env(env)
    try:
        config.apply_settings(env, config.load_project(env))
    except driver.Die as e:
        return f"❌ {e}"
    return {k: env[k] for k in ("GH_AUTH", "GCP_AUTH") if k in env}


def test_each_token_names_the_authentication_of_its_kind(sb):
    assert tokens(sb, []) == {}
    assert tokens(sb, [{"kind": "github-app", "auth": "coder"}]) == {"GH_AUTH": "coder"}
    assert tokens(sb, [{"kind": "gcp-service-account", "auth": "data"}, {"kind": "github-app", "auth": "coder"}]) \
        == {"GH_AUTH": "coder", "GCP_AUTH": "data"}


def test_set_still_swaps_a_kinds_authentication(sb):
    """A run may take another App with --set GH_AUTH=reviewer: the variable is a setting's."""
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    env = sb._env({})
    config.apply_settings(env, config.load_project(env), {"GH_AUTH": "reviewer"})
    assert env["GH_AUTH"] == "reviewer"


@pytest.mark.parametrize("value, message", [
    ({"kind": "github-app"}, r"tokens must be a list of \{kind, auth\} entries"),  # the role's, for the group
    (["coder"], r"tokens\[0\] must be an object"),
    ([{"kind": "gitlab", "auth": "x"}], r"tokens\[0\]\.kind must be one of: github-app, gcp-service-account"),
    ([{"kind": "github-app"}], r"tokens\[0\]\.auth must name one of your github-app authentications"),
    ([{"kind": "github-app", "auth": "a"}, {"kind": "github-app", "auth": "b"}],
     r"tokens\[1\]: a second github-app entry; there is one of each kind at most"),
])
def test_a_malformed_tokens_list_is_refused(sb, value, message):
    assert re.search(message, tokens(sb, value)), tokens(sb, value)


def test_a_tokens_authentication_must_be_of_its_kind(sb):
    """The entry fills the kind's variables (GH_APP_ID, …) only if it is one: else the run stops."""
    file = sb.home / ".config/claude-sandbox/auth.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"data": {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"}}))
    file.chmod(0o600)
    found = {p.name: p for p in plugins.discover(REPO / "plugins")}
    env = {"HOME": str(sb.home), "SANDBOX_SETTINGS_DIR": "/settings", "ENTERED_HERE": str(file.parent), "GH_AUTH": "data"}
    with pytest.raises(driver.Die, match="token-auth: GH_AUTH=data: Authentication 'data' in .* is a gcp-service-account, not a github-app"):
        auth.apply_auth(env, [("token-auth", found["token-auth"].settings)])
    env = {**env, "GH_AUTH": "", "GCP_AUTH": "data"}
    assert auth.apply_auth(env, [("token-auth", found["token-auth"].settings)]) == ["data"]
    assert env["GCP_SERVICE_ACCOUNT"] == "sa@p.iam.gserviceaccount.com" and env["GCP_CREDENTIAL_FILE"] == "/settings/auth-files/data/credential"  # USR-12

