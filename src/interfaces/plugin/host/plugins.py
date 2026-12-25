"""Which plugins run. A plugin is a directory under plugins/ with a plugin.json manifest and
optional lifecycle scripts, one per privilege stage:

    plugin.py      its host side, in Python: register(api) says what it does (api.py beside this file)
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

from common.host import SANDBOX, Die

ON, OFF = {"1", "true", "yes", "on"}, {"0", "false", "no", "off"}
PLUGIN_PY, BASH_HOST_SIDE = "plugin.py", ("host.sh", "web.sh")  # its host side; what is refused in its place (PLG-39)
ENABLED_BY = ("switch", "settings")  # what switches a plugin on: its `enabled`, or its settings
TYPES = ("string", "boolean", "number", "integer", "object", "array")  # a declared field's type: JSON's names (PLG-68)


@dataclass
class Plugin:
    name: str
    priority: float = 50
    required_agent: str = ""
    enabled_by: str = "switch"            # "switch": its `enabled`; "settings": any of its settings set
    required_env: list = field(default_factory=list)
    settings: list = field(default_factory=list)  # as declared: its "auth" ones name authentications (auth.py)
    demo: list = field(default_factory=list)      # the settings that, all on, give a run whose role has `demo` on its demo (DEV-74)
    python: bool = False                          # it has a host side: a plugin.py
    sibling: bool = False                         # what it hands the sandbox fits a container beside it too (plugin_siblings)
    operations: dict = field(default_factory=dict)  # the operations it provides: {name: {takes, answers}} (PLG-68)
    events: dict = field(default_factory=dict)      # each events source's event names: {source: [name, …]} (PLG-68)
    host_files: list = field(default_factory=list)  # the user's files its hooks read: [{env, default, kind}] (USR-03)


def workspace_mirrors(env: dict) -> str:
    """Where every run's mirror of /workspace is on this machine (no setting, MIR-06): the view has it as its checkout. A
    run's own is a volume the sandbox service makes and hands its hooks by name alone (MIR-08)."""
    return str(Path(env.get("HOME") or Path.home()) / ".agent-workspaces")


ROOT = SANDBOX / "plugins"  # SEC-28: the checkout's own plugins, and no variable names another place


def plugin_root() -> Path:
    return ROOT


def discover(root: Path) -> list[Plugin]:
    """Every plugin on disk, in priority order (then by name): none at all is a run of none."""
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
            demo = m.get("demo") or []
            if not isinstance(demo, list) or not all(isinstance(k, str) for k in demo):
                raise ValueError
            found.append(Plugin(path.parent.name, float(50 if priority is None else priority),
                                m.get("requiredAgent") or "", enabled_by,
                                list(m.get("requiredEnv") or []),
                                [s for s in m.get("settings") or [] if isinstance(s, dict)], demo,
                                (path.parent / PLUGIN_PY).is_file(), m.get("sibling") is True,
                                operations(m.get("operations")), events(m.get("events")), host_files(m.get("hostFiles"))))
        except (TypeError, ValueError):
            raise Die(f"Malformed manifest: {path}") from None
    return sorted(found, key=lambda p: (p.priority, p.name))


def _fields(value) -> dict:
    """A declaration's fields, {field: JSON type}; ValueError where it is none."""
    if not isinstance(value, dict) or not all(isinstance(k, str) and k and t in TYPES for k, t in value.items()):
        raise ValueError
    return dict(value)


