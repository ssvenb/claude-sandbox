"""Acceptance tests of REQUIREMENTS.md's Plugins › dev-server, DATA-09 and DATA-10 (DEV-02, DEV-51, DEV-52, DEV-55, DEV-57,
DEV-59..DEV-61, DEV-74, DEV-75, DEV-93, DEV-95, DEV-97, DEV-98, DEV-99, DEV-100, DEV-103), and of the demo's own part in how it is reached (WEB-23, WEB-25). Through the
interfaces they name: the plugin's host stage (plugin.py, as a run's host stage runs it: what it
hands the sandbox, the demo container it asks Docker for, the run it refuses and what it says), its
agent stage (agent-init.sh, as the boot sources it), the agent's tools (bin/mcp-server) and the
demo container's entrypoint (bin/demo-server) run as processes."""
import json
import os
import signal
import subprocess
import time
from pathlib import Path

import pytest
from common.host import Die
from support import stages
from support.harness import REPO, load

PLUGIN = REPO / "plugins/dev-server"
COMMAND = "npm run dev -- --host 0.0.0.0 --port 5173"
SETTING = '.plugins["dev-server"]'
conftest = load("plugins/dev-server/tests/acceptance/conftest.py")
ADDRESS, published, until = conftest.ADDRESS, conftest.published, conftest.until


def passed(stage) -> dict:
    return dict(e[len("env:"):].split("=", 1) for e in stage.spec.entries if e.startswith("env:"))


def items(sb):
    """The runs' demos as the web UI gets them: dev-server's source `demos`, as the polling service runs
    it (a job of the project's configuration without a role), its `live` items (DEV-60, DATA-09)."""
    from support.harness import host_config
    from support.plugins import job, view_env
    env = sb._env({})
    projects = host_config.projects_dir(env)
    projects.mkdir(parents=True, exist_ok=True)
    config = json.loads(Path(env["PROJECT_CONFIG_FILE"]).read_text()) if env.get("PROJECT_CONFIG_FILE") else {}
    config.setdefault("plugins", {}).setdefault("dev-server", {})["enabled"] = True  # its source runs where it is on
    (projects / "project.json").unlink(missing_ok=True)
    (projects / "project.json").write_text(json.dumps(config))
    said = job(view_env(sb, {}), "source", "project", "dev-server", "demos", "30")
    assert "ok" in said, f"dev-server's source failed: {said}"
    return (said["ok"] or {}).get("live", [])


@pytest.fixture
def run(sb, hosted):
    """`run(settings, demo=True, **env)`: the dev-server host stage on the project's dev-server
    `settings`, for a run whose role has `demo` on (SANDBOX_DEMO 1) or off."""
    def go(settings, demo=True, **env):
        sb.config({"plugins": {"dev-server": settings}})
        return hosted("dev-server", SANDBOX_DEMO="1" if demo else "0", **env)
    return go


def refused(run, capfd, settings, name, demo=True):
    """The host stage refuses the run, naming `name`."""
    capfd.readouterr()
    with pytest.raises(Die):
        run(settings, demo=demo)
    err = capfd.readouterr().err
    assert name in err, err


def demo_started(docker, wait=3.0):
    """Whether a demo container was asked for within `wait` seconds."""
    end = time.time() + wait
    while time.time() < end:
        if docker.created():
            return True
        time.sleep(0.1)
    return bool(docker.created())


def agent_stage(sb, env, **more):
    """agent-init.sh as the boot sources it, with what the host stage handed: (its Run, its MCP servers)."""
    done = sb.sh(f'. {PLUGIN}/agent-init.sh\necho "MCP=${{AGENT_MCP_SERVERS:-}}"',
                 PLUGIN_DIR=PLUGIN, **{**env, **more}).ok()
    mcp = done.out.splitlines()[-1][len("MCP="):]
    return done, json.loads(mcp) if mcp else {}


