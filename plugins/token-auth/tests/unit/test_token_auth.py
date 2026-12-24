"""plugins/token-auth: which kinds it builds in and mints for, its host side (plugin.py: its hooks and
its token providers) and its container stage (gcp-service-account; github-app has none: gh and git
are the github plugin's)."""
import json
import os
import shutil

import pytest
from support.harness import REPO, stage

from interfaces.driver.host import run_jobs
from interfaces.plugin.host import api, plugins
from services.credentials.host.tokens import TokenError, answer
from common.host import Die


def test_token_auth_sets_up_only_the_kinds_it_minted_for(sb):
    """No kinds, or github-app alone (its container side is the github plugin's): no gh login, no
    metadata server, nothing told; an unknown one is not sourced."""
    sb.stub("gh", f'echo "gh $*" >>{sb.tmp}/gh-calls\n')
    for kinds in ("", "gitlab", "github-app"):
        run = stage(sb, "token-auth", TOKEN_AUTH_KINDS=kinds, PLUGIN_DIR=REPO / "plugins/token-auth")
        assert run.prompt == "" and not (sb.tmp / "gh-calls").exists()


def test_token_auth_gcp_service_account_starts_its_metadata_server_and_briefs_the_agent(sb):
    plugin = sb.tmp / "token-auth"
    shutil.copytree(REPO / "plugins/token-auth", plugin)
    (plugin / "gcp-service-account/bin/metadata.py").write_text(f"#!/bin/sh\necho \"$@\" > {sb.tmp}/argv\necho 4567\n")
    token = sb.tmp / "gcp-token"
    env = dict(GCP_SERVICE_ACCOUNT="sa@p.iam.gserviceaccount.com", GCP_PROJECT="p", PLUGIN_DIR=plugin, HOME=sb.home,
               TOKEN_AUTH_KINDS="gcp-service-account")
    sb.sh(f". {plugin}/agent-init.sh", GCP_TOKEN_FILE=token, **env).dies("gcp-token is missing")
    token.write_text("ya29.x")
    run = sb.sh(f". {plugin}/agent-init.sh; echo $GCE_METADATA_HOST $CLOUDSDK_AUTH_ACCESS_TOKEN_FILE", GCP_TOKEN_FILE=token, **env).ok()
    assert run.out.splitlines()[-1] == f"127.0.0.1:4567 {token}"
    assert (sb.tmp / "argv").read_text().split()[:6] == ["--token-file", str(token), "--account", env["GCP_SERVICE_ACCOUNT"], "--project", "p"]
    assert "`sa@p.iam.gserviceaccount.com` (project `p`)" in run.prompt and "127.0.0.1:4567" in run.prompt


# --- the host stage (plugin.py's on_start) ------------------------------------------------------------

SA = "sandbox@my-proj.iam.gserviceaccount.com"


@pytest.fixture
def root(sb):
    """A copy of the plugins, token-auth's minters stand-ins that say what they were handed."""
    root = sb.tmp / "plugins"
    root.mkdir()
    for p in (REPO / "plugins").iterdir():
        (root / p.name).symlink_to(p)
    (root / "token-auth").unlink()
    shutil.copytree(REPO / "plugins/token-auth", root / "token-auth")
    (root / "token-auth/github-app/mint.py").write_text(
        '#!/bin/sh\necho "gh${*:+ $*} $GH_APP_ID $GH_PRIVATE_KEY_FILE $GH_HOST $GH_ACCESS ${GH_PERMISSIONS:-none} ${REPO_URL:-norepo}"\n')
    (root / "token-auth/gcp-service-account/mint.py").write_text(
        '#!/bin/sh\necho "ya29 $GCP_SERVICE_ACCOUNT ${GCP_CREDENTIAL_FILE:-none}"\n')
    sb.roots(plugins_dir=root)  # the checkout's, for this test (SEC-28)
    return root


