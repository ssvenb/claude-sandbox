"""plugins/token-auth: which kinds it builds in and mints for, and its kinds' host and container
stages (github-app, gcp-service-account)."""
import os
import shutil

import pytest
from support.harness import REPO, checkout_with_origin, stage


def test_token_auth_sets_up_only_the_kinds_it_minted_for(sb):
    """No kinds: no gh login, no metadata server, nothing told; an unknown one is not sourced."""
    sb.stub("gh", f'echo "gh $*" >>{sb.tmp}/gh-calls\n')
    for kinds in ("", "gitlab"):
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


# --- token-auth: the kinds of token, and minting after every host stage ------------------------

SA = "sandbox@my-proj.iam.gserviceaccount.com"


SHOW = "ENABLED_PLUGINS=token-auth\nplugins_host_stage\nprintf '%s\\n' \"${CREDENTIALS[@]}\" \"${STAGE_AFTER_HOST[@]}\""


def test_token_auth_without_tokens_installs_and_mints_nothing(sb):
    run = sb.bash(SHOW + " ''").ok()
    assert run.builds == {"TOKEN_AUTH_KINDS": ""} and run.env == {} and run.spec == []
    assert run.out.strip() == ""  # no credential, nothing after the host stages


def test_token_auth_builds_in_and_sets_up_only_the_configured_kinds(sb):
    key = sb.tmp / "app.pem"
    key.write_text("k")
    run = sb.bash(SHOW, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.builds == {"TOKEN_AUTH_KINDS": "github-app gcp-service-account"}
    assert run.env["TOKEN_AUTH_KINDS"] == "github-app gcp-service-account"
    assert run.out.splitlines()[1:] == ["github-token 2400 github_auth_mint", "github-token-all 2400 github_auth_mint_all",
                                    "github-permissions 2400 github_auth_granted", "gcp-token 2400 gcp_auth_mint", "credentials_start"]
    run = sb.bash(SHOW, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.builds == {"TOKEN_AUTH_KINDS": "gcp-service-account"} and "github" not in run.out


def test_token_auth_mints_for_the_runs_repo_without_git_workspace(sb):
    """The repo a token is scoped to is the core's REPO_URL (the checkout's origin): token-auth
    needs no other plugin to have worked it out first."""
    origin = checkout_with_origin(sb)
    root = sb.tmp / "plugins"
    root.mkdir()
    shutil.copytree(REPO / "plugins/token-auth", root / "token-auth")
    mint = root / "token-auth/github-app/mint.py"
    mint.write_text('#!/bin/sh\necho "token for ${REPO_URL:-no repo} $*"\n')
    key = sb.tmp / "app.pem"
    key.write_text("k")
    run = sb.staged("ENABLED_PLUGINS=token-auth\nplugins_host_stage\nstage_run_after_host\n"
                    'cat "$CREDENTIALS_DIR/github-token" "$CREDENTIALS_DIR/github-token-all"',
                    PLUGIN_ROOT=root, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key).ok()
    assert run.out.splitlines()[-2:] == [f"token for {origin} ", f"token for {origin} --all"]
    assert any(m.endswith("/credentials:/run/credentials:ro") for m in run.mounts)


def test_gcp_service_account_registers_a_token_for_the_service_account(sb):
    run = sb.bash(SHOW, GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.env == {"TOKEN_AUTH_KINDS": "gcp-service-account", "GCP_SERVICE_ACCOUNT": SA, "GCP_PROJECT": "my-proj"}
    assert "gcp-token 2400 gcp_auth_mint" in run.out


def fake_minter(sb, body):
    fake = sb.tmp / "fake-kind"
    fake.mkdir()
    (fake / "mint.py").write_text("#!/bin/sh\n" + body)
    (fake / "mint.py").chmod(0o755)
    return fake


def test_gcp_service_account_mint_runs_the_minter_with_the_account(sb):
    fake = fake_minter(sb, 'echo "minted for $GCP_SERVICE_ACCOUNT"\n')
    run = sb.bash(f"ENABLED_PLUGINS=token-auth\nplugins_host_stage\nGCP_AUTH_DIR={fake}\ngcp_auth_mint",
                  GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.out.endswith(f"minted for {SA}\n")


def test_gcp_service_account_hands_the_credential_file_to_the_minter(sb):
    cred = sb.tmp / "wif.json"
    cred.write_text("{}")
    fake = fake_minter(sb, 'echo "minted from $GCP_CREDENTIAL_FILE"\n')
    run = sb.bash(f"ENABLED_PLUGINS=token-auth\nplugins_host_stage\nGCP_AUTH_DIR={fake}\ngcp_auth_mint",
                  GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE=str(cred)).ok()
    assert run.out.endswith(f"minted from {cred}\n")
    assert "GCP_CREDENTIAL_FILE" not in run.env


def test_gcp_service_account_unreadable_credential_file_fails(sb):
    sb.plugin("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE="/nope.json").dies("not readable")


@pytest.mark.parametrize("account, project, outcome", [
    ("me@gmail.com", None, "must be a service account email"),
    ("123-compute@developer.gserviceaccount.com", None, "a project."),
    ("123-compute@developer.gserviceaccount.com", "explicit", "explicit"),
    (SA, "override", "override"),
])
def test_gcp_service_account_account_and_project(sb, account, project, outcome):
    run = sb.plugin("token-auth", GCP_AUTH="data", GCP_SERVICE_ACCOUNT=account, GCP_PROJECT=project)
    if outcome in ("explicit", "override"):
        assert run.ok().env["GCP_PROJECT"] == outcome
    else:
        run.dies(outcome)


def test_github_app_needs_the_key_file(sb):
    sb.plugin("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=sb.tmp / "none.pem").dies(
        "has no private key yet: upload it in the sandbox settings")


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads any file")
def test_github_app_needs_a_key_file_its_user_can_read(sb):
    key = sb.tmp / "app.pem"
    key.write_text("k")
    key.chmod(0)
    sb.plugin("token-auth", GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key).dies("is not readable by")


def test_github_app_registers_a_token_and_never_passes_the_key(sb):
    key = sb.tmp / "app.pem"
    key.write_text("-----BEGIN RSA PRIVATE KEY-----\nsecret\n")
    run = sb.bash(SHOW, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key).ok()
    assert run.env == {"TOKEN_AUTH_KINDS": "github-app", "GH_ACCESS": "write", "GH_HOST": "github.com"}
    assert "github-token 2400 github_auth_mint" in run.out
    assert not any("secret" in a or str(key) in a for a in run.spec)
    run = sb.bash(SHOW, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key, GH_HOST="ghe.example.com", GH_USERNAME="bot").ok()
    assert run.env == {"TOKEN_AUTH_KINDS": "github-app", "GH_ACCESS": "write", "GH_HOST": "ghe.example.com", "GH_USERNAME": "bot"}


def test_github_app_mint_sees_the_repo_url_set_by_later_plugins(sb):
    key = sb.tmp / "app.pem"
    key.write_text("k")
    fake = fake_minter(sb, 'echo "$GH_APP_ID $GH_PRIVATE_KEY_FILE $GH_HOST $REPO_URL $GH_ACCESS"\n')
    run = sb.bash(f"ENABLED_PLUGINS=token-auth\nplugins_host_stage\nGITHUB_AUTH_DIR={fake}\n"
                  "REPO_URL=https://github.com/acme/w.git\ngithub_auth_mint",
                  GH_AUTH="coder", GH_APP_ID=7, GH_PRIVATE_KEY_FILE=key).ok()
    assert run.out.endswith(f"7 {key} github.com https://github.com/acme/w.git write\n")


@pytest.mark.parametrize("access, outcome", [("review", "review"), ("read", "read"), ("admin", "access must be write, merge, review or read")])
def test_github_app_token_access_is_the_roles_entrys(sb, access, outcome):
    """The role's github-app entry says what the repo token may do; the minter and the briefing get it."""
    key = sb.tmp / "app.pem"
    key.write_text("k")
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", "access": access}]}}})
    run = sb.staged(SHOW, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key)
    if outcome in ("review", "read"):
        assert run.ok().env["GH_ACCESS"] == outcome
    else:
        run.dies(outcome)


def github_entry(sb, **entry):
    key = sb.tmp / "app.pem"
    key.write_text("k")
    sb.config({"plugins": {"token-auth": {"tokens": [{"kind": "github-app", "auth": "coder", **entry}]}}})
    return sb.staged(SHOW, GH_AUTH="coder", GH_APP_ID=1, GH_PRIVATE_KEY_FILE=key)


def test_github_app_permissions_reach_the_minter(sb):
    """TOK-35: the role's permissions, as the minter takes them; its access stays for the briefing."""
    run = github_entry(sb, access="read", permissions={"contents": "write"}).ok()
    assert run.env["GH_ACCESS"] == "read"
    assert "github-permissions 2400 github_auth_granted" in run.out


@pytest.mark.parametrize("permissions, wrong", [
    ({"contents": "admin"}, "contents: admin"),
    ({"members": "read"}, "members: read"),
    (["contents"], "not a map"),
])
def test_github_app_permissions_that_are_none_are_refused(sb, permissions, wrong):
    """TOK-38: only repository permissions, read or write."""
    github_entry(sb, permissions=permissions).dies(wrong)


@pytest.mark.parametrize("entry, paths", [
    ({"allowedPaths": ["docs/**", ""]}, '["docs/**"]'),  # access write by default: contents write
    ({"access": "read", "allowedPaths": ["docs/**"]}, None),
    ({"permissions": {"contents": "write"}, "allowedPaths": ["a/*"]}, '["a/*"]'),
    ({"permissions": {"contents": "read"}, "allowedPaths": ["a/*"]}, None),
    ({"permissions": {}, "allowedPaths": ["a/*"]}, None),  # every box unticked: no contents to write
    ({}, None),
])
def test_github_app_hands_on_allowed_paths_only_with_contents_write(sb, entry, paths):
    """TOK-40: PUSH_PATHS, the core's, only where the token writes contents."""
    assert github_entry(sb, **entry).ok().env.get("PUSH_PATHS") == paths