@pytest.fixture
def server_env(sb):
    """Where bin/sandbox-server keeps its log and pid, and the directory standing for /workspace;
    the server's processes killed after."""
    work = sb.tmp / "work"
    work.mkdir()
    env = {"SANDBOX_SERVER_LOG": sb.tmp / "server.log", "SANDBOX_SERVER_PID": sb.tmp / "server.pid",
           "SANDBOX_SERVER_DIR": work}
    yield env
    pid = sb.tmp / "server.pid"
    if pid.exists():
        try:
            os.killpg(int(pid.read_text()), signal.SIGKILL)
        except (OSError, ValueError):
            pass


# --- DEV-97: port ----------------------------------------------------------------------------------

CONTEXTS = {  # the dev-server settings besides port, and whether the run's role has a demo
    "with a demo": ({"command": COMMAND}, True),
    "without a demo": ({"command": COMMAND}, False),
    "without a command": ({}, True),
    "with run false": ({"command": COMMAND, "run": False}, True),
}


@pytest.mark.parametrize("context", CONTEXTS)
@pytest.mark.parametrize("port", [0, 65536, 99999, "5173", None, True, 5173.5, -1, [5173]])
def test_DEV_97_a_port_that_is_not_a_whole_number_from_1_to_65535_refuses_the_run(run, capfd, docker, context, port):
    """DEV-97: port 0, 65536, 99999, the string "5173", null, true, 5173.5, -1 or a list: the host
    stage refuses the run, naming .plugins["dev-server"].port, whether or not the run has a demo."""
    settings, demo = CONTEXTS[context]
    refused(run, capfd, {**settings, "port": port}, f"{SETTING}.port", demo=demo)


@pytest.mark.parametrize("port", [1, 65535])
def test_DEV_97_a_port_from_1_to_65535_is_taken(run, docker, port):
    """DEV-97: the bounds themselves are whole numbers from 1 to 65535: the run goes on."""
    assert passed(run({"command": COMMAND, "port": port}, demo=False)) == {"DEV_SERVER_COMMAND": COMMAND}


# --- DEV-98: demoSetup -----------------------------------------------------------------------------

SETUP_CONTEXTS = {
    "without a demo": ({"command": COMMAND, "port": 5173}, False),
    "without a port": ({"command": COMMAND}, True),
    "without a command": ({"port": 5173}, True),
    "with run false": ({"command": COMMAND, "port": 5173, "run": False}, True),
}


@pytest.mark.parametrize("context", SETUP_CONTEXTS)
@pytest.mark.parametrize("setup", ["make creds", [1], [["make", "creds"]], {"0": "make creds"}])
def test_DEV_98_a_demo_setup_that_is_not_a_list_of_strings_refuses_every_run(run, capfd, docker, context, setup):
    """DEV-98: demoSetup a string, a list of a number or of a list, an object: the host stage
    refuses the run, naming .plugins["dev-server"].demoSetup, on a run with no demo too."""
    settings, demo = SETUP_CONTEXTS[context]
    refused(run, capfd, {**settings, "demoSetup": setup}, f"{SETTING}.demoSetup", demo=demo)


# --- DEV-95: agentHome -----------------------------------------------------------------------------

@pytest.mark.parametrize("context", SETUP_CONTEXTS)
@pytest.mark.parametrize("value", ["true", "false", 1, []])
def test_DEV_95_an_agent_home_that_is_not_true_or_false_refuses_every_run(run, capfd, docker, context, value):
    """DEV-95: agentHome "true", "false", 1 or []: the host stage refuses the run, naming
    .plugins["dev-server"].agentHome, on a run with no demo too."""
    settings, demo = SETUP_CONTEXTS[context]
    refused(run, capfd, {**settings, "agentHome": value}, f"{SETTING}.agentHome", demo=demo)


# --- DEV-02, DEV-93: no server, no demo, no tools --------------------------------------------------