@pytest.fixture
def key(sb):
    key = sb.tmp / "app.pem"
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    return key


def gcp_minted(root, sb, **env):
    """What token-auth's timed credential gcp-token mints for a run of `env` (CRED-06: a job of the
    credentials service's, the run handed as a JobRun)."""
    [p] = [p for p in plugins.discover(root) if p.name == "token-auth"]
    [mint] = [fn for name, _, fn, _ in api.load(p, root).credentials if name == "gcp-token"]
    return mint(api.JobRun("token-auth", root / "token-auth", sb._env({k: str(v) for k, v in env.items()})))


def test_token_auth_declares_its_gcp_token_a_timed_credential_minted_only_for_a_service_account(root, sb):
    """CRED-06: gcp-token, every 40 minutes, a run's service account's token; None (no file) without one."""
    [p] = [p for p in plugins.discover(root) if p.name == "token-auth"]
    [(name, interval, _, timeout)] = api.load(p, root).credentials
    assert (name, interval, timeout) == ("gcp-token", 2400, 90)
    assert gcp_minted(root, sb) is None
    assert gcp_minted(root, sb, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA) == f"ya29 {SA} none"


def test_token_auth_without_tokens_installs_and_mints_nothing(hosted, root):
    """TOK-06."""
    s = hosted("token-auth")
    assert s.spec.build == ["--build-arg", "TOKEN_AUTH_KINDS="] and s.spec.entries == []


