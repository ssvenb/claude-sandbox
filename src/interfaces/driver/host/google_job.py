"""The job `google-check` (AUTH-44; jobs.py): asks Google for an access token for a `gcp-service-account` entry's service account, as a mint of a run that names it would,
and says what came of it. Core code: it loads no plugin's or agent's. Its input is the entry as the credentials service answers it to be minted with
({entry, files, google?}); its answer {"ok": true}, or {"ok": false, "step", "status", "said"}: at which step it ended (`exchange`, of the signed token; `credential`, an
uploaded credential's own token; `service account`, that one's), with the HTTP status and the error and its description as Google gave them, or, `status` null, why
Google did not answer. Nothing of a token is in it."""
from __future__ import annotations

import base64
import json
import sys
import tempfile
import time
from pathlib import Path

from common.host import google_account

HAS = 25.0  # seconds for all of it: the user is not to wait 60 for the answer (AUTH-44)
ACTING = "iamcredentials.googleapis.com"  # who gives the service account's token to who may act as it


class Asking:
    """Google's library's transport: it remembers who was asked last and what was answered, and gives none of the library's retries more time than there is."""

    def __init__(self):
        from google.auth.transport.requests import Request
        self.request, self.until, self.host, self.last = Request(), time.monotonic() + HAS, "", None

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **more):
        from google.auth.exceptions import TransportError
        self.host, self.last, left = url.split("/")[2], None, self.until - time.monotonic()
        if left <= 0:
            raise TransportError(f"{self.host} did not answer within {HAS:g} s")
        self.last = self.request(url, method=method, body=body, headers=headers, timeout=min(left, timeout or left), **more)
        return self.last


def words(data: bytes) -> str:
    """The error and its description that Google's answer has: a token endpoint's {error, error_description}, an API's {error: {status, message}}."""
    text = data.decode("utf-8", "replace")
    try:
        found = json.loads(text)
        error = found["error"]
        said = [error.get("status"), error.get("message")] if isinstance(error, dict) else [error, found.get("error_description")]
        return ": ".join(str(one) for one in said if one)
    except (ValueError, KeyError, TypeError, AttributeError):
        return text.strip()[:2000]


def checked(found: dict, folder: Path) -> dict:
    from google.auth import identity_pool, impersonated_credentials, load_credentials_from_file
    from google.auth.exceptions import GoogleAuthError
    account, google, file, asking = found["entry"].get("serviceAccount") or "", found.get("google") or {}, folder / "credential", Asking()
    first = "exchange" if google.get("token") else "credential"
    try:
        if google.get("token"):
            (folder / "token").write_text(google["token"])
            # not by load_credentials_from_file, which asks another of Google's services first, and in vain (its project)
            source = identity_pool.Credentials.from_info(json.loads(google_account.federated(google["provider"], str(folder / "token"))), scopes=google_account.SCOPES)
        else:
            file.write_bytes(base64.b64decode(found["files"]["credential"]))
            source, _ = load_credentials_from_file(str(file), scopes=google_account.SCOPES, request=asking)
        if getattr(source, "service_account_email", None) != account:
            source = impersonated_credentials.Credentials(source_credentials=source, target_principal=account, target_scopes=google_account.SCOPES, lifetime=google_account.LIFETIME)
        source.refresh(asking)
        return {"ok": True}
    except (GoogleAuthError, ValueError, OSError) as e:
        step = "service account" if asking.host == ACTING else first
        if asking.last is not None and asking.last.status >= 400:
            return {"ok": False, "step": step, "status": asking.last.status, "said": words(asking.last.data)}
        return {"ok": False, "step": step, "status": None, "said": str(e) or type(e).__name__}


def check(entry: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="google-", ignore_cleanup_errors=True) as folder:
        return checked(json.load(sys.stdin), Path(folder))
