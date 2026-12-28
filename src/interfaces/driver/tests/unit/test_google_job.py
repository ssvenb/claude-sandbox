"""src/interfaces/driver/host/google_job.py: what the check of a Google entry says of each answer (AUTH-44); against a stand-in for Google that checks the token itself:
src/services/credentials/tests/acceptance/test_own_identity.py."""
import base64
import json
import types

import pytest

from interfaces.driver.host import google_job

ACCOUNT = "sa@p.iam"
GOOGLE = {"entry": {"serviceAccount": ACCOUNT}, "files": {}, "google": {"provider": "projects/1/p", "token": "signed"}}
LOGIN = {"entry": {"serviceAccount": ACCOUNT}, "files": {"credential": base64.b64encode(json.dumps(
    {"type": "authorized_user", "client_id": "c", "client_secret": "s", "refresh_token": "r"}).encode()).decode()}}
FEDERATED = {"access_token": "f", "issued_token_type": "urn:ietf:params:oauth:token-type:access_token", "token_type": "Bearer", "expires_in": 3600}
GIVEN = {"accessToken": "a", "expireTime": "2100-01-01T00:00:00Z"}


@pytest.fixture
def google(monkeypatch):
    """What answers in Google's place, by the host asked: `.sts`, `.iam`, `.oauth`, each (status, what it says) or an exception; `.asked` which were."""
    from google.auth.transport import requests
    g = types.SimpleNamespace(asked=[], sts=(200, FEDERATED), iam=(200, GIVEN), oauth=(200, {"access_token": "l", "expires_in": 3600}))

    def answer(self, url, method="GET", body=None, headers=None, timeout=None, **more):
        host = url.split("/")[2]
        g.asked.append(host)
        assert timeout <= google_job.HAS
        said = {"sts.googleapis.com": g.sts, "iamcredentials.googleapis.com": g.iam, "oauth2.googleapis.com": g.oauth}[host]
        if isinstance(said, Exception):
            raise said
        return types.SimpleNamespace(status=said[0], data=json.dumps(said[1]).encode(), headers={})
    monkeypatch.setattr(requests.Request, "__call__", answer)
    monkeypatch.setattr("time.sleep", lambda s: None)  # the library's, before it tries again
    return g


def test_a_token_of_the_accounts_is_all_there_is_to_say(google, tmp_path):
    assert google_job.checked(GOOGLE, tmp_path) == {"ok": True} and google.asked == ["sts.googleapis.com", "iamcredentials.googleapis.com"]
    assert google_job.checked(LOGIN, tmp_path) == {"ok": True} and google.asked[2:] == ["oauth2.googleapis.com", "iamcredentials.googleapis.com"]


@pytest.mark.parametrize("found, what, said, step", [
    (GOOGLE, "sts", {"error": "invalid_grant", "error_description": "The audience is wrong."}, "exchange"),
    (LOGIN, "oauth", {"error": "invalid_grant", "error_description": "The audience is wrong."}, "credential"),
    (GOOGLE, "iam", {"error": {"code": 403, "message": "The audience is wrong.", "status": "invalid_grant"}}, "service account"),
])
def test_where_google_refuses_its_step_status_and_words_are_said(google, tmp_path, found, what, said, step):
    setattr(google, what, (403, said))
    assert google_job.checked(found, tmp_path) == {"ok": False, "step": step, "status": 403, "said": "invalid_grant: The audience is wrong."}


def test_a_google_that_does_not_answer_is_said_with_no_status_and_no_tries_past_the_time_there_is(google, tmp_path, monkeypatch):
    from google.auth.exceptions import TransportError
    clock = [0.0]
    monkeypatch.setattr(google_job, "time", types.SimpleNamespace(monotonic=lambda: clock.append(clock[-1] + 20) or clock[-1]))
    google.sts = TransportError("nobody there")
    said = google_job.checked(GOOGLE, tmp_path)
    assert (said["ok"], said["step"], said["status"]) == (False, "exchange", None) and said["said"] and len(google.asked) <= 3


@pytest.mark.parametrize("data, said", [(b"<html>gone", "<html>gone"), (b'{"error": "x"}', "x"), (b'{"other": 1}', '{"other": 1}'), (b"[]", "[]")])
def test_an_answer_of_another_form_is_said_as_it_is(data, said):
    assert google_job.words(data) == said