@pytest.mark.parametrize("command", [None, ""])
def test_DEV_02_no_command_starts_no_server_no_demo_and_gives_no_tools(sb, run, docker, server_env, command):
    """DEV-02: command unset or empty (a port set, the role's demo on): no server in the sandbox, no
    demo container, no dev-server MCP tools."""
    settings = {"port": 5173, **({} if command is None else {"command": command})}
    stage = run(settings)
    assert "DEV_SERVER_COMMAND" not in passed(stage)
    _, mcp = agent_stage(sb, passed(stage), **server_env)
    assert "dev-server" not in mcp
    assert not (server_env["SANDBOX_SERVER_PID"]).exists()
    assert not demo_started(docker)


def test_DEV_93_run_false_starts_no_server_no_demo_and_gives_no_tools(sb, run, docker, server_env):
    """DEV-93: run false, with command and port, the role's demo on: neither the server in the
    sandbox nor a demo container, and no dev-server MCP tools."""
    stage = run({"command": COMMAND, "port": 5173, "run": False})
    assert "DEV_SERVER_COMMAND" not in passed(stage)
    _, mcp = agent_stage(sb, passed(stage), **server_env)
    assert "dev-server" not in mcp
    assert not (server_env["SANDBOX_SERVER_PID"]).exists()
    assert not demo_started(docker)


# --- DEV-51, DEV-52: the server in the sandbox, its tools -----------------------------------------

def test_DEV_51_DEV_52_the_server_runs_at_boot_in_the_workspace_and_the_agent_gets_its_tools(sb, run, docker, server_env):
    """DEV-51: command set, run not false: the host stage hands the sandbox the command, and the
    boot starts it in /workspace (here the test's directory); DEV-52: the agent gets the dev-server
    MCP server, whose tools are status, start, stop, restart and log."""
    command = f"pwd >{sb.tmp}/where; exec sleep 60"
    stage = run({"command": command}, demo=False)
    assert passed(stage) == {"DEV_SERVER_COMMAND": command}
    _, mcp = agent_stage(sb, passed(stage), **server_env)
    until(lambda: (sb.tmp / "where").exists() and (sb.tmp / "where").read_text().strip(), "the server's start")
    assert (sb.tmp / "where").read_text().strip() == str(server_env["SANDBOX_SERVER_DIR"])
    assert mcp["dev-server"]["args"][-1] == f"{PLUGIN}/bin/mcp-server"
    lines = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
             {"jsonrpc": "2.0", "method": "notifications/initialized"},
             {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
             {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "status", "arguments": {}}}]
    done = subprocess.run([mcp["dev-server"]["command"], *mcp["dev-server"]["args"]], capture_output=True, text=True,
                          timeout=30, input="".join(json.dumps(m) + "\n" for m in lines),
                          env=sb._env({**server_env, "DEV_SERVER_COMMAND": command, "SANDBOX_LIB": REPO / "src"}))
    answers = {a["id"]: a for a in map(json.loads, done.stdout.splitlines())}
    assert sorted(t["name"] for t in answers[1]["result"]["tools"]) == ["log", "restart", "start", "status", "stop"]
    assert answers[2]["result"]["content"][0]["text"].startswith("Running (pid ")


# --- DEV-74, DEV-75, DEV-100: which runs get a demo ------------------------------------------------

def test_DEV_74_a_role_with_demo_on_command_and_port_gets_a_demo_container(sb, run, docker):
    """DEV-74: the role's demo on, command and port set, run not false: the demo container
    (sandbox-demo-<RUN_ID>) is started, its link published."""
    stage = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's link")
    assert [c["name"] for c in docker.created()] == ["sandbox-demo-abc123"]
    stage.finish()


@pytest.mark.parametrize("demo", ["0", "", None])
def test_DEV_75_a_role_without_demo_gets_no_demo_container(sb, hosted, docker, demo):
    """DEV-75: the role's demo off, unset, or no role: no demo container, whatever the settings."""
    sb.config({"plugins": {"dev-server": {"command": COMMAND, "port": 5173, "demoSetup": ["true"], "agentHome": True}}})
    hosted("dev-server", SANDBOX_DEMO=demo)
    assert not demo_started(docker)


