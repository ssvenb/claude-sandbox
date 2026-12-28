"""plugins/token-auth/gcp-service-account/mint.py, run in-process against a fake Google API."""
import json
import runpy
import urllib.error
import urllib.parse
import urllib.request

import pytest
import requests
from common.host import google_account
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


def held(monkeypatch, tmp_path, **credential):
    """The authentication's credential file (AUTH-04)."""
    file = tmp_path / "credential"
    file.write_text(json.dumps(credential))
    monkeypatch.setenv("GCP_CREDENTIAL_FILE", str(file))
    return file


LOGIN = {"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}


def body(data):
    return json.loads(data) if data and data[:1] in ("{", b"{") else dict(urllib.parse.parse_qsl(data.decode() if isinstance(data, bytes) else data))


def test_TOK_28_a_token_is_minted_by_having_the_uploaded_credential_act_as_the_account(google, monkeypatch, tmp_path, capsys):
    held(monkeypatch, tmp_path, **LOGIN)
    google.responses = {("POST", OAUTH): (200, {"access_token": "of-the-login", "expires_in": 3600}),
                        ("POST", IAM): (200, SA_TOKEN)}
    run(GCP_MINT)
    assert capsys.readouterr().out == "sa-token\n"
    _, (method, url, headers, data) = google.requests
    assert headers["authorization"] == "Bearer of-the-login"
    assert {k: v for k, v in body(data).items() if k != "delegates"} == {
        "scope": ["https://www.googleapis.com/auth/cloud-platform"], "lifetime": "3600s"}


def test_USR_12_a_token_is_minted_on_the_sandboxs_own_identity(google, monkeypatch, tmp_path, capsys):
    """The credential that a run's plan has: the token that was signed for the authentication, exchanged anew at each mint."""
    (tmp_path / "token").write_text("signed-token")
    provider = "projects/1/locations/global/workloadIdentityPools/p/providers/x"
    held(monkeypatch, tmp_path, **json.loads(google_account.federated(provider, str(tmp_path / "token"))))
    google.responses = {("POST", STS): (200, {"access_token": "federated", "token_type": "Bearer", "expires_in": 3600,
                                             "issued_token_type": "urn:ietf:params:oauth:token-type:access_token"}),
                        ("GET", "https://cloudresourcemanager.googleapis.com/v1/projects/1"): (403, {}),  # which the library asks as it loads one, and goes on
                        ("POST", IAM): (200, SA_TOKEN)}
    run(GCP_MINT)
    assert capsys.readouterr().out == "sa-token\n"
    exchange, acting = [r for r in google.requests if r[1] in (STS, IAM)][-2:]
    assert body(exchange[3])["subject_token"] == "signed-token" and acting[2]["authorization"] == "Bearer federated"


def said(monkeypatch) -> str:
    with pytest.raises(SystemExit) as exc:
        run(GCP_MINT)
    return exc.value.code


def test_USR_14_without_a_credential_none_is_looked_for_elsewhere(google, monkeypatch, tmp_path):
    file = held(monkeypatch, tmp_path, **LOGIN)
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", str(file))
    monkeypatch.delenv("GCP_CREDENTIAL_FILE")
    assert "register the sandbox with Google in the menu General, or upload a credential file" in said(monkeypatch) and google.requests == []


def test_a_credential_that_is_none_fails_in_one_line_and_what_it_needs(google, monkeypatch, tmp_path):
    held(monkeypatch, tmp_path)
    first, needs = said(monkeypatch).split("\n")
    assert first.startswith(f"mint-gcp-token: no token for {SA} ") and "roles/iam.workloadIdentityUser" in needs


def test_a_refused_grant_names_the_role(google, monkeypatch, tmp_path):
    held(monkeypatch, tmp_path, **LOGIN)
    google.responses = {("POST", OAUTH): (200, {"access_token": "t", "expires_in": 3600}),
                        ("POST", IAM): (403, {"error": {"message": "denied"}})}
    assert "roles/iam.serviceAccountTokenCreator" in (why := said(monkeypatch)) and "denied" in why
