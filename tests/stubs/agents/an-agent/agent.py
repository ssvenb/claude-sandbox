"""A stand-in agent's host side: the run's home copy, and its token through the credential proxy."""
from pathlib import Path

PORT = 47900


def register(api):
    api.on_home(home)
    api.on_start(start)


def home(run):
    """The run's home copy, where the test wants its conversations to outlive its container."""
    if run.env.get("AN_AGENT_KEEPS_HOME"):
        run.pass_volume(run.agent_home(), "/home/node/.an-agent")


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
