"""Acceptance tests of REQUIREMENTS.md's Plugins › token-auth, its gcp-service-account kind: the token
minted on the host (TOK-28, token-auth's own minter against a stand-in Google: the security token
service and the IAM credentials API a workload identity federation file names), and the container's
ambient Google identity (TOK-29, TOK-30, TOK-31: token-auth's container stage, sourced as the boot
sources it, its metadata server real)."""
import http.server
import json
import subprocess
import sys
import threading

import pytest
from support.harness import REPO
from acceptance.services import reachable, settings_of

SA = "sandbox@proj.iam.gserviceaccount.com"


@pytest.fixture
def google(sb):
    """A stand-in Google over HTTP: /v1/token (the security token service) and the IAM credentials
    API's generateAccessToken; .requests (path, body)."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n).decode()
            try:
                body = json.loads(raw)
            except ValueError:
                body = raw
            google.requests.append((self.path, body))
            if self.path == "/v1/token":
                out = {"access_token": "federated-token", "issued_token_type": "urn:ietf:params:oauth:token-type:access_token",
                       "token_type": "Bearer", "expires_in": 3600}
            elif self.path.endswith(":generateAccessToken"):
                account = self.path.split("/serviceAccounts/")[1].split(":")[0]
                out = {"accessToken": f"ya29.for-{account}", "expireTime": "2099-01-01T00:00:00Z"}
            else:
                self.send_response(404)
                self.end_headers()
                return
            data = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer((reachable(), 0), Handler)  # not on loopback, which no credential of a run may name (USR-14)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    google = type("Google", (), {"requests": [], "url": f"http://{reachable()}:{server.server_port}"})()
    yield google
    server.shutdown()


def federation_file(sb, google, account=SA):
    """The authentication "data"'s uploaded credentialFile: a workload identity federation
    configuration whose subject token is a file of this machine's."""
    subject = sb.tmp / "subject-token"
    subject.write_text("the-hosts-own-credential")
    return {"type": "external_account",
            "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/pool/providers/host",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "token_url": f"{google.url}/v1/token",
            "service_account_impersonation_url": f"{google.url}/v1/projects/-/serviceAccounts/{account}:generateAccessToken",
            "credential_source": {"file": str(subject)}}


def test_TOK_28_a_gcp_token_is_minted_for_the_authentications_service_account_with_its_credential_file(run, sb, google):
    """TOK-28: answered through the token interface, and the run's gcp-token minted as well: an
    hour's access token for the service account, with the authentication's credentialFile."""
    auth = json.loads((settings_of(sb) / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": SA}
    (settings_of(sb) / "auth.json").write_text(json.dumps(auth))
    credential = settings_of(sb) / "auth-files/data/credential"
    credential.parent.mkdir(parents=True)
    credential.write_text(json.dumps(federation_file(sb, google)))
    credential.chmod(0o600)
    done = run.ok(run(config=run.tokens({"kind": "gcp-service-account", "auth": "data"}),
                      PROBE_ASK="gcp-service-account:repo", CLOUDSDK_CONFIG=str(sb.tmp / "no-gcloud"),
                      GOOGLE_APPLICATION_CREDENTIALS=str(sb.tmp / "no-adc.json")))
    assert run.answer(done, "repo", "gcp-service-account")["token"] == f"ya29.for-{SA}"
    assert done.seen["files"]["gcp-token"]["text"].strip() == f"ya29.for-{SA}"
    exchanged = [b for p, b in google.requests if p == "/v1/token"]
    assert exchanged and all("the-hosts-own-credential" in json.dumps(b) for b in exchanged)  # the file's credential
    impersonated = [b for p, b in google.requests if p.endswith(f"/serviceAccounts/{SA}:generateAccessToken")]
    assert impersonated and all(b.get("lifetime") == "3600s" for b in impersonated)


def test_TOK_28_a_failed_gcp_mint_is_answered_as_failed_with_the_minters_first_line(run, sb, credentials_service):
    """TOK-28, PLG-36: no login of the host's and no credentialFile."""
    auth = json.loads((settings_of(sb) / "auth.json").read_text())
    auth["data"] = {"type": "gcp-service-account", "serviceAccount": SA}
    (settings_of(sb) / "auth.json").write_text(json.dumps(auth))
    # No login of the host's, for the view's job and for the credentials service's daemon, whose own
    # environment a view's provider mints with (SVC-44).
    nowhere = {"CLOUDSDK_CONFIG": str(sb.tmp / "no-gcloud"), "GOOGLE_APPLICATION_CREDENTIALS": str(sb.tmp / "no-adc.json")}
    if credentials_service is not None:
        credentials_service.restart(**nowhere)
    said, answers = run.view(run.tokens(**{"token-auth": {"hostTokens": [{"kind": "gcp-service-account", "auth": "data"}]}}),
                             PROBE_ASK="gcp-service-account:repo", **nowhere)
    assert answers == [{"kind": "gcp-service-account", "which": "repo", "token": None}]
    [note] = [n for n in said["notes"] if "no gcp-service-account token" in n]
    assert "mint-gcp-token:" in note and "\n" not in note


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
