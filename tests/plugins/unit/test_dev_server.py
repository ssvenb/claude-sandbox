"""plugins/dev-server: its command, and the demo container beside the sandbox."""
import json
import os
import signal
import subprocess
import time

import pytest
from support.harness import REPO

# --- dev-server ------------------------------------------------------

def test_dev_server_passes_its_command_only_when_configured(sb):
    assert sb.plugin("dev-server").ok().args == []
    sb.config({"plugins": {"dev-server": {"command": "pnpm dev --port 3000"}}})
    run = sb.plugin("dev-server").ok()
    assert run.env == {"DEV_SERVER_COMMAND": "pnpm dev --port 3000"}


# --- dev-server's demo container ----------------------------------------------------------

DEMO = {"plugins": {"dev-server": {"command": "npm run dev -- --host 0.0.0.0 --port 5173", "port": 5173,
                                   "demoSetup": ["echo $DEMO_TOKEN >.token"]}}}


def test_dev_server_demo_needs_a_port_number_valid_setup_and_the_mirror(sb):
    sb.config({"plugins": {"dev-server": {"command": "make serve", "port": "web"}}})
    sb.plugin("dev-server").dies("port must be a port number")
    sb.config({"plugins": {"dev-server": {"command": "make serve", "port": 80, "demoSetup": "make creds"}}})
    sb.plugin("dev-server").dies("demoSetup must be an array of strings")
    sb.config(DEMO)
    sb.plugin("dev-server").dies("needs agent-workspace's mirror")


def test_dev_server_demo_takes_what_the_sibling_plugins_hand_the_sandbox(sb):
    (sb.home / ".agent-workspaces/project-20260102-abc123").mkdir(parents=True)
    (sb.home / ".claude").mkdir()
    calls = sb.tmp / "calls"
    sb.stub("docker", f'''echo "$*" >>"{calls}"
case $1 in info) echo 'runc sysbox-runc' ;; inspect) echo sha256:img ;; port) echo 127.0.0.1:49153 ;; esac
''')
    items = sb.home / ".local/state/claude-sandbox/dev-server/items.json"
    sb.config(DEMO)

    def demo_run(plugins, home=False):
        calls.unlink(missing_ok=True)
        sb.staged(f"ENABLED_PLUGINS='{plugins}'\n" + ("agent_home_stage\n" if home else "") + "plugins_host_stage\n"
                  f'until grep -q abc123 "{items}" 2>/dev/null; do sleep 0.1; done', PERMISSIONS_DOCKER="1").ok()
        return next(line for line in calls.read_text().splitlines() if line.startswith("run "))

    both = demo_run("permissions dev-server")
    assert "--runtime=sysbox-runc" in both  # permissions' Docker: Sysbox, and the daemon it starts
    assert "-e DEMO_SERVER_PLUGINS=permissions " in both
    assert ".claude" not in both  # the agent's home only with .agentHome
    sb.config({"plugins": {"dev-server": {**DEMO["plugins"]["dev-server"], "agentHome": True}}})
    copy = sb.home / ".local/state/claude-sandbox/claude-home/abc123"
    assert f"-v {copy}:/home/node/.claude" in demo_run("dev-server", home=True)  # the run's copy, never ~/.claude
    sb.config(DEMO)
    alone = demo_run("dev-server")  # what the sandbox has not, the demo has not either
    assert "--runtime" not in alone and ".claude" not in alone and "-e DEMO_SERVER_PLUGINS= " in alone


@pytest.mark.parametrize("bind, name, via_web, url", [
    (None, None, None, "http://{host}:49153/"),
    ("100.64.0.1", "box.vpn", None, "http://box.vpn:49153/"),
    # Behind serve-oauth.sh's sign-in: on loopback alone, linked as the web UI's subdomain it relays.
    ("0.0.0.0", None, "1", "//abc123-5173.{hostport}/")])
