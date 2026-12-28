"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth, its gcp-service-account kind: the token
minted on the host (TOK-28, token-auth's own minter against the stand-in for Google), and the container's
ambient Google identity (TOK-29, TOK-30, TOK-31: token-auth's container stage, sourced as the boot
sources it, its metadata server real)."""
import json
import subprocess
import sys

import pytest
from support.harness import REPO
from acceptance import entered
from acceptance.google_stub import IAM, OAUTH, PROVIDER, Google, account_of
from acceptance.services import settings_of

SA = "sandbox@proj.iam.gserviceaccount.com"


@pytest.fixture
def google(sb, github_api, credentials_service):
    """The stand-in for Google (acceptance/google_stub.py); GitHub's certificate authority beside its own in what the services trust."""
    made = Google(sb.tmp / "google")
    made.ca.write_text(made.ca.read_text() + github_api.ca.read_text())
    credentials_service.extra.update(made.env, NO_PROXY="localhost,127.0.0.1", no_proxy="localhost,127.0.0.1")
    sb.env.update(credentials_service.extra)
    yield made
    made.close()


def data(sb, credential=None, account=SA) -> None:
    """The authentication "data", and its uploaded credentialFile."""
    file = settings_of(sb) / "auth.json"
    file.write_text(json.dumps({**json.loads(file.read_text()), "data": {"type": "gcp-service-account", "serviceAccount": account}}))
    if credential is not None:
        place = settings_of(sb) / "auth-files/data/credential"
        place.parent.mkdir(parents=True)
        place.write_text(json.dumps(credential))


def registered(sb, google) -> None:
    state = entered.ok(entered.google(sb.home), "AUTH-37")
    google.register(state["issuer"], state["key_sets"][0])
    entered.ok(entered.google(sb.home, provider=PROVIDER), "AUTH-38")


def minted(run) -> str:
    """The token that a run with a gcp-service-account entry gets of the token interface: the one kept as its gcp-token is of the same account."""
    done = run.ok(run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}), PROBE_ASK="gcp-service-account:repo"))
    said = run.answer(done, "repo", "gcp-service-account")
    assert "token" in said, f"TOK-28: {said}"
    assert account_of(done.seen["files"]["gcp-token"]["text"].strip()) == account_of(said["token"])
    return said["token"]


@pytest.mark.parametrize("whose", ["the account's own key", "another account's key", "a login"])
def test_TOK_28_a_gcp_token_is_minted_for_the_authentications_service_account_with_its_credential_file(run, sb, google, whose):
    """TOK-28: answered through the token interface, and the run's gcp-token minted as well: an hour's access token for the service account, with the authentication's credentialFile, of whichever type: it
    has the credential act as the service account, or goes by it directly where it is that account's own."""
    if whose == "the account's own key":
        by, credential = SA, google.key_file(SA)
    elif whose == "another account's key":
        by, credential = "minter@proj.iam.gserviceaccount.com", google.key_file("minter@proj.iam.gserviceaccount.com")
    else:
        by, credential = "a.user@example.com", google.login_file()
    google.creators[by] = {SA}
    data(sb, credential)
    assert account_of(minted(run)) == SA
    assert {a["by"] for a in google.access if a["account"] == SA} == {by}, f"TOK-28: {google.access}"
    assert whose != "the account's own key" or not google.requests(IAM), "TOK-28: the account was made to act as itself"
    assert all(json.loads(r["body"]).get("lifetime") == "3600s" for r in google.requests(IAM) if r["path"].endswith(":generateAccessToken"))


def test_TOK_28_a_gcp_token_is_minted_on_the_sandboxs_own_identity(run, sb, google):
    """TOK-28, USR-12: without a credentialFile the authentication is on the sandbox's own identity: the token is had with the one signed for the entry "data"."""
    data(sb)
    registered(sb, google)
    google.grant(SA, "data")
    assert account_of(minted(run)) == SA
    assert set(google.subjects()) == {"data"} and not google.requests(OAUTH)


def test_TOK_28_USR_04_a_projects_view_mints_on_the_sandboxs_own_identity_too(run, sb, google):
    """TOK-28, USR-04: code without a run (the project's view) has the credential from the stack's executor."""
    data(sb)
    registered(sb, google)
    google.grant(SA, "data")
    said, answers = run.view(run.tokens(**{"token-auth": {"hostTokens": [{"kind": "gcp-service-account", "auth": "data"}]}}), PROBE_ASK="gcp-service-account:repo")
    assert [account_of(a["token"] or "") for a in answers] == [SA], f"TOK-28: {answers} {said['notes']}"


