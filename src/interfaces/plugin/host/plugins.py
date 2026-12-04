"""Which plugins run. A plugin is a directory under plugins/ with a plugin.json manifest and
optional lifecycle scripts, one per privilege stage:

    host.sh        sourced on the host by plugins.sh, beside this file — validates config, adds to SANDBOX_SPEC
    web.sh         sourced on the host by `run.sh --web` — what the web UI shows for a project
    root-init.sh   sourced in the container as root: setup that needs root, not a boundary
    agent-init.sh  sourced in the container as the unprivileged 'node' user

Enablement is resolved ONCE here, from the run's configuration (`project`: what the driver
interface loaded, with its `plugin_setting(plugin, key)`, `config` and `config_file`), and handed
to the stages and the container as $ENABLED_PLUGINS.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from orchestration.host import SANDBOX, Die

ON, OFF = {"1", "true", "yes", "on"}, {"0", "false", "no", "off"}
ENABLED_BY = ("switch", "settings")  # what switches a plugin on: its `enabled`, or its settings


@dataclass
class Plugin:
    name: str
    priority: float = 50
    required_agent: str = ""
    enabled_by: str = "switch"            # "switch": its `enabled`; "settings": any of its settings set
    conflicts: list = field(default_factory=list)
    required_env: list = field(default_factory=list)
    provides: list = field(default_factory=list)
    requires: list = field(default_factory=list)
    settings: list = field(default_factory=list)  # as declared: its "auth" ones name authentications (auth.py)


def plugin_root(env: dict) -> Path:
    return Path(env.get("PLUGIN_ROOT") or SANDBOX / "plugins")


def discover(root: Path) -> list[Plugin]:
    """Every plugin on disk, in priority order (then by name)."""
    if not root.is_dir():
        raise Die(f"Plugin directory not found: {root}")
    found = []
    for path in sorted(root.glob("*/plugin.json")):
        try:
            m = json.loads(path.read_text())
            if not isinstance(m, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            raise Die(f"Malformed manifest: {path}") from None
        try:
            priority = m.get("priority")
            enabled_by = m.get("enabledBy", "switch")
            if enabled_by not in ENABLED_BY:
                raise ValueError
            found.append(Plugin(path.parent.name, float(50 if priority is None else priority),
                                m.get("requiredAgent") or "", enabled_by,
                                *(list(m.get(k) or []) for k in ("conflicts", "requiredEnv", "provides", "requires")),
                                [s for s in m.get("settings") or [] if isinstance(s, dict)]))
        except (TypeError, ValueError):
            raise Die(f"Malformed manifest: {path}") from None
    if not found:
        raise Die(f"No plugins found in {root}")
    return sorted(found, key=lambda p: (p.priority, p.name))


def resolve(plugins: list[Plugin], env: dict, project, agent: str) -> list[Plugin]:
    """The plugins that will run, in priority order: those the run's configuration switches on (its
    section's "enabled"), and those enabled by their settings ("enabledBy": "settings") that it sets
    any of. A plugin is off until then."""
    enabled = []
    for p in plugins:
        value = project.plugin_setting(p.name, "enabled")
        source = f'{project.config_file} (.plugins["{p.name}"].enabled)'
        if p.enabled_by == "settings":
            if value:
                raise Die(f'{source}: {p.name} has no switch: it runs once any of its settings is set.')
            value = "true" if configured(p, project) else ""
        if not value or value in OFF:
            continue
        if value not in ON:
            raise Die(f"{source} must be 0 or 1 (got: {value})")
        # A plugin tied to one agent is silently dropped when another agent runs, rather than failing.
        if p.required_agent and p.required_agent != agent:
            continue
        enabled.append(p)
    return enabled


def configured(p: Plugin, project) -> bool:
    """Whether the run's configuration (the project's file, its group's, its role's) sets any of the
    plugin's settings to anything but nothing (null, "", [], {}). A form leaves a switch at its
    default unset, so a plugin of switches runs once one of them is switched on."""
    section = ((project.config or {}).get("plugins") or {}).get(p.name)
    if not isinstance(section, dict):
        return False
    for spec in p.settings:
        value = section.get(spec.get("key"))
        if value not in (None, "", [], {}):
            return True
    return False


def validate(enabled: list[Plugin], everything: list[Plugin], env: dict) -> None:
    """Refuses a mix that cannot run: conflicting plugins, unset required settings, a capability
    nobody provides."""
    names = {p.name for p in enabled}
    for p in enabled:
        for other in p.conflicts:
            if other in names:
                raise Die(f"Plugins '{p.name}' and '{other}' cannot be enabled together. Disable one of them "
                          "in the project's file.")
    provided = set()
    for p in enabled:
        for var in p.required_env:
            if not env.get(var):
                spec = next((s for s in p.settings if s.get("env") == var), {})
                raise Die(f"Plugin '{p.name}' requires its {spec.get('label') or var} to be set in the project's file"
                          + (f' (.plugins["{p.name}"].{spec["key"]})' if spec.get("key") else ""))
        provided.update(p.provides)
    for p in enabled:
        for cap in p.requires:
            if cap not in provided:
                providers = ",".join(q.name for q in everything if cap in q.provides)
                raise Die(f"Plugin '{p.name}' requires the '{cap}' capability. "
                          f"Enable one of: {providers or '<none available>'}")
