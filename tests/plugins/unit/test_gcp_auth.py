"""plugins/gcp-auth: its host stage (the token it registers) and its container stage."""
import shutil

import pytest
from support.harness import REPO


def test_gcp_auth_starts_its_metadata_server_and_briefs_the_agent(sb):
    plugin = sb.tmp / "gcp-auth"
    shutil.copytree(REPO / "plugins/gcp-auth", plugin)
    (plugin / "bin/metadata.py").write_text(f"#!/bin/sh\necho \"$@\" > {sb.tmp}/argv\necho 4567\n")
    token = sb.tmp / "gcp-token"
    env = dict(GCP_SERVICE_ACCOUNT="sa@p.iam.gserviceaccount.com", GCP_PROJECT="p", PLUGIN_DIR=plugin, HOME=sb.home)
    sb.sh(f". {plugin}/agent-init.sh", GCP_TOKEN_FILE=token, **env).dies("gcp-token is missing")
    token.write_text("ya29.x")
    run = sb.sh(f". {plugin}/agent-init.sh; echo $GCE_METADATA_HOST $CLOUDSDK_AUTH_ACCESS_TOKEN_FILE", GCP_TOKEN_FILE=token, **env).ok()
    assert run.out.splitlines()[-1] == f"127.0.0.1:4567 {token}"
    assert (sb.tmp / "argv").read_text().split()[:6] == ["--token-file", str(token), "--account", env["GCP_SERVICE_ACCOUNT"], "--project", "p"]
    assert "`sa@p.iam.gserviceaccount.com` (project `p`)" in run.prompt and "127.0.0.1:4567" in run.prompt


# --- gcp-auth ------------------------------------------------------------------------------

SA = "sandbox@my-proj.iam.gserviceaccount.com"


def test_gcp_auth_registers_a_token_for_the_service_account(sb):
    run = sb.bash("ENABLED_PLUGINS=gcp-auth\nplugins_host_stage\nprintf '%s\\n' \"${CREDENTIALS[@]}\"",
                  GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.env == {"GCP_SERVICE_ACCOUNT": SA, "GCP_PROJECT": "my-proj"}
    assert "gcp-token 2400 gcp_auth_mint" in run.out


def test_gcp_auth_mint_runs_the_minter_with_the_account(sb):
    fake = sb.tmp / "fake-plugin"
    (fake / "host").mkdir(parents=True)
    (fake / "host/mint-gcp-token.py").write_text('#!/bin/sh\necho "minted for $GCP_SERVICE_ACCOUNT"\n')
    (fake / "host/mint-gcp-token.py").chmod(0o755)
    run = sb.bash(f"ENABLED_PLUGINS=gcp-auth\nplugins_host_stage\nGCP_AUTH_DIR={fake}\ngcp_auth_mint",
                  GCP_SERVICE_ACCOUNT=SA).ok()
    assert run.out.endswith(f"minted for {SA}\n")


def test_gcp_auth_hands_the_credential_file_to_the_minter(sb):
    cred = sb.tmp / "wif.json"
    cred.write_text("{}")
    fake = sb.tmp / "fake-plugin"
    (fake / "host").mkdir(parents=True)
    (fake / "host/mint-gcp-token.py").write_text('#!/bin/sh\necho "minted from $GCP_CREDENTIAL_FILE"\n')
    (fake / "host/mint-gcp-token.py").chmod(0o755)
    run = sb.bash(f"ENABLED_PLUGINS=gcp-auth\nplugins_host_stage\nGCP_AUTH_DIR={fake}\ngcp_auth_mint",
                  GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE=str(cred)).ok()
    assert run.out.endswith(f"minted from {cred}\n")
    assert "GCP_CREDENTIAL_FILE" not in run.env


def test_gcp_auth_unreadable_credential_file_fails(sb):
    sb.plugin("gcp-auth", GCP_SERVICE_ACCOUNT=SA, GCP_CREDENTIAL_FILE="/nope.json").dies("not readable")


@pytest.mark.parametrize("account, project, outcome", [
    ("me@gmail.com", None, "must be a service account email"),
    ("123-compute@developer.gserviceaccount.com", None, "a project."),
    ("123-compute@developer.gserviceaccount.com", "explicit", "explicit"),
    (SA, "override", "override"),
])
def test_gcp_auth_account_and_project(sb, account, project, outcome):
    run = sb.plugin("gcp-auth", GCP_SERVICE_ACCOUNT=account, GCP_PROJECT=project)
    if outcome in ("explicit", "override"):
        assert run.ok().env["GCP_PROJECT"] == outcome
    else:
        run.dies(outcome)
