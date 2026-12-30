"""Not a test: our real credential proxy with the claude agent's own `anthropic` route on a (made-up) login that the agent service keeps, held until
$HOLD/stop is there. Its upstream is claude_api.py in place of api.anthropic.com. $HOLD/token: a run container's token; $HOLD/port: the proxy's port."""
import json, os, socket, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import claude_api
from acceptance.credproxy import Proxy, NAME
from acceptance.services import address_of, needs_services, reachable, settings_of, token

def test_hold(machine):
    hold = Path(os.environ["HOLD"]); needs_services()
    machine.profiles("claude", {"name": "main", "agentVersion": "2.1.358"}); machine.login("claude")
    done = machine.run().ok(); route = json.loads(json.dumps(done.routes["anthropic"]))
    with socket.socket() as s: s.bind((reachable(), 0)); port = s.getsockname()[1]
    api = claude_api.serve(reachable(), port, str(hold / "api.log"), "login-secret"); api.url = f"http://{reachable()}:{port}"
    env = {"HOME": str(machine.sb.home), "SANDBOX_SETTINGS_DIR": str(settings_of(machine.sb)), "TMPDIR": machine.sb.env["TMPDIR"], "PATH": os.environ["PATH"]}
    run = "0a1b2c-00000000"; p = Proxy(machine.sb.home, run, "claude", [route], api, env)
    (hold / "route.json").write_text(json.dumps({k: v for k, v in route.items() if k != "upstream"}))
    (hold / "env").write_text(f"CLAUDE_CODE_OAUTH_TOKEN={done.env['CLAUDE_CODE_OAUTH_TOKEN']}\nANTHROPIC_BASE_URL={done.env['ANTHROPIC_BASE_URL']}\n")
    (hold / "token").write_text(token(machine.sb.home, f"container@{run}")); (hold / "port").write_text(str(address_of(machine.sb.home, NAME)[1]))
    end = time.time() + 14400
    while time.time() < end and not (hold / "stop").exists(): time.sleep(0.5)
    p.stop()