def test_dev_server_demo_runs_the_checkout_in_a_sibling_container_and_links_it(sb, bind, name, via_web, url):
    mirror = sb.home / ".agent-workspaces/project-20260102-abc123"
    mirror.mkdir(parents=True)
    calls = sb.tmp / "calls"
    sb.stub("docker", f'''echo "$*" >>"{calls}"
case $1 in
  inspect) echo sha256:img ;;
  port) echo "127.0.0.1:49153" ;;
esac
''')
    sb.config(DEMO)
    items = sb.home / ".local/state/claude-sandbox/dev-server/items.json"
    # The container comes up in the background: wait for its link, then the run ends (exit hooks).
    run = sb.staged(f'ENABLED_PLUGINS=dev-server\nplugins_host_stage\n'
                    f'until grep -q abc123 "{items}" 2>/dev/null; do sleep 0.1; done; cat "{items}"',
                    SANDBOX_WEB_BIND=bind, SANDBOX_WEB_NAME=name, SANDBOX_WEB_SUBDOMAINS=via_web).ok()
    assert run.env == {"DEV_SERVER_COMMAND": DEMO["plugins"]["dev-server"]["command"]}  # the sandbox's own
    [item] = json.loads(run.out.splitlines()[-1])
    assert item["run_id"] == "abc123" and item["url"] == url
    assert (item["port"], item["upstream"]) == (5173, ["127.0.0.1", 49153])  # what the web UI relays to
    docker_run = next(line for line in calls.read_text().splitlines() if line.startswith("run "))
    assert f"-v {mirror}:/workspace -p {'127.0.0.1' if via_web else bind or '127.0.0.1'}::5173" in docker_run
    assert '-e DEMO_SERVER_SETUP=["echo $DEMO_TOKEN >.token"]' in docker_run
    assert "--name sandbox-demo-abc123" in docker_run and docker_run.endswith(" sha256:img")
    assert "--runtime" not in docker_run and "docker.sock" not in docker_run and ".claude" not in docker_run
    assert "rm -f sandbox-demo-abc123" in calls.read_text()  # gone with the run
    assert json.loads(items.read_text()) == []


def test_dev_server_demo_runs_shared_stages_and_its_setup_then_restarts_on_changes(sb):
    work, starts = sb.tmp / "checkout", sb.tmp / "starts"
    (work / ".git").mkdir(parents=True)
    (work / "node_modules").mkdir()
    shared = sb.tmp / "plugins/a-proxy"  # a plugin host.sh shared with the demo container
    shared.mkdir(parents=True)
    (shared / "agent-init.sh").write_text(f'echo "$ENABLED_PLUGINS" >{sb.tmp}/stage; [ ! -e {work}/.token ]\n')
    proc = subprocess.Popen([REPO / "plugins/dev-server/bin/demo-server", "watch"], start_new_session=True,
                            env=sb._env({"DEMO_SERVER_DIR": work, "DEMO_SERVER_PLUGINS": "a-proxy",
                                         "SANDBOX_LIB": REPO / "src/contract/container",
                                         "PLUGIN_ROOT": sb.tmp / "plugins",
                                         "DEMO_SERVER_COMMAND": f"echo x >>{starts}; exec sleep 60",
                                         "DEMO_SERVER_SETUP": json.dumps(["echo set-up >.token"])}),
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def count(n):
        for _ in range(100):
            if starts.exists() and len(starts.read_text().split()) == n:
                return True
            time.sleep(0.1)

    try:
        assert count(1)
        assert (work / ".token").read_text() == "set-up\n"  # before the command, in the checkout
        assert (sb.tmp / "stage").read_text() == "a-proxy\n"  # the shared plugins' agent stage, before the setup
        time.sleep(1.1)  # past the start's mtime
        (work / "node_modules/dep.js").write_text("x")
        time.sleep(3)
        assert count(1)  # what tools write does not count
        (work / "app.py").write_text("x")
        assert count(2)
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