def test_DEV_100_no_port_gets_no_demo_container_whatever_the_role(run, docker):
    """DEV-100: no port, the role's demo on: no demo container."""
    stage = run({"command": COMMAND, "demoSetup": ["true"]})
    assert passed(stage) == {"DEV_SERVER_COMMAND": COMMAND}
    assert not demo_started(docker)


# --- WEB-23, DEV-59, DEV-60, WEB-25: how the demo is reached -----------------------------------------

WEB_UI = {"a terminal": {}, "the web UI off loopback": {"SANDBOX_WEB_BIND": "0.0.0.0"},
          "behind the sign-in": {"SANDBOX_WEB_BIND": "127.0.0.1", "SANDBOX_WEB_SUBDOMAINS": "1"}}


@pytest.mark.parametrize("web", WEB_UI.values(), ids=WEB_UI)
def test_WEB_23_DEV_59_no_port_of_the_demo_is_published_and_its_containers_name_is_listed(sb, run, docker, web):
    """WEB-23, DEV-59: from wherever the run was started, the demo's container is made with no port published
    on the host; the run's live item, marked as its demo (DEV-60), has the demo's `port` and the container's
    name, by which alone the web UI server finds it, and no address: neither one that the container has, which another's may be later, nor 127.0.0.1."""
    stage = run({"command": COMMAND, "port": 5173}, **web)
    until(lambda: items(sb), "the demo's item")
    [item] = items(sb)
    [created] = docker.created()
    stage.finish()
    assert published(created) == {}, f"WEB-23: the demo's container publishes {published(created)}"
    assert (item.get("run_id"), item.get("demo"), item.get("port")) == ("abc123", True, 5173), f"DEV-59, DEV-60: {item}"
    said = json.dumps(item)
    named = [value for value in item.values() if isinstance(value, str) and value.rstrip(".") == "sandbox-demo-abc123"]
    assert named, f"DEV-59: the demo's container's name is no field of its item: {item}"
    assert ADDRESS not in said, f"DEV-59: an address of the demo's container is listed: {item}"
    assert "127.0.0.1" not in said and "0.0.0.0" not in said, f"DEV-59: an address of the host's is listed: {item}"


def test_DEV_59_NET_03_NET_04_the_demos_container_is_on_a_network_that_leads_nowhere_and_on_one_that_leads_out(sb, run, docker):
    """DEV-59, SBX-13: the plugin has the web UI's container reach the demo (`served`, NET-03) and gives it a way out (`outbound`, NET-04): Docker has its container on a network that leads nowhere and on an outbound one."""
    stage = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's item")  # its container runs by then
    [mine] = [c["Id"] for c in json.loads((docker.dir / "containers.json").read_text()) if c["Name"] == "/sandbox-demo-abc123"]
    [created] = docker.created()
    first, on = {created["HostConfig"]["NetworkMode"], *created["NetworkingConfig"]["EndpointsConfig"]}, {}
    for n in json.loads((docker.dir / "networks.json").read_text()).values():
        if n["Name"] in first or mine in n["Containers"]:
            on[n["Name"]] = n["Internal"]
    stage.finish()
    assert sorted(on.values()) == [False, True], f"DEV-59, NET-03, NET-04: on {on}, whether each is internal"


def test_WEB_25_the_demos_container_is_told_whose_demo_it_is(sb, run, docker):
    """WEB-25: the demo container's environment has SANDBOX_DEMO_NAME=<RUN_ID>-<port>, by which a web UI
    server that runs there knows its own subdomain."""
    stage = run({"command": COMMAND, "port": 5173})
    until(docker.created, "the demo container")
    [created] = docker.created()
    stage.finish()
    given = dict(e.split("=", 1) for e in created["Env"])
    assert given.get("SANDBOX_DEMO_NAME") == "abc123-5173", f"WEB-25: {sorted(given)}"


