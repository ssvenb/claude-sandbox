"""The deepseek agent's host side (the agent interface: register(api)).

Its host stage (on_start, after the plugins', so that one bringing its own credentials, the agent
service's agent_auth_provided, has had its say): the DeepSeek API key stays on this machine. The core
credential proxy (credential_proxy_serve) gets a route to DeepSeek's API (DEEPSEEK_API_URL, default
https://api.deepseek.com; a gateway's may carry a path prefix) that adds the api-key DEEPSEEK_AUTH
names as `x-api-key`: its Anthropic-compatible Messages API, which dsh speaks, the model list and the
Search and Fetch APIs of its web tools. The container gets DEEPSEEK_BASE_URL pointed at the route and
DEEPSEEK_API_KEY set to the placeholder.

And a per-run DSH_HOME (~/.dsh: its sessions), the run's home copy in the agent service (AGT-62), so a
resumed run carries on its conversation; the service removes it once the run is deleted for good (AGS-05).
"""
from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

PROXY_PORT = 47940
API_URL = "https://api.deepseek.com"
URL = re.compile(r"https?://[^\s/]+(/\S*)?")


def register(api):
    api.on_start(start)
    api.forget_run(forget)


def _homes(env) -> Path:
    """Where every run's DSH_HOME was on this machine before the agent service kept them."""
    return Path(env.get("XDG_STATE_HOME") or f"{env.get('HOME', '')}/.local/state") / "claude-sandbox/deepseek-home"


def start(run):
    env = run.env
    url = env.get("DEEPSEEK_API_URL") or API_URL
    if not URL.fullmatch(url):
        run.die(f"DEEPSEEK_API_URL must be an http(s) URL (got: {url})")
    if env.get("DEEPSEEK_AUTH"):
        run.credential_proxy_serve("deepseek", [{
            "name": "deepseek", "port": PROXY_PORT, "upstream": url[:-1] if url.endswith("/") else url, "containers": "sandbox",
            "allowPaths": ["/anthropic/", "/models", "/v1/tools/"], "allowMethods": ["GET", "POST", "DELETE"],
            "auth": {"credential": env["DEEPSEEK_AUTH"], "header": "x-api-key"}, "rewriteUrls": False, "stream": True,
            "brief": False, "containerEnv": {"DEEPSEEK_BASE_URL": f"http://127.0.0.1:{PROXY_PORT}/anthropic"},
            "credentialEnv": ["DEEPSEEK_API_KEY"]}])
    elif not run.agent_auth_provided():
        run.die("DeepSeek needs an API key: pick an api-key authentication (from platform.deepseek.com) as the API key "
                "of the deepseek agent")

    # The run's home copy, the agent service's (AGS-02, AGT-62); one this agent kept itself before is moved there (AGS-07).
    run.pass_mount(run.agent_home(), "/home/node/.dsh")

    # The role's model for the run's project group (the sandbox's AGENT_MODEL); unset: deepseek-v4-pro (chat.mjs).
    if env.get("AGENT_MODEL"):
        run.pass_value("DEEPSEEK_MODEL", env["AGENT_MODEL"])


def forget(run_id):
    """The run is gone for good: the agent service removes its DSH_HOME (AGS-05); one this agent kept
    itself before, never moved there, goes too."""
    home = _homes(os.environ) / run_id
    if home.is_symlink() or (home.exists() and not home.is_dir()):
        home.unlink()
    elif home.exists():
        shutil.rmtree(home)