def operations(value) -> dict:
    """A manifest's `operations` (PLG-68): {name: {"takes": {field: type}, "answers": {field: type}}};
    ValueError where it is not of that shape. None: it declares none."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError
    out = {}
    for name, declared in value.items():
        if not isinstance(name, str) or not name or not isinstance(declared, dict) or set(declared) - {"takes", "answers"}:
            raise ValueError
        out[name] = {"takes": _fields(declared.get("takes", {})), "answers": _fields(declared.get("answers", {}))}
    return out


def events(value) -> dict:
    """A manifest's `events` (PLG-68): {source: [event name, …]}; ValueError where it is not of that
    shape. None: it declares none."""
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(
            isinstance(k, str) and k and isinstance(v, list) and all(isinstance(n, str) and n for n in v)
            for k, v in value.items()):
        raise ValueError
    return {k: list(v) for k, v in value.items()}


def host_files(value) -> list[dict]:
    """A manifest's `hostFiles` (USR-03), a plugin's or an agent's: [{env, default?, kind}]; ValueError where it is not of that shape."""
    found = value or []
    if not isinstance(found, list) or not all(
            isinstance(f, dict) and isinstance(f.get("env"), str) and f["env"] and f.get("kind") in ("file", "directory")
            and isinstance(f.get("default", ""), str) for f in found):
        raise ValueError
    return found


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
        refuse_bash(p, plugin_root())
        enabled.append(p)
    return enabled


def refuse_bash(p: Plugin, root: Path) -> None:
    """Refuses a plugin with a bash host side, a host.sh or a web.sh, which the sandbox never runs
    (PLG-39)."""
    for name in BASH_HOST_SIDE:
        if (root / p.name / name).exists():
            raise Die(f"Plugin '{p.name}' has a {name} (plugins/{p.name}/{name}), which the sandbox does not run: "
                      f"a plugin's host side is its {PLUGIN_PY}.")


def gives_demo(enabled: list[Plugin], project) -> bool:
    """Whether one of the run's plugins gives it a demo, its role willing (DEV-74): a plugin whose
    manifest names the settings a demo needs (`demo`, dev-server's run, command and port), each of
    them on in the run's configuration (set, its default where it is not, and not false)."""
    for p in enabled:
        if not p.demo:
            continue
        defaults = {s.get("key"): s.get("default") for s in p.settings}
        on = True
        for key in p.demo:
            value = project.plugin_setting(p.name, key)
            if value == "" and defaults.get(key) is not None:
                value = "true" if defaults[key] is True else "false" if defaults[key] is False else str(defaults[key])
            on = on and bool(value.strip()) and value not in OFF
        if on:
            return True
    return False


def configured(p: Plugin, project) -> bool:
    """Whether the run's configuration (the project's file, its group's, its role's) sets any of the
    plugin's settings to anything but nothing (`empty`). A form leaves a switch at its default
    unset, so a plugin of switches runs once one of them is switched on. One of this machine's
    (scope "system", github's resolveRole) is every project's, and runs it for none (PLG-04). A
    list of {kind, auth} entries counts only in the configuration it is for (AUTH-18): one marked
    `withoutRole` (token-auth's hostTokens) only in the project's without a role, any other only in
    a run (PLG-05, TOK-55)."""
    section = ((project.config or {}).get("plugins") or {}).get(p.name)
    if not isinstance(section, dict):
        return False
    without_role = bool(getattr(project, "without_role", False))
    for spec in p.settings:
        if spec.get("scope") == "system" or (spec.get("kinds") and bool(spec.get("withoutRole")) != without_role):
            continue
        if not empty(section.get(spec.get("key"))):
            return True
    return False


def empty(value) -> bool:
    """A setting set to nothing: null, "" (or only blanks), [], {}."""
    return value in (None, [], {}) or (isinstance(value, str) and not value.strip())


def validate(enabled: list[Plugin], env: dict) -> None:
    """Refuses a plugin whose required settings are unset. Plugins are independent of each other: none
    requires, provides or conflicts with another (ARCHITECTURE.md, Architectural requirements)."""
    for p in enabled:
        for var in p.required_env:
            if not env.get(var):
                spec = next((s for s in p.settings if s.get("env") == var), {})
                raise Die(f"Plugin '{p.name}' requires its {spec.get('label') or var} to be set in the project's file"
                          + (f' (.plugins["{p.name}"].{spec["key"]})' if spec.get("key") else ""))
