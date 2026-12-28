#!/usr/bin/env python3
"""What the settings form offers a role's github-app token (the plugin's `suggest`, run by the web UI
server on the host): the repository permissions the App's installation on each repo of the project
group has accepted, their union, each with the repos whose installation lacks it.

    stdin   {"group": …, "repos": [git URL, …], "value": the token entry}
    env     GH_APP_ID, GH_PRIVATE_KEY_FILE, GH_APP_HOST: the entry's authentication, filled as for a run
    stdout  {"permissions": {key: {"name": readable name, "lacking": ["owner/repo", …]}}, "error": why some or all are missing}

It never fails: what kept it from asking GitHub is the `error`, so the form still shows the saved
permissions.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

KNOWN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "permissions.json")))
GH_APP_HOST = os.environ.get("GH_APP_HOST") or "github.com"
API = "https://api.github.com" if GH_APP_HOST == "github.com" else f"https://{GH_APP_HOST}/api/v3"


def app_jwt():
    import jwt as pyjwt
    now = int(time.time())
    with open(os.environ["GH_PRIVATE_KEY_FILE"], "rb") as f:
        return pyjwt.encode({"iat": now - 60, "exp": now + 300, "iss": os.environ["GH_APP_ID"]}, f.read(), algorithm="RS256")


def accepted(slug, token):
    """The permissions the installation on `slug` (owner/name) has accepted."""
    req = urllib.request.Request(f"{API}/repos/{slug}/installation", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r).get("permissions") or {}


def main():
    try:
        asked = json.load(sys.stdin)
    except ValueError:
        asked = {}
    slugs = []
    for url in asked.get("repos") or []:
        m = re.search(r"[/:]([^/:]+)/([^/]+?)(?:\.git)?/?$", url or "")
        if m and f"{m[1]}/{m[2]}" not in slugs:
            slugs.append(f"{m[1]}/{m[2]}")
    found, errors = {}, []
    if not os.environ.get("GH_APP_ID") or not os.environ.get("GH_PRIVATE_KEY_FILE"):
        errors.append("pick the token's authentication first")
    elif not slugs:
        errors.append("no project of the group has a GitHub repo to ask about")
    else:
        token = None
        try:
            token = app_jwt()
        except (OSError, ValueError, TypeError, ImportError) as e:
            errors.append(f"cannot sign with the App's key: {e}")
        for slug in slugs if token else []:
            try:
                found[slug] = accepted(slug, token)
            except urllib.error.HTTPError as e:
                errors.append(f"{slug}: " + ("the App is not installed on it" if e.code == 404 else f"HTTP {e.code}"))
            except (OSError, ValueError) as e:
                errors.append(f"{slug}: GitHub does not answer ({getattr(e, 'reason', e)})")
    keys = sorted({k for p in found.values() for k in p if k in KNOWN["names"]})
    out = {"permissions": {k: {"name": KNOWN["names"][k], "lacking": [s for s in found if k not in found[s]]} for k in keys}}
    if errors:
        out["error"] = "; ".join(errors)
    print(json.dumps(out))


if __name__ == "__main__":
    main()
