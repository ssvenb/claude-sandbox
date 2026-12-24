"""A plugin's `suggest`, asked for by a driver: what the plugin offers a control of its settings (a role's
GitHub permissions, say), worked out on this machine with what never leaves it, by the program its manifest declares,
which the polling service has the user's job executor run (POLL-45)."""
from __future__ import annotations

from . import Die, views


class SuggestFailed(Die):
    """The plugin has no `suggest`, or it said nothing a page can read."""


def suggest(name: str, group: str, value, env=None) -> dict:
    """What plugin `name` suggests for the project group's setting that holds `value`."""
    if not isinstance(name, str) or not isinstance(group, str):
        raise SuggestFailed(f"plugin {name!r} suggests nothing")
    try:
        return views.connect(env).suggest(name, group, value)
    except (views.Failed, views.Refused, ValueError) as e:
        raise SuggestFailed(str(e)) from None