# --- DEV-61: the demo goes with its run's session ---------------------------------------------------

def demo_there(docker) -> bool:
    """Whether Docker has the run's demo container."""
    return "/sandbox-demo-abc123" in [c["Name"] for c in json.loads((docker.dir / "containers.json").read_text())]


def test_DEV_61_when_the_runs_container_is_gone_the_demo_and_its_link_go(sb, run, docker):
    """DEV-61: once the run's container is gone (its exit hooks run, PLG-20), the demo container is
    removed and its button and tag (the published item) taken away."""
    stage = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's link")
    assert demo_there(docker), "the check itself: there is no demo container"
    stage.finish()
    assert not demo_there(docker), "DEV-61: the demo container is still there"
    assert items(sb) == []


def test_DEV_61_SBX_14_the_demo_is_tied_to_the_session_the_sandbox_service_removes_it_with(sb, run, docker):
    """DEV-61 (SBX-13, SBX-14): the session ends without the plugin's own exit hook (the run closed on the
    sandbox service, as where the run's job is killed with it): the demo container is gone within 3 s
    all the same: it is one the plugin registered as tied to the run's session."""
    from acceptance.services import SANDBOX, ask, run_entries, until as waiting
    stage = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's link")
    before = len(docker.calls("rm"))
    [service_run] = {r for r, _ in run_entries(sb.home, "dev-server") if r.startswith("abc123-")}
    said = ask(sb.home, "close_run", {"run": service_run}, name=SANDBOX[1])
    try:
        assert waiting(lambda: not demo_there(docker), 3), \
            f"DEV-61: the demo container is still there once the session ended (close_run: {said})"
        assert len(docker.calls("rm")) > before
    finally:
        stage.finish()


@pytest.mark.parametrize("settings, demo", [({"port": 5173}, False), ({}, True), ({"port": 5173, "run": False}, True), ({"port": 5173, "command": ""}, True)],
                         ids=["its role has no demo now", "no port now", "not run now", "no command now"])
def test_WEB_249_SEC_112_a_demo_an_earlier_session_left_listed_is_listed_no_more_once_the_run_starts_again(sb, run, docker, settings, demo):
    """WEB-249, SEC-112, DEV-59: a session with a demo ends without its exit hook (a power cut), so its demo stays listed, at an
    address that may be another container's by now; the run starts again, with no demo: none is listed for it."""
    before = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's item")
    until(lambda: any("sandbox-demo-abc123" in text for text in kept(sb)), "the end of the demo's start")  # said once it is listed
    stages.closed(before.credentials)  # its process gone: the services take the run as over, and no exit hook has run
    assert items(sb), "the check itself: the demo went with its session"
    run({"command": COMMAND, **settings}, demo=demo)
    assert items(sb) == [], "WEB-249: the demo of the session before is listed still"


def kept(sb) -> list[str]:
    """What dev-server keeps of the run but its items: its demo's log (DATA-10)."""
    from acceptance.services import run_entries
    return [text for (r, key), text in run_entries(sb.home, "dev-server").items() if r.startswith("abc123-") and key != "items"]


# --- DATA-09: the demo's item in the plugin data service ---------------------------------------------

