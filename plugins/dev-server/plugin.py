"""The dev-server plugin's host side: the project's server command, from its config —

    { "plugins": { "dev-server": { "command": "pnpm dev --host 0.0.0.0 --port 3000", "port": 3000,
                                   "demoSetup": ["./scripts/seed-demo-data"],
                                   "ignore": [".next", "next-env.d.ts"] } } }

The command runs in the sandbox at every boot, for the agent's own checks (agent-init.sh); nothing
there is published. With a port, and where the run's role has `demo` on (SANDBOX_DEMO, the core's:
DEV-74), it runs a second time for you: once the run's container is up, a sibling one from the same
image serves the agent's checkout (the run's mirror), runs demoSetup first, restarts the command when
a file changes that neither git nor .ignore's name patterns ignore (bin/demo-server), and its port
is published for the run's session: a button in its chat, a demo tag on its branch's heading in the
dashboard's running now (WEB-229). At most one
running session of a branch has one: the core refuses another before it starts (the branch's demo
lock, DEV-80). The manifest's `demo` names the settings the core needs on to give a run one. The
agent's code runs in there, never on this machine. It gets what the sibling plugins hand the
sandbox, and with .agentHome true the agent's home (the run's copy of your ~/.claude, when the
sandbox has it too: settings and conversations, never your login), never the App key or the host's
Docker socket.

No command → the plugin does nothing, which is why it can stay on by default. A project whose .run
is false (one an agent must only read the code of, never run) starts neither (DEV-93); one that sets
it to anything else is refused (DEV-94).

    on_start      DEV_SERVER_COMMAND for the sandbox; the demo container, started in the background
                  once the run's container runs; the exit hook removes it
    demos         each run's demo, as `live` items (every 2 s): a button in its session's chat, and a
                  demo tag on its branch's heading in the dashboard's running now (WEB-229), as the
                  runs' host stages keep them: each run's entry `items` in the plugin data service (DATA-09)
"""
import json
import os
import re
import threading

from common.host import debug_on, say, stamped, warn

LIVE = 2  # seconds between two looks at the runs' demos: what comes and goes within seconds
SETTING = '.plugins["dev-server"]'
DEMO = re.compile(r"sandbox-demo-([0-9a-f]{6})")
ITEMS = "items"  # the run's entry in the plugin data service its web UI items are kept in (DATA-09)


def register(api):
    api.on_start(start)
    api.source("demos", LIVE, demos)


def text(value) -> str:
    """A setting as plugin_config gives it: a string as it is, anything else as compact JSON."""
    return value if isinstance(value, str) else json.dumps(value, separators=(",", ":"), ensure_ascii=False)


LOG = "demo.log"  # the run's entry of the plugin data service the demo's start is said in (DATA-10)


def publish(run, item: dict | None = None) -> None:
    """The run's link for the web UI (its chat's button, its branch's tag), or none: the run's entry
    `items` in the plugin data service (DATA-09), the list of the run's items as JSON, put whole (the
    source reads it whole or not at all), removed with None."""
    if item:
        run.data.put("run", ITEMS, json.dumps([item]))
    else:
        run.data.remove("run", ITEMS)


# --- the run ---------------------------------------------------------------------------------------