def test_token_auth_builds_in_and_sets_up_only_the_configured_kinds(hosted, root, key):
    """TOK-05: the kinds' tools; github-app's container side is none of token-auth's (it mints
    nothing for the run itself: whoever asks the token interface registers it)."""
    s = hosted("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA)
    assert s.spec.build == ["--build-arg", "TOKEN_AUTH_KINDS=github-app gcp-service-account"]
    assert [e for e in s.spec.entries if e.startswith("env:")] == [
        "env:TOKEN_AUTH_KINDS=github-app gcp-service-account", f"env:GCP_SERVICE_ACCOUNT={SA}", "env:GCP_PROJECT=my-proj"]
    s = hosted("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key)
    assert s.spec.build == ["--build-arg", "TOKEN_AUTH_KINDS=github-app"]


def test_github_app_never_passes_the_key(hosted, root, key):
    """TOK-59: nothing of the App's authentication reaches the container."""
    s = hosted("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key, GH_HOST="ghe.example.com")
    assert s.spec.entries == ["env:TOKEN_AUTH_KINDS=github-app"]


def test_a_github_app_entrys_old_username_is_no_field_and_fills_nothing(sb):
    """AUTH-16: git and gh authenticate as the App's bot, with the token alone; an entry still
    holding `username` is taken, its username ignored."""
    from interfaces.driver.host import auth
    file = sb.home / ".config/claude-sandbox/auth.json"
    file.parent.mkdir(parents=True)
    file.write_text(json.dumps({"coder": {"type": "github-app", "appId": "7", "username": "bot"}}))
    file.chmod(0o600)
    assert auth.types({})["github-app"]["optional"] == ("host",)
    found = {p.name: p for p in plugins.discover(REPO / "plugins")}
    env = {"HOME": str(sb.home), "GH_AUTH": "coder"}
    assert auth.apply_auth(env, [("token-auth", found["token-auth"].settings)]) == ["coder"]
    assert env["GH_APP_ID"] == "7" and not any("bot" in v for v in env.values())


def test_github_app_needs_the_key_file(hosted, root, sb, capfd):
    with pytest.raises(Die):
        hosted("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=sb.tmp / "none.pem")
    assert "Plugin 'token-auth': github-app authentication 'coder' has no private key yet: upload it in the sandbox settings." \
        in capfd.readouterr().err


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_github_app_needs_a_key_file_its_user_can_read(hosted, root, key, capfd):
    key.chmod(0)
    with pytest.raises(Die):
        hosted("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key)
    assert "is not readable by" in capfd.readouterr().err


def entry_run(sb, hosted, key, **entry):
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", **entry}]}}})
    return hosted("token-auth", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key)


@pytest.mark.parametrize("entry, wrong", [
    ({"access": "admin"}, "access must be write, merge, review or read (got: admin)"),
    ({"permissions": {"contents": "admin"}}, "(wrong: contents: admin)"),
    ({"permissions": {"members": "read"}}, "(wrong: members: read)"),
    ({"permissions": ["contents"]}, "not a map"),
])
def test_github_app_entries_that_are_none_are_refused(sb, hosted, root, key, capfd, entry, wrong):
    """TOK-38: only an access it knows, only repository permissions, read or write."""
    with pytest.raises(Die):
        entry_run(sb, hosted, key, **entry)
    assert wrong in capfd.readouterr().err


@pytest.mark.parametrize("entry, paths", [
    ({"allowedPaths": ["docs/**", ""]}, '["docs/**"]'),  # access write by default: contents write
    ({"access": "read", "allowedPaths": ["docs/**"]}, None),
    ({"permissions": {"contents": "write"}, "allowedPaths": ["a/*"]}, '["a/*"]'),
    ({"permissions": {"contents": "read"}, "allowedPaths": ["a/*"]}, None),
    ({"permissions": {}, "allowedPaths": ["a/*"]}, None),  # every box unticked: no contents to write
    ({}, None),
])
def test_github_app_hands_on_allowed_paths_only_with_contents_write(sb, hosted, root, key, entry, paths):
    """TOK-40: PUSH_PATHS, the core's, only where the token writes contents."""
    env = dict(e.removeprefix("env:").split("=", 1) for e in entry_run(sb, hosted, key, **entry).spec.entries if e.startswith("env:"))
    assert env.get("PUSH_PATHS") == paths


@pytest.mark.parametrize("entry, allowed, denied", [
    ({"deniedPaths": ["**/acceptance/**", ""]}, None, '["**/acceptance/**"]'),  # alone, access write by default
    ({"allowedPaths": ["docs/**"], "deniedPaths": ["docs/x/**"]}, '["docs/**"]', '["docs/x/**"]'),
    ({"access": "read", "deniedPaths": ["a/**"]}, None, None),
    ({"permissions": {"contents": "read"}, "deniedPaths": ["a/**"]}, None, None),
    ({"deniedPaths": []}, None, None),
])
def test_github_app_hands_on_denied_paths_only_with_contents_write(sb, hosted, root, key, entry, allowed, denied):
    """TOK-61: PUSH_DENIED_PATHS, the core's, only where the token writes contents."""
    env = dict(e.removeprefix("env:").split("=", 1) for e in entry_run(sb, hosted, key, **entry).spec.entries if e.startswith("env:"))
    assert (env.get("PUSH_PATHS"), env.get("PUSH_DENIED_PATHS")) == (allowed, denied)


def test_gcp_service_account_hands_the_credential_file_to_the_minter(hosted, root, sb):
    cred = sb.tmp / "wif.json"
    cred.write_text("{}")
    s = hosted("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE=str(cred))
    assert gcp_minted(root, sb, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE=cred) == f"ya29 {SA} {cred}"
    assert not any("GCP_CREDENTIAL_FILE" in e for e in s.spec.entries)


def test_gcp_service_account_unreadable_credential_file_fails(hosted, root, capfd):
    with pytest.raises(Die):
        hosted("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE="/nope.json")
    assert "is not readable" in capfd.readouterr().err


@pytest.mark.parametrize("account, project, outcome", [
    ("me@gmail.com", None, "must be a service account email"),
    ("123-compute@developer.gserviceaccount.com", None, "a project."),
    ("123-compute@developer.gserviceaccount.com", "explicit", "explicit"),
    (SA, "override", "override"),
])
def test_gcp_service_account_account_and_project(hosted, root, capfd, account, project, outcome):
    if outcome in ("explicit", "override"):
        s = hosted("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=account, GCP_PROJECT=project)
        assert f"env:GCP_PROJECT={outcome}" in s.spec.entries
    else:
        with pytest.raises(Die):
            hosted("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=account, GCP_PROJECT=project)
        assert outcome in capfd.readouterr().err


def test_what_a_minter_warns_of_is_shown_at_startup(hosted, root, sb, capfd):
    """#166, TOK-12: a minter that mints and says something besides (the App lacks a permission)
    is heard once, as the run starts, its credential minted all the same."""
    (root / "token-auth/gcp-service-account/mint.py").write_text('#!/bin/sh\necho "lacks checks: read" >&2\necho ya29\n')
    assert gcp_minted(root, sb, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA) == "ya29"
    assert capfd.readouterr().err.count("⚠️  token-auth: lacks checks: read\n") == 1  # the job's stderr: the service passes it on


def test_a_failing_gcp_mint_stops_the_run_with_what_the_minter_said(run_executor, hosted, root, sb):
    """TOK-11: the run stops with all the minter wrote to its standard error, its first line the
    credentials service's answer (SVC-46)."""
    (root / "token-auth/gcp-service-account/mint.py").write_text(
        '#!/bin/sh\necho "mint-gcp-token: no Google login" >&2\necho "run gcloud auth login" >&2\nexit 1\n')
    sb.own_checkout(plugins_dir=root)  # the mint job runs from the test's own checkout (SEC-28)
    s = hosted("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA)
    s.spec.state[api.OPEN]()  # the run on the credentials service, as runs.py opens every run's
    with pytest.raises(Die) as e:
        s.credentials.mint()  # its first mint, as runs.py has it after the host stages (TOK-09)
    assert "Could not mint credential 'gcp-token':\nmint-gcp-token: no Google login\nrun gcloud auth login" in str(e.value)


# --- the token providers ------------------------------------------------------------------------------

def tokens(sb, root, without_role, **env):
    """token-auth's providers, in the configuration sb.config wrote (a run's, or without a role), its
    authentication's variables as run.sh fills them (`env`)."""
    from interfaces.driver.host import config
    env = sb._env(env)
    project = config.load_project(env, without_role=without_role)
    config.apply_settings(env, project)
    env["PROJECT_CONFIG_JSON"] = json.dumps(project.config or {})
    [p] = [p for p in plugins.discover(root) if p.name == "token-auth"]
    return Provided(api.load(p, root), root, env, without_role)


class Provided:
    """token-auth's providers asked as the credentials service asks them (CRED-11): each mint handed
    its request in the configuration, its answer checked (tokens.answer); `reuse`, the last answer's
    reuse time (CRED-12)."""

    def __init__(self, loaded, root, env, without_role):
        self.api, self.root, self.env, self.without_role, self.reuse = loaded, root, env, without_role, None

    def request(self, kind, which):
        return run_jobs.request("token-auth", self.root / "token-auth", kind, which, self.env, self.without_role)

    def token(self, kind, which="repo"):
        for k, mint, _, answers in self.api.providers:
            if k != kind or which not in answers:
                continue
            try:
                said = run_jobs.provided(mint(self.request(kind, which)))
            except Exception as e:  # noqa: BLE001 - the job's failure, its message the service's
                raise TokenError("Plugin 'token-auth'", str(e)) from e
            token, self.reuse = answer("Plugin 'token-auth'", kind, which, said)
            return token
        return None

    def gives(self, kind):
        return any(k == kind and "repo" in answers and (gives is None or gives(self.request(kind, "repo")))
                   for k, _, gives, answers in self.api.providers)


APP = {"GH_APP_ID": "7", "GH_HOST": "github.com", "REPO_URL": "https://github.com/o/r"}


def test_github_app_provides_the_runs_three_tokens_from_its_roles_entry(sb, root, key):
    """TOK-21, TOK-33, TOK-60, TOK-04: the run's repo's token with its role's permissions, every
    repo's, what the first is granted; the token alone."""
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": "review"}],
                                          "hostTokens": [{"kind": "github-app", "auth": "poller", "access": "read"}]}}})
    t = tokens(sb, root, False, GH_PRIVATE_KEY_FILE=key, **APP)
    assert t.gives("github-app") and not t.gives("gcp-service-account")
    assert t.token("github-app") == f"gh 7 {key} github.com review none https://github.com/o/r"
    assert t.token("github-app", "all") == f"gh --all 7 {key} github.com review none https://github.com/o/r"
    assert t.token("github-app", "granted") == f"gh --granted 7 {key} github.com review none https://github.com/o/r"
    assert t.token("gcp-service-account") is None  # PLG-35: none of that kind here
    # Where its tokens are for, minting nothing: the authentication's host (a GitHub Enterprise Server's).
    (root / "token-auth/github-app/mint.py").write_text("#!/bin/sh\nexit 1\n")
    assert t.token("github-app", "host") == "github.com"
    assert tokens(sb, root, False, GH_PRIVATE_KEY_FILE=key, **{**APP, "GH_HOST": "ghe.example.com"}).token("github-app", "host") == "ghe.example.com"


def test_a_view_takes_the_groups_host_tokens_never_a_roles(sb, root, key):
    """TOK-54, TOK-55, TOK-56: without a role, the group's entry, its own permissions (default write);
    a role's entry never answers a view, nor a group's a run."""
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": "read"}],
                                          "hostTokens": [{"kind": "github-app", "auth": "poller", "permissions": {"issues": "read"}}]}}})
    t = tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP)
    assert t.token("github-app") == f'gh 7 {key} github.com write {{"issues": "read"}} https://github.com/o/r'
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    assert tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP).token("github-app") is None  # no hostTokens: none
    sb.config({"plugins": {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "poller"}]}}})
    assert tokens(sb, root, False, GH_PRIVATE_KEY_FILE=key, **APP).token("github-app") is None  # no tokens: none


