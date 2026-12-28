"""The settings that the sandbox, its agents and its plugins declare, as a settings form offers them and as what is saved is checked against
(checks.py): each with the scope it is made in, one of type "auth" the choice of the authentications there are. It opens no file of the user's:
whoever asks says what there is (Known)."""
from __future__ import annotations

from dataclasses import dataclass, field

from . import catalog, config, scopes


@dataclass
class Known:
    """What a setting may name: `system`, this machine's settings, with the agents' profiles; `entries`, the authentications by name, or why there
    are none (`problem`); `file`, theirs."""
    file: str
    system: dict = field(default_factory=dict)
    entries: dict = field(default_factory=dict)
    problem: str = ""


def manifest(found: dict, known: Known) -> dict:
    """A manifest (catalog.py has them), its settings as they are offered, each with its scope: its own, else its owner's."""
    scope = found.get("scope") if found.get("scope") in scopes.SCOPES else "project"
    return {**found, "scope": scope, "settings": [{**setting(s, known), "scope": s.get("scope") if s.get("scope") in scopes.SCOPES else scope}
                                                  for s in found.get("settings") or [] if isinstance(s, dict)]}


def setting(spec: dict, known: Known) -> dict:
    """A setting as the page draws and a save is checked against: one of type "auth" becomes the choice
    of the configured authentications of its type(s) — names only, never what they hold."""
    if spec.get("type") == "auth":
        types = [spec.get("auth")] if isinstance(spec.get("auth"), str) else list(spec.get("auth") or [])
        choices = sorted(n for n, e in known.entries.items() if e.get("type") in types)
        note = known.problem or ("" if choices else f"None of type {' or '.join(types)} in {known.file} yet.")
        return {**{k: v for k, v in spec.items() if k not in ("auth", "fills")}, "type": "enum", "choices": choices,
                "authTypes": types,
                "description": " ".join(filter(None, [spec.get("description"), note]))}
    if config.kinds_of(spec):  # each kind's variables are the run's business; the page needs their names
        spec = {**spec, "kinds": list(config.kinds_of(spec))}
    if isinstance(spec.get("items"), dict):
        spec = {**spec, "items": setting(spec["items"], known)}
    if isinstance(spec.get("fields"), list):
        spec = {**spec, "fields": [setting(f, known) for f in spec["fields"]]}
    return spec


def kernel(known: Known, offered: bool = True) -> dict:
    """The sandbox's own manifest, outside any agent or plugin: a group's agent profile the
    choice of its agent's profiles (`choicesBy` that agent, which `choicesOf` names); its agent the
    choice of those with a chat bridge, every session of the web UI being a chat; what is saved (not `offered`) may name any, for a terminal."""
    found = manifest(catalog.kernel(), known)
    by, chats = profiles(known.system), catalog.chats()
    return {**found, "settings": [{**s, "choicesBy": by, "choices": sorted({n for names in by.values() for n in names})}
                                  if s.get("choicesOf") else
                                  {**s, "choices": [c for c in s["choices"] if c in chats]} if offered and s.get("key") == "agent" and isinstance(s.get("choices"), list)
                                  else s for s in found["settings"]]}


def profiles(system: dict) -> dict:
    """Each agent's profiles, by name, in their order (this machine's settings): {agent: [name, ...]}."""
    return {name: [p["name"] for p in config.profiles_of(system, name) if isinstance(p, dict) and isinstance(p.get("name"), str)]
            for name, _ in catalog.agents()}


def agents(known: Known) -> list[tuple[str, dict]]:
    return [(name, manifest(found, known)) for name, found in catalog.agents()]


def plugins(known: Known) -> list[tuple[str, dict]]:
    return [(name, manifest(found, known)) for name, found in catalog.plugins()]