def test_DATA_09_the_demos_item_is_the_runs_entry_items_in_the_plugin_data_service_not_an_items_json(sb, run, docker):
    """DATA-09: the run's demo item (DEV-60) is kept as the run's entry `items` of dev-server in the
    plugin data service (scope run; JSON text, the list of the run's items, each with its run_id), as
    dev-server's polling job finds it (DATA-05), and its source `demos` reads it back from there; no
    items.json of dev-server's own. Once the run's container is gone (DEV-61), the item is gone from
    the entry and from the source."""
    from acceptance.services import run_entries
    stage = run({"command": COMMAND, "port": 5173})
    until(lambda: items(sb), "the demo's link")
    [item] = items(sb)
    own = sorted(str(p) for p in sb.home.rglob("items.json*"))
    assert own == [], f"DATA-09: dev-server writes an items file of its own: {own}"
    kept = {run: json.loads(text) for (run, key), text in run_entries(sb.home, "dev-server").items() if key == "items"}
    assert [run for run in kept if run.startswith("abc123-")], f"DATA-09: no entry `items` of the run: {kept}"
    assert [i for listed in kept.values() for i in listed] == [item], f"DATA-09: the entry is not what the source shows: {kept}"
    stage.finish()
    assert items(sb) == []
    left = {run: json.loads(text) for (run, key), text in run_entries(sb.home, "dev-server").items() if key == "items"}
    assert not [i for listed in left.values() for i in listed], f"DEV-61, DATA-09: the item is still kept: {left}"
    assert not list(sb.home.rglob("items.json*")), "DATA-09: dev-server wrote an items file of its own"


def test_DATA_10_the_demos_log_is_a_runs_entry_of_the_plugin_data_service_no_file_of_dev_servers_own(sb, run, docker):
    """DATA-10 (SVC-50): what dev-server keeps on the host (its demo's log, what the demo's start says)
    is kept in the plugin data service, as dev-server's entry of the run (found by its polling job,
    DATA-05): no file of its own under ~/.local/state/claude-sandbox (its old dev-server/<RUN_ID>.log)
    or anywhere else in HOME outside the services' directories, while the run lasts and after."""
    from acceptance.services import STATE, run_entries
    services = [sb.home / STATE / d for d in ("plugin-data", "credentials", "sessions", "agent")]
    settings = {"command": COMMAND, "port": 5173}
    sb.config({"plugins": {"dev-server": settings}})  # the settings files run() writes first, the test's own: before
    before = {p for p in sb.home.rglob("*") if p.is_file()}
    stage = run(settings)
    until(lambda: items(sb), "the demo's link")

    def own_files():
        return sorted(str(p) for p in sb.home.rglob("*") if p.is_file() and p not in before
                      and not any(d == p or d in p.parents for d in services)
                      and not {"projects", ".agent-workspaces"} & set(p.relative_to(sb.home).parts))
    assert not (sb.home / STATE / "dev-server").exists(), \
        f"DATA-10: dev-server keeps a directory of its own: {sorted(map(str, (sb.home / STATE / 'dev-server').rglob('*')))}"
    assert own_files() == [], "DATA-10: dev-server wrote files of its own on the host"

    def logs():
        return {key: text for (r, key), text in run_entries(sb.home, "dev-server").items() if r.startswith("abc123-") and key != "items"}
    # The demo is said in the log after it is listed
    until(lambda: any("sandbox-demo-abc123" in text for text in logs().values()), "DATA-10: the demo in an entry of the run's (its log)")
    assert own_files() == [], "DATA-10: dev-server wrote files of its own on the host"
    stage.finish()
    assert own_files() == [], "DATA-10: dev-server wrote files of its own on the host"


# --- DEV-55, DEV-57, DEV-99: the demo container's entrypoint ---------------------------------------

@pytest.fixture
def demo(sb):
    """`demo(setup, command)`: bin/demo-server as the demo container runs it as node (its `watch`
    part), on a checkout of the test's standing for /workspace (`demo.work`, no .git yet): its
    output in `demo.out`. Killed after."""
    procs = []
    work = sb.tmp / "checkout"
    work.mkdir()
    out = sb.tmp / "demo.out"

    def start(setup, command):
        with open(out, "a") as f:
            procs.append(subprocess.Popen([PLUGIN / "bin/demo-server", "watch"], start_new_session=True,
                                          env=sb._env({"DEMO_SERVER_DIR": work, "DEMO_SERVER_PLUGINS": "",
                                                       "CREDENTIAL_PROXY_ROOT": sb.tmp / "no-proxy",
                                                       "SANDBOX_LIB": REPO / "src", "PLUGIN_ROOT": REPO / "plugins",
                                                       "DEMO_SERVER_COMMAND": command,
                                                       "DEMO_SERVER_SETUP": json.dumps(setup)}),
                                          stdout=f, stderr=subprocess.STDOUT))
    start.work, start.out = work, out
    yield start
    for p in procs:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass


