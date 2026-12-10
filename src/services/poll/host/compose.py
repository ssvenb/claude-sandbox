"""Layer 3, the polling service, host side: a project's view, composed from the parts its sources
gave. It knows no plugin and runs nothing of one: it is handed data, each part already in the order
it applies in (plugin priority, ties by name), and says what the page draws.

    view = compose([{"owner": "github", "view": {...}, "filters": []},
                    {"owner": "git-workspace", "view": {}, "filters": [["tie", '.branch[-6:]']]}],
                   base={"checkout": "..."})

A part's `view` has any of `lists` (sections: `{title, items}`), `run_items`, `session_items`,
`live`, `branches`, `branches_error`, `notes`, and the declarations `commands`, `servers`,
`on_status`, `poll`. Its `filters` are jq filters in the order its owner gave them, each `["tie", F]`
or `["map", F]`: once every part is in, each part's filters are applied, in the parts' order, to the
items of the parts before it alone, never its own (PLG-29..PLG-31):

    tie   hands each item (a section's, a run item) and each branch to the run F names for it (a run's
          id: the item gets it as `run_id`; null or "" leaves it be)
    map   rewrites each item (a section's, a run item) to what F makes of it

A filter that fails leaves the items as they were, and the view says so, naming its owner.
"""
from __future__ import annotations

import json
import subprocess

LISTS = ("lists", "run_items", "session_items", "live", "notes")   # each part's laid one after the other
DECLARED = ("commands", "servers", "on_status")                    # by owner: {owner: ...}

# The items a filter applies to: a section's and the run items; a tie, the branches as well.
_ITEMS = "(.lists[]?.items[]?, .run_items[]?)"
_TIE = "(.lists[]?.items[]?, .run_items[]?, .branches[]?)"
PROGRAMS = {
    "tie": _TIE + ' |= (. as $i | ($i | ({})) as $r | if ($r // "") == "" then $i else $i + {{run_id: $r}} end)',
    "map": _ITEMS + " |= ({})",
}


def compose(parts: list[dict], base: dict | None = None) -> dict:
    """The view: `base` (what is the project's whatever its parts say: where a run's checkout is),
    then the parts' views laid together in their order, after every part's filters."""
    views = [dict(p.get("view") or {}) for p in parts]
    notes = []
    for k, part in enumerate(parts):
        for kind, text in part.get("filters") or []:
            if k == 0:
                continue  # nothing before it to apply to
            try:
                views[:k] = apply(kind, text, views[:k])
            except ValueError as e:
                notes.append(f"{part.get('owner') or 'A plugin'}'s {kind} filter failed: {e}")
    view = merge(views, base)
    view["notes"] += notes
    return view


def apply(kind: str, text: str, views: list[dict]) -> list[dict]:
    """`views` with a tie or map filter (`text`, jq) applied to each one's items. ValueError where
    jq refuses it."""
    if kind not in PROGRAMS or not isinstance(text, str) or not text.strip():
        raise ValueError(f"not a filter: {kind} {text!r}")
    done = subprocess.run(["jq", "-c", "map(" + PROGRAMS[kind].format(text) + ")"], input=json.dumps(views),
                          capture_output=True, text=True, check=False)
    if done.returncode:
        raise ValueError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"jq exit status {done.returncode}")
    return json.loads(done.stdout)


def merge(views: list[dict], base: dict | None = None) -> dict:
    """`views` laid together in their order, over `base`: their lists one after the other, the
    branches too where any lists them, the last `branches_error`, each owner's declarations, the
    shortest `poll`."""
    out = {**(base or {}), **{k: [] for k in LISTS}, **{k: {} for k in DECLARED}}
    for view in views:
        for key in LISTS:
            if isinstance(view.get(key), list):
                out[key] += view[key]
        if isinstance(view.get("branches"), list):
            out["branches"] = out.get("branches", []) + view["branches"]
        if isinstance(view.get("branches_error"), str):
            out["branches_error"] = view["branches_error"]
        for key in DECLARED:
            if isinstance(view.get(key), dict):
                out[key].update(view[key])
        poll = view.get("poll")
        if isinstance(poll, (int, float)) and not isinstance(poll, bool):
            out["poll"] = min(out.get("poll", poll), poll)
    return out