def test_a_views_token_is_answered_with_a_reuse_time_of_40_minutes_and_kept_nowhere(sb, root, key):
    """TOK-73, TOK-58: a view's token is reused 40 minutes by the credentials service (its answer's
    reuse time); a run's, none (each request minted); token-auth keeps no token itself."""
    sb.config({"plugins": {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "poller"}]}}})
    t = tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP)
    assert t.token("github-app") and t.reuse == 2400
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}})
    run = tokens(sb, root, False, GH_PRIVATE_KEY_FILE=key, **APP)
    assert run.token("github-app") and run.reuse == 0
    assert not (sb.home / ".cache/claude-sandbox/token-auth").exists()


def test_a_failed_mint_answers_the_minters_complaint(sb, root, key):
    """PLG-36: its first line the reason, all of it the message (TOK-11)."""
    (root / "token-auth/github-app/mint.py").write_text(
        '#!/bin/sh\necho "mint-gh-token: POST /app/installations/1/access_tokens failed: HTTP 401" >&2\necho "GH_APP_ID must be" >&2\nexit 1\n')
    sb.config({"plugins": {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "poller"}]}}})
    with pytest.raises(TokenError) as e:
        tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP).token("github-app")
    assert e.value.reason == "mint-gh-token: POST /app/installations/1/access_tokens failed: HTTP 401"
    assert str(e.value).endswith("GH_APP_ID must be")
    assert not (sb.home / ".cache/claude-sandbox/token-auth").exists() or not list((sb.home / ".cache/claude-sandbox/token-auth").iterdir())