def start(run):
    # As JSON, so that a string "false" (or "true") is refused, not taken for the switch (DEV-94).
    on = run.config(".run", True)
    if not isinstance(on, bool):
        run.die(f"{SETTING}.run must be true or false.")
    # Checked on every run, whether or not it gets a demo (DEV-95, DEV-97, DEV-98, DEV-105). As JSON, so that
    # a string "5173" or "true" is refused, not taken for the number or the switch.
    # Set to null is set, and refused too (DEV-97): only a port left out means none.
    port = run.config('if has("port") then .port else "unset" end')
    if port == "unset":
        port = None
    elif not (isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535):
        run.die(f"{SETTING}.port must be a whole number from 1 to 65535 (got: {json.dumps(port)}).")
    setup = run.config(".demoSetup", [])
    if not (isinstance(setup, list) and all(isinstance(s, str) for s in setup)):
        run.die(f"{SETTING}.demoSetup must be an array of strings.")
    ignore = run.config('if has("ignore") then .ignore else [] end')  # null is set, and refused, as port's
    if not (isinstance(ignore, list) and all(isinstance(p, str) and p and "/" not in p for p in ignore)):
        run.die(f"{SETTING}.ignore must be an array of file or folder names or name patterns, none empty or with a /"
                f" (got: {json.dumps(ignore)}).")
    home = run.config(".agentHome", False)
    if not isinstance(home, bool):
        run.die(f"{SETTING}.agentHome must be true or false.")
    command = text(run.config(".command", ""))
    if not command:
        return
    if not on:
        say("⏭️  dev-server: the project's server is not run (its .run is false)")
        return
    run.pass_value("DEV_SERVER_COMMAND", command)
    say(f"🚀 dev-server: starting `{command}` at boot")

    # No port → no demo container: the server runs in the sandbox alone. Nor without a demo for the
    # run's role (DEV-75): a role whose `demo` is off or unset, or no role.
    if port is None:
        return
    if (run.env.get("SANDBOX_DEMO") or "0") != "1":
        say(f"⏭️  dev-server: no demo container (the role {run.env.get('SANDBOX_ROLE') or '<none>'} has no demo)")
        return

    # What the sibling plugins hand the sandbox (plugin_siblings: a proxy's sockets, certificates,
    # Sysbox and its Docker daemon): the demo container takes their spec entries and runs their
    # container stages (bin/demo-server). And, with .agentHome true, the agent's home
    # (AGENT_HOME_SPEC: Claude's copy of your ~/.claude, without your login: DEV-66).
    siblings = run.plugin_siblings()
    spec = list(run.plugin_spec(*siblings))
    if home:
        spec += run.agent_home_spec()

    # The run's mirror of /workspace, which the demo container serves (the core's).
    mirror = run.workspace_mirror()

    # Where the web UI listens (drivers/web/main.py exports it for every run it starts), so the link
    # works from wherever the page was opened: {host} is the name the page was opened by. Behind
    # drivers/web/serve-oauth.py's sign-in (SANDBOX_WEB_SUBDOMAINS) the port listens on loopback
    # alone, anywhere else it would skip the sign-in, and the link is the web UI's subdomain
    # <RUN_ID>-<port>.<its host>, which its server relays to the item's `upstream`.
    via_web = run.env.get("SANDBOX_WEB_SUBDOMAINS") or ""
    bind = "127.0.0.1" if via_web else run.env.get("SANDBOX_WEB_BIND") or "127.0.0.1"
    host = "{host}" if bind in ("0.0.0.0", "127.0.0.1") else run.env.get("SANDBOX_WEB_NAME") or bind
    run_id = run.env["RUN_ID"]
    name = f"sandbox-demo-{run_id}"

    # The demo container, as the broker's sandbox.create takes it (layer 2's sandbox_docker.py).
    # Its env holds what the plugins pass it (tokens): on stdin, never an argument (#84).
    base = json.loads(run.sandbox_docker("spec", spec))
    request = {**base, "name": name, "remove": True, "entrypoint": "/opt/plugins/dev-server/bin/demo-server",
               "mounts": (base.get("mounts") or []) + [{"source": mirror, "target": "/workspace"}],
               "ports": (base.get("ports") or []) + [{"container": port, "host_ip": bind}],
               "env": {**(base.get("env") or {}), "DEMO_SERVER_PLUGINS": " ".join(siblings), "HOST_UID": str(os.getuid()),
                       "DEMO_SERVER_COMMAND": command, "DEMO_SERVER_IGNORE": json.dumps(ignore),
                       "DEMO_SERVER_SETUP": json.dumps(setup, separators=(",", ":"), ensure_ascii=False)}}

    # In the background: the image is built and the container started only after the host stages.
    # Its log is the run's entry LOG of the plugin data service (DATA-10): no file of the plugin's own.
    stop = threading.Event()

    def demo():
        def note(level, line):
            """A line of the demo's log, in the diagnostics' format (LOG-15); debug only where asked (LOG-12)."""
            if level == "debug" and not debug_on():
                return
            try:
                run.data.append("run", LOG, stamped(level, "dev-server", line))
            except Exception:  # noqa: BLE001 - the service gone (the run's process killed): nowhere to say it
                pass
        try:
            leftovers(run, note)
            while True:
                image = running_image(run, f"sandbox-{run_id}")
                if image or stop.wait(2):
                    break
            if stop.is_set():
                return
            run.sandbox_docker("run", {**request, "image": image, "detach": True})
            if stop.is_set():  # the run ended meanwhile: its exit hook may have looked already
                remove(run, name)
                return
            ports = json.loads(run.sandbox_docker("sandbox.inspect", {"id": name})).get("ports") or []
            published = next((p["host_port"] for p in ports if p.get("container") == port and p.get("host_port")), None)
            url = f"//{run_id}-{port}.{{hostport}}/" if via_web else f"http://{host}:{'null' if published is None else published}/"
            publish(run, {"run_id": run_id, "ref": "demo", "demo": True, "url": url, "port": port,
                          "upstream": ["127.0.0.1", published], "title": f"The run's checkout, served by {name}"})
            note("info", f"run {run_id}: the demo {name} serves at {url}")
        except Exception as e:  # noqa: BLE001 - said in its log, as the bash one's failures were
            said = str(e) or "no reason given"
            why = said.strip().splitlines()[0]  # what follows (a command's trace) at debug alone (LOG-06)
            note("error", f"run {run_id}: the demo {name} did not start: {why}; the run goes on without it")
            if why != said.strip():
                note("debug", said)
            # LOG-05: its user warned, what failed and what happens next
            warn("dev-server", f"the demo {name} did not start: {why}; the run goes on without it "
                               f"(log: the run's entry {LOG} of the plugin data service)")

    thread = threading.Thread(target=demo, name=f"dev-server-{run_id}", daemon=True)
    thread.start()
    say(f"🧪 dev-server: starts with the container (log: the run's entry {LOG} of the plugin data service)")

    def tidy():
        stop.set()
        thread.join(30)
        remove(run, name)
        try:
            run.data.remove("run", LOG)
        except Exception:  # noqa: BLE001 - the service may be gone; the entry goes with the run (forget_run)
            pass
        try:
            publish(run)
        except Exception as e:  # noqa: BLE001 - the service may be gone; its item goes with the run (forget_run)
            warn("dev-server", f"the demo's link stays listed until the run is deleted: {e}")
    run.on_exit(tidy)


