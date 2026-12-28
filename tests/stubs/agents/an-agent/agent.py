"""A stand-in agent's host side: the run's copy of the user's config directory without its login, and its token through the credential proxy."""
from pathlib import Path

from interfaces.service.host.client import Error

LOGIN = "login.json"
PORT = 47900
ON, OFF = ("1", "true", "yes", "on"), ("0", "false", "no", "off")


def register(api):
    api.on_home(home)
    api.on_start(start)


def home(run):
    mount = run.env.get("AN_AGENT_HOME_MOUNT") or "0"
    if mount not in ON + OFF:
        run.die(f"AN_AGENT_HOME_MOUNT must be 0 or 1 (got: {mount})")
    if mount in OFF:
        return
    configured = run.env.get("AN_AGENT_HOME_DIR") or "~/.an-agent"
    source = Path(run.env.get("HOME", ""), configured[2:]) if configured.startswith("~/") else Path(configured)
    copy = run.agent_home()
    try:
        run.agent_home_copy(source, ".", (LOGIN,))
    except Error as e:
        if e.kind != "not_found":
            raise
        run.die(f"there is no config directory at {source} (AN_AGENT_HOME_DIR), or turn AN_AGENT_HOME_MOUNT off: {e.message}")
    run.pass_volume(copy, "/home/node/.an-agent")


def start(run):
    if run.env.get("AGENT_MODEL"):
        run.pass_value("AN_AGENT_MODEL", run.env["AGENT_MODEL"])
    if run.env.get("AGENT_EFFORT"):
        run.pass_value("AN_AGENT_EFFORT", run.env["AGENT_EFFORT"])
    if auth := run.env.get("AN_AGENT_AUTH"):
        run.credential_proxy_serve("an-agent", [{
            "name": "an-agent", "port": PORT, "upstream": "https://api.example.com", "containers": "sandbox", "allowPaths": ["/v1/"],
            "auth": {"provider": str(Path(__file__).resolve().parent / "host/credentials.py"), "options": {"credential": auth}}, "brief": False,
            "containerEnv": {"AN_AGENT_URL": f"http://127.0.0.1:{PORT}"}, "credentialEnv": ["AN_AGENT_TOKEN"]}])