def lines(path):
    return path.read_text().split() if path.exists() else []


def test_DEV_55_demo_setup_runs_in_order_in_the_checkout_once_it_is_there_before_the_server(sb, demo):
    """DEV-55: the demoSetup commands run in order, in /workspace once the checkout (.git) is there,
    before the server command first starts, and once each time the demo container starts."""
    log = sb.tmp / "log"
    demo([f"echo one-$(basename $PWD) >>{log}", f"echo two >>{log}"], f"echo server >>{log}; exec sleep 60")
    time.sleep(1.5)
    assert lines(log) == []  # no checkout yet
    (demo.work / ".git").mkdir()
    until(lambda: "server" in lines(log), "the server's start")
    assert lines(log) == ["one-checkout", "two", "server"]
    time.sleep(1.1)
    (demo.work / "app.py").write_text("x")
    until(lambda: lines(log).count("server") == 2, "the server's restart")
    assert lines(log).count("two") == 1  # not again on a restart
    demo([f"echo two >>{log}"], f"echo again >>{log}; exec sleep 60")  # the container starts again
    until(lambda: "again" in lines(log), "the second container's server")
    assert lines(log).count("two") == 2


def test_DEV_99_a_failing_demo_setup_command_is_warned_and_the_rest_go_on(sb, demo):
    """DEV-99: a demoSetup command that fails: a warning naming it in the demo container's output,
    then the next command and the server command."""
    log = sb.tmp / "log"
    (demo.work / ".git").mkdir()
    demo(["exit 7", f"echo next >>{log}"], f"echo server >>{log}; exec sleep 60")
    until(lambda: "server" in lines(log), "the server's start")
    assert lines(log) == ["next", "server"]
    warned = [line for line in demo.out.read_text().splitlines() if "exit 7" in line and "fail" in line]
    assert warned, demo.out.read_text()


@pytest.mark.parametrize("ignored", [".git/x", "node_modules/x.js", "a/b/node_modules/x.js", "pkg/.venv/x",
                                     "src/__pycache__/x.pyc", "web/dist/app.js"])
def test_DEV_57_a_change_restarts_the_demo_server_but_not_under_tool_directories(sb, demo, ignored):
    """DEV-57: a file under /workspace changes: the demo server restarts; a file under a directory
    named .git, node_modules, .venv, __pycache__ or dist, at any depth, does not."""
    log = sb.tmp / "log"
    (demo.work / ".git").mkdir()
    for d in ("a/b/node_modules", "node_modules", "pkg/.venv", "src/__pycache__", "web/dist", "src/deep"):
        (demo.work / d).mkdir(parents=True, exist_ok=True)
    demo([], f"echo server >>{log}; exec sleep 60")
    until(lambda: "server" in lines(log), "the server's start")
    time.sleep(1.1)
    (demo.work / ignored).write_text("x")
    time.sleep(4.5)
    assert lines(log) == ["server"], ignored
    (demo.work / "src/deep/app.py").write_text("x")
    until(lambda: lines(log).count("server") == 2, "the server's restart")


# --- DEV-103: the project's data in the demo container --------------------------------------------

@pytest.mark.parametrize("data_settings", [{}, {"readOnly": False}, {"readOnly": True}],
                         ids=["readOnly unset", "readOnly false", "readOnly true"])
