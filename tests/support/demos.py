"""A stand-in plugin that gives a run a demo (`demo` in its manifest), for tests of whoever starts such runs."""
import json
from pathlib import Path

from interfaces.plugin.host import plugins


def demo_plugin(root: Path, monkeypatch) -> None:
    """`with-demo` under `root`, where this process finds its plugins from now on: with its `command` and its `port` set, a run whose role has `demo` gets one."""
    (root / "with-demo").mkdir(parents=True)
    (root / "with-demo/plugin.json").write_text(json.dumps({"name": "with-demo", "title": "With Demo", "demo": ["command", "port"], "settings": [
        {"key": "command", "type": "string"}, {"key": "port", "type": "integer"}]}))
    monkeypatch.setattr(plugins, "ROOT", root)