def test_TOK_28_a_failed_gcp_mint_is_answered_as_failed_with_the_minters_first_line(run, sb, google):
    """TOK-28, PLG-36: a credential that has ended: the view says why in one line."""
    data(sb, {**google.login_file(), "refresh_token": "1//ended"})
    said, answers = run.view(run.tokens(**{"token-auth": {"hostTokens": [{"kind": "gcp-service-account", "auth": "data"}]}}), PROBE_ASK="gcp-service-account:repo")
    assert answers == [{"kind": "gcp-service-account", "which": "repo", "token": None}]
    [note] = [n for n in said["notes"] if "no gcp-service-account token" in n]
    assert "mint-gcp-token:" in note and "\n" not in note


def test_TOK_75_AUTH_16_a_google_authentication_names_its_service_account():
    """TOK-75, AUTH-16: the type gcp-service-account requires `serviceAccount`; `project` and `credentialFile` are optional."""
    declared = json.loads((REPO / "plugins/token-auth/plugin.json").read_text())["authTypes"]["gcp-service-account"]
    assert declared["required"] == ["serviceAccount"] and set(declared["optional"]) == {"project", "credentialFile"} and declared["secrets"] == [], f"TOK-75: {declared}"


# --- the container: the service account as its ambient Google identity -----------------------------

CLIENT = """
import google.auth, google.auth.transport.requests, os, sys
creds, project = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
creds.refresh(google.auth.transport.requests.Request())
print(type(creds).__module__, creds.token, project, getattr(creds, "service_account_email", ""))
"""


def test_TOK_29_TOK_30_TOK_31_the_service_account_is_the_containers_ambient_google_identity(sb):
    token = sb.tmp / "gcp-token"
    token.write_text("ya29.first")
    client = sb.tmp / "client.py"
    client.write_text(CLIENT)
    env = dict(TOKEN_AUTH_KINDS="gcp-service-account", PLUGIN_DIR=REPO / "plugins/token-auth", HOME=sb.home,
               GCP_SERVICE_ACCOUNT=SA, GCP_PROJECT="proj", GCP_TOKEN_FILE=token, GOOGLE_APPLICATION_CREDENTIALS="",
               CLOUDSDK_CONFIG=sb.tmp / "gcloud")
    after = (f'"{sys.executable}" {client}\nprintf "%s\\n" "ya29.second" >{token}\n"{sys.executable}" {client}\n'
             'env | grep -E "^(GCE_METADATA_HOST|CLOUDSDK_AUTH_ACCESS_TOKEN_FILE|CLOUDSDK_CORE_PROJECT)=" | sort\n'
             'echo "emulators: $(env | grep -c "EMULATOR" || true)"\n'
             'echo "port: ${GCE_METADATA_HOST##*:}"\n')
    try:
        done = sb.sh(f". {REPO}/plugins/token-auth/agent-init.sh\n{after}", **env).ok()
    finally:
        subprocess.run(["pkill", "-f", f"metadata.py --token-file {token}"], check=False)
    lines = done.out.splitlines()
    first, second = [line.split() for line in lines if line.startswith("google.auth.compute_engine")]
    # TOK-29, TOK-31: the client library finds the token itself, through the stand-in metadata server
    # on a loopback port, with no emulator variable; each ask reads the token afresh.
    assert first[1:3] == ["ya29.first", "proj"] and second[1:3] == ["ya29.second", "proj"]
    assert f"CLOUDSDK_AUTH_ACCESS_TOKEN_FILE={token}" in lines  # TOK-30: gcloud reads the file each call
    host = [line for line in lines if line.startswith("GCE_METADATA_HOST=")][0].split("=", 1)[1]
    assert host.startswith("127.0.0.1:") and int(host.split(":")[1]) > 0
    assert "emulators: 0" in lines
    assert SA in done.prompt


def test_TOK_31_the_metadata_server_listens_on_a_free_port_each_time(sb):
    """Two containers' stages on one machine: each its own free loopback port."""
    ports = []
    for n in range(2):
        token = sb.tmp / f"gcp-token-{n}"
        token.write_text("ya29.x")
        env = dict(TOKEN_AUTH_KINDS="gcp-service-account", PLUGIN_DIR=REPO / "plugins/token-auth", HOME=sb.home,
                   GCP_SERVICE_ACCOUNT=SA, GCP_PROJECT="proj", GCP_TOKEN_FILE=token)
        done = sb.sh(f". {REPO}/plugins/token-auth/agent-init.sh\necho \"port=${{GCE_METADATA_HOST##*:}}\"", **env).ok()
        ports.append(done.out.splitlines()[-1])
    subprocess.run(["pkill", "-f", f"metadata.py --token-file {sb.tmp}/gcp-token-"], check=False)
    assert ports[0] != ports[1]
