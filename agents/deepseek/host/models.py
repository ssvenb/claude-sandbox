#!/usr/bin/env python3
"""The models DeepSeek's API lists, for a role's model (agent.json "models"): run on the HOST by the
driver interface, with the project group's settings as their variables, it prints

    {"models": [{"id": "deepseek-v4-pro", "name": "deepseek-v4-pro"}, ...]}

or, where they cannot be listed, {"error": "why"}. They are asked with the api-key the group's
profile names (DEEPSEEK_AUTH), at /models under its API URL (DEEPSEEK_API_URL, default
https://api.deepseek.com), the one place it is sent; nothing of it is printed.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
API_URL = "https://api.deepseek.com"
TIMEOUT = 30


def load_core(auth_file: str | None):
    """The credential proxy's core, which reads an authentication's secret from your file."""
    spec = importlib.util.spec_from_file_location("credential_proxy_core", HERE.parents[2] / "src/services/credproxy/host/proxy.py")
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    core.AUTH_FILE = auth_file or None
    return core


def key(env: dict, core=None) -> str:
    """The api-key the group's runs use. ValueError says why there is none."""
    if not env.get("DEEPSEEK_AUTH"):
        raise ValueError("no API key to list them with: pick an api-key as the API key of the group's profile")
    if core is None:
        core = load_core(None)
        core.AUTH_FILE = core.auth_file_in(env)
    return str(core.credential(env["DEEPSEEK_AUTH"], ("api-key",), {"api-key": ["key"]})["key"])


def fetch(url: str, secret: str) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {secret}", "x-api-key": secret,
                                               "Accept": "application/json"})
    # The credential proxy's opener: a 3xx comes back as an HTTPError, its Location never asked (WEB-188).
    with load_core(None)._open(req, timeout=TIMEOUT) as resp:
        body = json.load(resp)
    if not isinstance(body, dict):
        raise ValueError(f"{url} answered no object")
    return body


def main(env=None, get=fetch, core=None) -> dict:
    env = dict(os.environ if env is None else env)
    url = (env.get("DEEPSEEK_API_URL") or API_URL).rstrip("/")
    try:
        if not re.fullmatch(r"https?://[^\s/]+(/\S*)?", url):
            raise ValueError(f"the API URL is not an http(s) URL: {url}")
        body = get(f"{url}/models", key(env, core))
        return {"models": [{"id": m["id"], "name": str(m.get("display_name") or m["id"])}
                           for m in body.get("data") or [] if isinstance(m, dict) and isinstance(m.get("id"), str)]}
    except Exception as e:  # noqa: BLE001 — said as it is: no key, no answer, an error
        return {"error": f"could not list DeepSeek's models: {e}"}


if __name__ == "__main__":
    print(json.dumps(main()))
