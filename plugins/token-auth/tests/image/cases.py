"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
import json
import subprocess

from support.image import boot, run_args

TOOLS = ["gcloud"]  # on the agent's PATH, or there


def test_token_auth_without_kinds_logs_nothing_in(image):
    b = boot(image, "token-auth", "cat /tmp/gh.log 2>/dev/null; echo done")
    assert b.out.splitlines() == ["done"] and "GCE_METADATA_HOST" not in b.env


def test_token_auths_github_app_has_no_container_side(image):
    """gh and git are the business of whoever asks for a token: token-auth's github-app kind logs nothing in."""
    b = boot(image, "token-auth", "cat /tmp/gh.log 2>/dev/null; echo done", TOKEN_AUTH_KINDS="github-app")
    assert b.out.splitlines() == ["done"]


def test_token_auth_gcp_service_account_serves_the_hosts_token_as_a_metadata_server(image):
    url = "http://$GCE_METADATA_HOST/computeMetadata/v1/instance/service-accounts/default/token"
    b = boot(image, "token-auth", f"curl -sf -H 'Metadata-Flavor: Google' {url}", TOKEN_AUTH_KINDS="gcp-service-account",
             GCP_SERVICE_ACCOUNT="sa@e2e-proj.iam.gserviceaccount.com", GCP_PROJECT="e2e-proj")
    token = json.loads(b.out)
    assert token["access_token"] == "ya29.e2e" and 0 < token["expires_in"] <= 3600
    assert b.env["CLOUDSDK_AUTH_ACCESS_TOKEN_FILE"] == "/run/credentials/gcp-token"
    assert b.env["CLOUDSDK_CORE_PROJECT"] == b.env["GOOGLE_CLOUD_PROJECT"] == "e2e-proj"
    assert "`sa@e2e-proj.iam.gserviceaccount.com` (project `e2e-proj`)" in b.briefing


def test_token_auth_gcp_service_account_without_a_token_fails_the_boot(image):
    cmd = ["docker", "run", "--rm", *run_args("token-auth", "", {"TOKEN_AUTH_KINDS": "gcp-service-account",
                                                                 "GCP_SERVICE_ACCOUNT": "sa@p.iam.gserviceaccount.com",
                                                                 "GCP_PROJECT": "p"}),
           "--entrypoint", "sh", image, "-c", "rm /run/credentials/gcp-token; exec /usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert done.returncode == 1 and "gcp-token is missing" in done.stderr
    assert "E2E-REPORT" not in done.stdout
