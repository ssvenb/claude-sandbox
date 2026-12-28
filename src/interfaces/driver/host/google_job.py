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

STEP = 24.0  # seconds a step has: the two of them, and the service's way to and fro, are within 60


class Asking:
    """Google's library's transport, one step's: it remembers what was answered last, and gives none of the library's retries more time than the step has."""

    def __init__(self):
        from google.auth.transport.requests import Request
        self.request, self.until, self.last = Request(), time.monotonic() + STEP, None

    def __call__(self, url, method="GET", body=None, headers=None, timeout=None, **more):
        from google.auth.exceptions import TransportError
        left = self.until - time.monotonic()
        if left <= 0:
            raise TransportError(f"{url.split('/')[2]} did not answer within {STEP:g} s")
        self.last = None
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


def tried(step: str, does) -> dict | None:
    """What went wrong with `does(transport)`; None for nothing."""
    from google.auth.exceptions import GoogleAuthError
    asking = Asking()
    try:
        does(asking)
        return None
    except (GoogleAuthError, ValueError, OSError) as e:
        if asking.last is not None and asking.last.status >= 400:
            return {"ok": False, "step": step, "status": asking.last.status, "said": words(asking.last.data)}
        return {"ok": False, "step": step, "status": None, "said": str(e) or type(e).__name__}


def checked(found: dict, folder: Path) -> dict:
    from google.auth import identity_pool, impersonated_credentials, load_credentials_from_file
    account, google, file = found["entry"].get("serviceAccount") or "", found.get("google") or {}, folder / "credential"
    if google.get("token"):
        (folder / "token").write_text(google["token"])
        # not by load_credentials_from_file, which asks another of Google's services first, and in vain (its project)
        step, source = "exchange", identity_pool.Credentials.from_info(json.loads(google_account.federated(google["provider"], str(folder / "token"))), scopes=google_account.SCOPES)
    else:
        file.write_bytes(base64.b64decode(found["files"]["credential"]))
        step, (source, _) = "credential", load_credentials_from_file(str(file), scopes=google_account.SCOPES)
    if wrong := tried(step, source.refresh):
        return wrong
    if getattr(source, "service_account_email", None) == account:
        return {"ok": True}
    acting = impersonated_credentials.Credentials(source_credentials=source, target_principal=account, target_scopes=google_account.SCOPES, lifetime=google_account.LIFETIME)
    return tried("service account", acting.refresh) or {"ok": True}


def check(entry: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="google-", ignore_cleanup_errors=True) as folder:
        return checked(json.load(sys.stdin), Path(folder))