def running_image(run, container: str):
    """The image of the run's own container once it runs (not once it is created: a sweep between
    the two would take a fresh demo for a leftover), else None."""
    try:
        found = json.loads(run.sandbox_docker("sandbox.inspect", {"id": container}))
    except Exception:  # noqa: BLE001 - not there yet
        return None
    return found.get("image") or None if isinstance(found, dict) and found.get("running") else None


def remove(run, name: str) -> bool:
    try:
        run.sandbox_docker("sandbox.remove", {"id": name, "force": True})
        return True
    except Exception:  # noqa: BLE001 - gone already
        return False


def leftovers(run, note) -> None:
    """Removes every demo container whose run has no running session left (DEV-92): whose run's own
    container (sandbox-<RUN_ID>) is not running. A demo container starts only once its run's runs,
    and goes with it (the exit hook); one left behind lost its run to a crash, a reboot or a SIGKILL of its run's process, where the
    Python exit hook does not run (DEV-61's note), and this
    run's own, one a resumed run left, would keep its new one from starting. "Its run's container is
    not running" stands for "its run has no running session", which only the session daemon knows
    and no plugin asks."""
    try:
        listed = json.loads(run.sandbox_docker("sandbox.list", {}))
    except Exception:  # noqa: BLE001 - nothing to sweep with
        return
    running = {c.get("name") for c in listed if c.get("running")}
    for c in listed:
        m = DEMO.fullmatch(c.get("name") or "")
        if m and f"sandbox-{m[1]}" not in running and remove(run, m[0]):
            note("info", f"removed {m[0]}, which its run left behind")


# --- the project's view ----------------------------------------------------------------------------

def demos(view):
    """Each run's demo while it runs: the runs' entries `items` (DATA-09), each item with its `run_id`."""
    found = []
    for run, keys in view.data.list("run").items():
        if ITEMS not in keys:
            continue
        try:
            listed = json.loads(view.data.get("run", ITEMS, run=run) or "[]")
        except ValueError:  # not ours to read
            continue
        found += [i for i in listed if isinstance(i, dict)] if isinstance(listed, list) else []
    return {"live": found}
