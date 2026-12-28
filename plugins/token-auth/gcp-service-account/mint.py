#!/usr/bin/env python3
"""Mint a 1-hour access token for $GCP_SERVICE_ACCOUNT and print it to stdout.

Runs on the HOST, with the credential that $GCP_CREDENTIAL_FILE holds (AUTH-04): the sandbox's own
identity at Google (USR-12), which needs roles/iam.workloadIdentityUser on the service account, or
one that was uploaded for the authentication, which acts as the account with
roles/iam.serviceAccountTokenCreator on it, or is the account's own. Every mint is a fresh one of a
full hour, as the container's metadata server assumes. No other credential is looked for.
"""
import os
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "../../../src"))
from common.host import google_account  # noqa: E402

from google.auth.exceptions import GoogleAuthError  # noqa: E402
from google.auth.transport.requests import Request  # noqa: E402

ACCOUNT, CREDENTIAL = os.environ["GCP_SERVICE_ACCOUNT"], os.environ.get("GCP_CREDENTIAL_FILE")
if not CREDENTIAL:
    sys.exit("mint-gcp-token: the authentication has no Google credential: register the sandbox with Google in the menu General, or upload a credential file for it.")
try:
    creds = google_account.acting_as(ACCOUNT, CREDENTIAL, Request())
    creds.refresh(Request())
except (GoogleAuthError, ValueError, OSError) as e:
    sys.exit(f"mint-gcp-token: no token for {ACCOUNT} with the authentication's credential; the check in the menu General says at which step it ends: {' '.join(str(e).split())}\n"
             f"The credential needs roles/iam.workloadIdentityUser on {ACCOUNT} where it is the sandbox's own identity, roles/iam.serviceAccountTokenCreator where it is another's, and the IAM "
             "Service Account Credentials API must be enabled in its project.")
print(creds.token)