def test_DEV_103_the_demo_gets_the_projects_data_read_only_whatever_read_only_says(sb, hosted, docker, data_settings):
    """DEV-103, SBX-09, SEC-18: a run with a demo (DEV-74) and data-mounts enabled: the demo container
    gets the project's data directory (DM-01) at /data read-only, whether data-mounts' readOnly is
    unset, false or true, and nothing else at /data. (What the run's own container gets, and the mode
    DM-02 gives it, is src/services/sandbox/tests/acceptance/test_data_dir.py's: the sandbox service mounts it.)"""
    sb.config({"plugins": {"dev-server": {"command": COMMAND, "port": 5173}, "data-mounts": data_settings}})
    stage = hosted("data-mounts dev-server", SANDBOX_DEMO="1")
    until(lambda: items(sb), "the demo's link")
    stage.finish()
    data = sb.home / ".local/share/claude-sandbox/data/project"
    [created] = docker.created()
    binds = created["HostConfig"].get("Binds") or []
    at_data = [b for b in binds if b.split(":")[1:2] == ["/data"]]
    assert at_data == [f"{data}:/data:ro"], binds


def test_NET_04_NET_05_the_demo_asks_for_a_network_of_its_own_and_is_on_no_shared_bridge(sb, hosted, docker):
    """NET-04, NET-05: the demo, whose code may fetch what it needs, is registered with a way out (`outbound`), which
    the sandbox service gives it as a network of its own: not Docker's shared bridge, where every container of every
    run reached it, and not none. (What such a network lets through:
    src/services/sandbox/tests/acceptance/test_run_networks.py, on a real Docker.)"""
    sb.config({"plugins": {"dev-server": {"command": COMMAND, "port": 5173}}})
    stage = hosted("dev-server", SANDBOX_DEMO="1")
    until(lambda: items(sb), "the demo's link")
    stage.finish()
    [created] = docker.created()
    mode = created["HostConfig"].get("NetworkMode")
    assert mode not in (None, "", "default", "bridge", "host", "none"), f"NET-04: the demo's network is {mode!r}"


PASSES_DATA = """
def register(api):
    api.on_start(lambda run: run.pass_data_dir("/elsewhere", False))
"""


def test_DEV_103_SBX_09_the_demo_gets_the_data_directory_through_the_sandbox_services_sibling_mount(sb, hosted, docker, tmp_path):
    """DEV-103, SBX-09: the demo's data mount is the sandbox service's, not dev-server's: a plugin of the
    run that is no sibling and not data-mounts calls run.pass_data_dir("/elsewhere", False) (read-write
    for the run's container); the demo container gets the project's data directory read-only at
    /elsewhere, and nothing at /data (dev-server mounts nothing of it itself)."""
    import shutil
    root = tmp_path / "plugins"
    shutil.copytree(PLUGIN, root / "dev-server", ignore=shutil.ignore_patterns("tests", "__pycache__", "node_modules"))
    (root / "asks-data").mkdir()
    (root / "asks-data/plugin.json").write_text(json.dumps({"name": "asks-data", "title": "asks-data", "scope": "project",
                                                             "priority": 15}))
    (root / "asks-data/plugin.py").write_text(PASSES_DATA)
    sb.roots(root)
    sb.config({"plugins": {"dev-server": {"command": COMMAND, "port": 5173}, "asks-data": {"enabled": True}}})
    stage = hosted("asks-data dev-server", SANDBOX_DEMO="1")
    until(lambda: items(sb), "the demo's link")
    stage.finish()
    data = sb.home / ".local/share/claude-sandbox/data/project"
    [created] = docker.created()
    binds = created["HostConfig"].get("Binds") or []
    assert [b for b in binds if b.split(":")[1:2] == ["/elsewhere"]] == [f"{data}:/elsewhere:ro"], \
        f"SBX-09: the demo container does not get the project's data directory read-only at /elsewhere: {binds}"
    assert [b for b in binds if b.split(":")[1:2] == ["/data"]] == [], f"DEV-103: dev-server mounts /data itself: {binds}"
