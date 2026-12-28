"""What the dev-server plugin lists of a run's demo, by its own code: listed(run_id, port) the entries it keeps for a run whose demo listens on `port`: {key: text}, as its own hook puts them in the plugin data
service (DATA-09); items(entries, run) what its source makes of them, the project's `live` items. The hook runs in this process, handed a stand-in for the run's helpers (Run): so no test names a field of the
item. At the addresses that its container has by the runtime's word (NOBODY) nobody answers: it is found by its name alone."""
import json
import os
import types

from interfaces.plugin.host.api import Api, plugin_config
from support.harness import REPO, load

from acceptance.demos import NOBODY
from acceptance.services import until

PLUGIN = REPO / "plugins/dev-server"


class Entries:
    """The run's entries in the plugin data service, as a hook writes them and, `run` named, a source reads them."""

    def __init__(self, kept: dict | None = None, run: str = ""):
        self.kept, self.run = dict(kept or {}), run

    def put(self, scope, key, data, run=None):
        self.kept[key] = data

    def append(self, scope, key, line, run=None):
        self.kept[key] = self.kept.get(key, "") + line + "\n"

    def get(self, scope, key, run=None):
        return self.kept.get(key)

    def remove(self, scope, key, run=None):
        self.kept.pop(key, None)

    def list(self, scope, prefix=None, run=None):
        keys = sorted(k for k in self.kept if k.startswith(prefix or ""))
        return keys if run or not self.run else {self.run: keys}


class Run:
    """What the plugin's hook is handed of a run, its containers as the runtime port answers them (ARCHITECTURE.md › The runtime port)."""

    def __init__(self, run_id: str, port: int):
        config = {"plugins": {"dev-server": {"command": f"serve --port {port}", "port": port}}}
        self.data, self.registered = Entries(), []
        self.env = {**os.environ, "RUN_ID": run_id, "SANDBOX_ROLE": "coder", "SANDBOX_DEMO": "1", "PROJECT_CONFIG_JSON": json.dumps(config)}
        self.who = "Plugin 'dev-server'"

    def config(self, filter=".", default=None):
        return plugin_config(self.env, "dev-server", filter, default)

    def die(self, message):
        raise AssertionError(f"dev-server refuses the run: {message}")

    def pass_value(self, *_):
        pass

    def plugin_siblings(self):
        return []

    def plugin_spec(self, *_):
        return []

    def agent_home_spec(self):
        return []

    def workspace_mirror(self):
        return "mirror"

    def register_container(self, spec):
        self.registered.append(spec)
        return spec["name"]

    def runtime(self, op, args=None):
        assert op == "workload.inspect", f"the check itself: dev-server asks for {op}, which the stand-in does not answer"
        beside = args["name"] in [s["name"] for s in self.registered]
        return {"id": "c" * 64, "name": args["name"], "image": "sha256:" + "a" * 64, "state": "running", "exit": None, "started": "2026-12-01T00:00:00Z", "labels": {},
                "networks": {"0a1b2c3d-demo-out": NOBODY, "0a1b2c3d-demo-served": NOBODY} if beside else {"0a1b2c3d-agent-out": "198.18.255.1"}, "mounts": []}

    def on_exit(self, fn):
        pass


def registered() -> Api:
    api = Api("dev-server", PLUGIN)
    load("plugins/dev-server/plugin.py").register(api)
    return api


def items(entries: dict, run: str) -> list[dict]:
    """The `live` items the plugin's sources make of a run's entries; `run` its id on the services."""
    view = types.SimpleNamespace(data=Entries(entries, run), env=dict(os.environ), config=lambda filter=".", default=None: default, note=lambda text: None, project="proj", name="dev-server", dir=PLUGIN)
    return [item for source in registered().sources.values() for item in (source.fn(view) or {}).get("live", [])]


def listed(run_id: str, port: int) -> dict:
    run = Run(run_id, port)
    for hook in registered().starts:
        hook(run)
    assert until(lambda: items(run.data.kept, run_id), 60, 0.05), f"DEV-59: the plugin lists no demo: it kept {run.data.kept}"
    return dict(run.data.kept)
