#!/usr/bin/env python3
"""Mint a short-lived GitHub App installation token and print it to stdout.

Runs on the HOST: reads the App key from $GH_PRIVATE_KEY_FILE, which never enters the
container. The token is scoped (#85): by default to REPO_URL's repo alone, with the access the run's
role gives it ($GH_ACCESS: write, merge, review or read); with --all to every repo of the
installation, read-only except for issues.
Each permission is capped at what the App was granted, so a narrower App still mints (with a warning on stderr). Installation tokens are hard-capped at 1h by GitHub, so run.sh's credential
refresher (the credentials service, src/services/credentials) calls this at startup and again every 40 minutes.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import jwt as pyjwt

# GitHub Enterprise Server puts the REST API under /api/v3; github.com uses api.github.com.
GH_HOST = os.environ.get("GH_HOST") or "github.com"
API = "https://api.github.com" if GH_HOST == "github.com" else f"https://{GH_HOST}/api/v3"


# What the run's own repo's token may do, by the access its role gives ($GH_ACCESS): write (push,
# pull requests, issues, workflows), merge (push and merge, nothing of CI's or of issues), review
# (approve, comment, request changes: no push) or read. Every repo the App reaches may be read, and
# filed issues on but under read.
READ = {"contents": "read", "pull_requests": "read", "issues": "read", "actions": "read",
        "checks": "read", "statuses": "read", "metadata": "read"}
ACCESS = {
    "write": {**READ, "contents": "write", "pull_requests": "write", "issues": "write", "workflows": "write",
              "actions": "write"},
    "merge": {**READ, "contents": "write", "pull_requests": "write"},
    "review": {**READ, "pull_requests": "write"},
    "read": READ,
}
LEVELS = ["read", "write", "admin"]
access = os.environ.get("GH_ACCESS") or "write"
if access not in ACCESS:
    sys.exit(f"mint-gh-token: GH_ACCESS must be one of {', '.join(ACCESS)} (got: {access})")
REPO_PERMISSIONS = ACCESS[access]
ALL_PERMISSIONS = {**READ, "issues": "read" if access == "read" else "write"}


def api(path: str, jwt: str, method: str = "GET", body=None):
    req = urllib.request.Request(
        API + path,
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {jwt}",
                 "Accept": "application/vnd.github+json", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace").strip()
        hint = ""
        if e.code == 401:
            hint = ("\nGH_APP_ID must be the App ID (a number, from the App's settings page) "
                    "— not the Client ID or the installation ID — and GH_PRIVATE_KEY_FILE must "
                    "be a .pem generated for that same App. Also check the host clock.")
        elif e.code == 404 and path.endswith("/installation"):
            hint = "\nThe GitHub App is not installed on REPO_URL's org, or not granted that repo."
        sys.exit(f"mint-gh-token: {method} {path} failed: HTTP {e.code} {detail}{hint}")


# The App's JWT, RS256-signed with its key; backdated a minute against clock skew.
key_file = os.environ["GH_PRIVATE_KEY_FILE"]
if not os.access(key_file, os.R_OK):
    sys.exit(f"mint-gh-token: {key_file} is not readable by this user (uid {os.getuid()}); run.sh signs with "
             "your own account, so make the key readable by it (e.g. chown it to you, mode 600).")
now = int(time.time())
try:
    with open(key_file, "rb") as f:
        jwt = pyjwt.encode({"iat": now - 60, "exp": now + 300, "iss": os.environ["GH_APP_ID"]}, f.read(), algorithm="RS256")
except (ValueError, TypeError, pyjwt.PyJWTError) as e:
    sys.exit(f"mint-gh-token: could not sign the App's JWT with {key_file}: {e}\n"
             "GH_PRIVATE_KEY_FILE must be the App's PEM private key, as downloaded from the "
             "App's settings page (\"-----BEGIN RSA PRIVATE KEY-----\"), without a passphrase.")

# The App may be installed on several orgs; a token from the wrong one sees REPO_URL as "not found".
repo = re.search(r"[/:]([^/:]+)/([^/]+?)(?:\.git)?/?$", os.environ.get("REPO_URL", ""))
if repo:
    installation = api(f"/repos/{repo[1]}/{repo[2]}/installation", jwt)
else:
    installations = api("/app/installations", jwt)
    if not installations:
        sys.exit("mint-gh-token: the GitHub App has no installations; install it on the "
                 "account or org that owns REPO_URL.")
    installation = installations[0]
every_repo = "--all" in sys.argv[1:] or not repo
granted = installation.get("permissions", {})
wanted = ALL_PERMISSIONS if every_repo else REPO_PERMISSIONS
body = {"permissions": {k: min(v, granted[k], key=LEVELS.index) for k, v in wanted.items() if k in granted}}
# A permission the App lacks is left out, not refused: say so, or `gh` fails later in the sandbox
# with nothing but "Resource not accessible by integration" (#166).
lacking = sorted(f"{k}: {v}" for k, v in wanted.items() if body["permissions"].get(k) != v)
if lacking:
    print(f"mint-gh-token: warning: the GitHub App's installation lacks {', '.join(lacking)}; the token "
          "goes without, and what needs it (e.g. `gh pr checks` needs checks and statuses) will fail. "
          "Grant it in the App's settings, then accept the new permissions on the installation.", file=sys.stderr)
if not every_repo:
    body["repositories"] = [repo[2]]
token = api(f"/app/installations/{installation['id']}/access_tokens", jwt, "POST", body)["token"]
print(token)
