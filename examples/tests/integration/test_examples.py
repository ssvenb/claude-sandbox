"""The example configuration and this project's own demo (examples/), run with the real plugins, agents, services and drivers of the checkout."""
import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import urllib.request

from support.harness import REPO, settings_folder

from acceptance.services import Block

EXAMPLES = REPO / "examples"


def test_example_project_config_is_accepted(sb):
    """.claude-sandbox.example.json is documentation, so it must at least load and validate."""
    file = settings_folder(sb.env) / "auth.json"  # the authentications it names, complete ones: they are entered with it
    file.parent.mkdir(parents=True, exist_ok=True)
    google = {"type": "gcp-service-account", "serviceAccount": "a@p.iam.gserviceaccount.com"}
    file.write_text(json.dumps({"cribl": {"type": "oauth2-client", "tokenUrl": "https://x.example/token", "clientId": "c", "clientSecret": "s"}, "azure-openai": {"type": "api-key", "key": "k"},
                                "gcs-reader": google, "data": google, "coder": {"type": "github-app", "appId": "1"}}))
    sb.config(json.loads((EXAMPLES / ".claude-sandbox.example.json").read_text()))  # each key where it belongs
    sb.staged().ok()


def test_this_projects_demo_starts_and_takes_what_its_setup_enters(tmp_path):
    """The command and the setup as they are, but for the pages' build and the environment's: the services, the job executor and the web UI come up, and the group, the project and the session are entered.
    With ports, a home and programs of its own, no `docker` among them and no broker: nothing of it reaches a sandbox that this machine really has."""
    server = json.loads((EXAMPLES / "projects/claude-sandbox.json").read_text())["plugins"]["dev-server"]
    [setup], (builds, starts, command) = server["demoSetup"], server["command"].partition("P=$PWD/.venv/bin/python")
    assert builds == "npm run build --prefix web && uv sync --frozen --no-dev --group drivers --inexact && "
    block = Block()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = str(s.getsockname()[1])
    tools = tmp_path / "bin"
    tools.mkdir()
    for tool in ("sh", "env", "curl", "sleep", "mkdir", "dirname", "readlink", "git", "jq", "nohup"):
        (tools / tool).symlink_to(shutil.which(tool))
    env = {"HOME": str(tmp_path / "home"), "PATH": str(tools), "LANG": "C.UTF-8", "CLAUDE_SANDBOX_SERVICES": block.value, "CLAUDE_SANDBOX_BROKER": "", "CLAUDE_SANDBOX_STACK": ""}
    ours = lambda text: text.replace("8790", port).replace("/tmp/demo-session.log", str(tmp_path / "asked"))  # noqa: E731
    with open(tmp_path / "said", "wb") as said:
        demo = subprocess.Popen(["sh", "-c", ours(starts + command)], cwd=block.tree(), env=env, stdin=subprocess.DEVNULL, stdout=said, stderr=said, start_new_session=True)
    try:
        asking = ["sh", "-c", ours(setup).removesuffix(" &")]
        done = subprocess.run(asking, env=env, stdin=subprocess.DEVNULL, timeout=60, check=False)
        why = (tmp_path / "said").read_text()[-3000:] + (tmp_path / "asked").read_text()[-1500:]
        assert done.returncode == 0, why
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/state", timeout=20) as answer:
            state = json.load(answer)
        assert state["project_groups"] == {"demo": "demo"} and [s["project"] for s in state["sessions"]] == ["demo"], why
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(demo.pid, signal.SIGKILL)
        demo.wait()
        block.release()
