"""A Google service account's access token, minted from an authentication's credential file (AUTH-04): what whoever mints one does alike.

    federated(provider, token)        what Google's library takes for an authentication on the sandbox's own identity (USR-12): the registered provider, and the file its
                                      signed token lies in
    acting_as(account, file, request) the credentials of the service account `account`, by those that `file` holds (whichever type they are of), or these themselves
                                      where they are that account's own: Google lets none act as itself. To be refreshed with `request`

Google's library, which the services' and the runs' Python has, is loaded by who mints alone."""
from __future__ import annotations

import json

SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
LIFETIME = 3600


def federated(provider: str, token: str) -> bytes:
    return json.dumps({"type": "external_account", "audience": f"//iam.googleapis.com/{provider}", "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
                       "token_url": "https://sts.googleapis.com/v1/token", "credential_source": {"file": token}}).encode()


def acting_as(account: str, file: str, request=None):
    import google.auth
    from google.auth import impersonated_credentials
    source, _ = google.auth.load_credentials_from_file(file, scopes=SCOPES, request=request)
    if getattr(source, "service_account_email", None) == account:
        return source
    return impersonated_credentials.Credentials(source_credentials=source, target_principal=account, target_scopes=SCOPES, lifetime=LIFETIME)