def test_a_wrong_host_tokens_entry_is_a_failed_mint_naming_it(sb, root, key):
    sb.config({"plugins": {"token-auth": {"hostTokens": [{"kind": "github-app", "auth": "poller", "access": "admin"}]}}})
    with pytest.raises(TokenError, match="access must be write, merge, review or read"):
        tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP).token("github-app")


def test_gcp_service_account_provides_its_token_and_never_one_for_another_request(sb, root):
    """Its one token, "repo": asked for a host (or another token), it is never asked, so it never
    hands its access token where a host name goes (#274 review)."""
    minted = sb.tmp / "minted"
    (root / "token-auth/gcp-service-account/mint.py").write_text(f'#!/bin/sh\necho x >>"{minted}"\necho "ya29 $GCP_SERVICE_ACCOUNT"\n')
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "gcp-service-account", "auth": "data"}]}}})
    t = tokens(sb, root, False, GCP_SERVICE_ACCOUNT=SA)
    assert [t.token("gcp-service-account", w) for w in ("host", "all", "granted")] == [None, None, None]
    assert not minted.exists()
    assert t.gives("gcp-service-account") and t.token("gcp-service-account") == f"ya29 {SA}"


@pytest.mark.parametrize("poll", [
    [{"kind": "github-app", "auth": "poller", "permissions": {"issues": "admin"}}],
    [{"kind": "github-app"}],  # no authentication: config.py takes no GH_AUTH from it
    [{"kind": "gcp-service-account", "auth": "g"}, {"kind": "github-app", "auth": "poller", "access": "all"}],
])
def test_a_malformed_host_tokens_entry_mints_nothing_and_names_it(sb, root, key, poll):
    """TOK-63: the view's token for a malformed hostTokens entry is a failure naming the entry."""
    sb.config({"plugins": {"token-auth": {"hostTokens": poll}}})
    at = f"hostTokens[{len(poll) - 1}]: "
    with pytest.raises(TokenError, match=at.replace("[", r"\[").replace("]", r"\]")):
        tokens(sb, root, True, GH_PRIVATE_KEY_FILE=key, **APP).token("github-app")


