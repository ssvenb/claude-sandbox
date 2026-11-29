"""plugins/token-auth/gcp-service-account/mint.py, run in-process against a fake Google API."""
import json
import runpy
import urllib.error
import urllib.parse
import urllib.request

import pytest
import requests
from support.harness import REPO

GCP_MINT = REPO / "plugins/token-auth/gcp-service-account/mint.py"


def run(script):
    runpy.run_path(str(script), run_name="__main__")


SA = "sandbox@proj.iam.gserviceaccount.com"


IAM = f"https://iamcredentials.googleapis.com/v1/projects/-/serviceAccounts/{SA}:generateAccessToken"


OAUTH = "https://oauth2.googleapis.com/token"


STS = "https://sts.googleapis.com/v1/token"


SA_TOKEN = {"accessToken": "sa-token", "expireTime": "2099-01-01T00:00:00Z"}


@pytest.fixture
def google(monkeypatch, tmp_path):
    """google-auth's HTTP faked: set .responses {(method, url): (status, body)}; read .requests
    (method, url, headers, body). No login of the host's, no GCE metadata server."""
    def request(session, method, url, data=None, headers=None, **kw):
        if (method, url) not in fake.responses:  # the GCE metadata server, say: not on this host
            raise requests.ConnectionError(f"{method} {url}: nothing here")
        fake.requests.append((method, url, headers or {}, data))
        status, body = fake.responses[(method, url)]
        r = requests.Response()
        r.status_code, r._content, r.headers["Content-Type"] = status, json.dumps(body).encode(), "application/json"
        return r
    fake = type("Google", (), {"responses": {}, "requests": []})()
    monkeypatch.setattr(requests.Session, "request", request)
    monkeypatch.setenv("GCP_SERVICE_ACCOUNT", SA)
    monkeypatch.setenv("CLOUDSDK_CONFIG", str(tmp_path / "no-gcloud"))
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    monkeypatch.delenv("GCP_CREDENTIAL_FILE", raising=False)
    return fake


@pytest.fixture
def adc(monkeypatch, tmp_path):
    """The host's application default credentials: a user login (gcloud auth application-default login)."""
    path = tmp_path / "adc.json"
    path.write_text(json.dumps({"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}))
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(path))


def body(data):
    return json.loads(data) if data and data[:1] in ("{", b"{") else dict(urllib.parse.parse_qsl(data.decode() if isinstance(data, bytes) else data))


def test_gcp_token_is_minted_for_the_service_account_with_the_host_login(google, adc, capsys):
    google.responses = {("POST", OAUTH): (200, {"access_token": "host-user-token", "expires_in": 3600}),
                        ("POST", IAM): (200, SA_TOKEN)}
    run(GCP_MINT)
    assert capsys.readouterr().out == "sa-token\n"
    _, (method, url, headers, data) = google.requests
    assert headers["authorization"] == "Bearer host-user-token"
    assert {k: v for k, v in body(data).items() if k != "delegates"} == {
        "scope": ["https://www.googleapis.com/auth/cloud-platform"], "lifetime": "3600s"}


def test_gcp_without_a_host_login_says_how_to_log_in(google):
    with pytest.raises(SystemExit) as exc:
        run(GCP_MINT)
    assert "gcloud auth application-default login" in exc.value.code
    assert google.requests == []


def test_gcp_credential_file_federates_and_impersonates_the_account_it_names(google, capsys, monkeypatch, tmp_path):
    (tmp_path / "subject").write_text("host-identity")
    cred = tmp_path / "wif.json"
    cred.write_text(json.dumps({
        "type": "external_account", "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/p/providers/x",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "token_url": STS,
        "credential_source": {"file": str(tmp_path / "subject")}, "service_account_impersonation_url": IAM}))
    monkeypatch.setenv("GCP_CREDENTIAL_FILE", str(cred))
    google.responses = {("POST", STS): (200, {"access_token": "federated", "token_type": "Bearer", "expires_in": 3600,
                                             "issued_token_type": "urn:ietf:params:oauth:token-type:access_token"}),
                        ("POST", IAM): (200, SA_TOKEN)}
    run(GCP_MINT)
    assert capsys.readouterr().out == "sa-token\n"
    (_, _, _, sts), (_, _, headers, _) = google.requests  # a fresh exchange every mint: nothing cached
    assert body(sts)["subject_token"] == "host-identity"
    assert headers["authorization"] == "Bearer federated"


def test_gcp_credential_file_failure_names_the_file(google, monkeypatch, tmp_path):
    cred = tmp_path / "wif.json"
    cred.write_text("{}")
    monkeypatch.setenv("GCP_CREDENTIAL_FILE", str(cred))
    with pytest.raises(SystemExit) as exc:
        run(GCP_MINT)
    assert str(cred) in exc.value.code


def test_gcp_credential_file_the_token_service_refuses_names_the_file(google, monkeypatch, tmp_path):
    (tmp_path / "subject").write_text("host-identity")
    cred = tmp_path / "wif.json"
    cred.write_text(json.dumps({
        "type": "external_account", "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/p/providers/x",
        "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "token_url": STS,
        "credential_source": {"file": str(tmp_path / "subject")}}))
    monkeypatch.setenv("GCP_CREDENTIAL_FILE", str(cred))
    google.responses = {("POST", STS): (400, {"error": "invalid_grant", "error_description": "unknown pool"})}
    with pytest.raises(SystemExit) as exc:
        run(GCP_MINT)
    assert exc.value.code.startswith(f"mint-gcp-token: could not federate with {cred}.") and "unknown pool" in exc.value.code


def test_gcp_missing_grant_names_the_role(google, adc):
    google.responses = {("POST", OAUTH): (200, {"access_token": "t", "expires_in": 3600}),
                        ("POST", IAM): (403, {"error": {"message": "denied"}})}
    with pytest.raises(SystemExit) as exc:
        run(GCP_MINT)
    assert "roles/iam.serviceAccountTokenCreator" in exc.value.code and "denied" in exc.value.code