def test_a_malformed_tokens_entry_is_refused_naming_it(sb, hosted, root, key, capfd):
    """TOK-38: a run's refusal names its role's entry too."""
    with pytest.raises(Die):
        entry_run(sb, hosted, key, access="all")
    assert "tokens[0]: " in capfd.readouterr().err


def test_a_view_takes_the_well_formed_host_tokens_entries_a_run_refuses_a_malformed_one(sb):
    """TOK-63: without a role, a malformed entry fills nothing and the rest still do; a run's role's
    malformed entry stops it as before."""
    from interfaces.driver.host import config
    bad = [{"kind": "github-app"}, {"kind": "gcp-service-account", "auth": "g"}]
    sb.config({"plugins": {"token-auth": {"hostTokens": bad, "tokens": bad}}})
    env = sb._env({})
    config.apply_settings(env, config.load_project(env, without_role=True))
    assert env.get("GCP_AUTH") == "g" and "GH_AUTH" not in env
    env = sb._env({})
    with pytest.raises(Die, match=r"tokens\[0\]\.auth"):
        config.apply_settings(env, config.load_project(env, without_role=False))


def test_a_project_group_runs_repo_token_is_minted_as_every_repos(sb, root, key):
    """TOK-69, ORC-54 (TOK-21, TOK-35, TOK-36 not for it): a project group's run (its role orchestrates
    the group) with a repo: its repo token and what it is granted are minted as every repo's (--all),
    from the installation owning its repo (REPO_URL handed on)."""
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": "review"}]}}})
    t = tokens(sb, root, False, GH_PRIVATE_KEY_FILE=key, ORCHESTRATES="1", **APP)
    assert t.token("github-app") == f"gh --all 7 {key} github.com review none https://github.com/o/r"
    assert t.token("github-app", "all") == f"gh --all 7 {key} github.com review none https://github.com/o/r"
    assert t.token("github-app", "granted") == f"gh --granted --all 7 {key} github.com review none https://github.com/o/r"
