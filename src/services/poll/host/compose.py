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

A filter that fails, or runs longer than FILTER_TIMEOUT seconds (jq is killed then), leaves the
items as they were, and the view says so, naming its owner.

check(part, owner) is what a part may be: a source's answer is held to it before it is composed.
"""
from __future__ import annotations

import json
import subprocess
import threading

FILTER_TIMEOUT = 5  # seconds a tie or map filter may take (a plugin's jq, which may never end)
LISTS = ("lists", "run_items", "session_items", "live", "notes")   # each part's laid one after the other
DECLARED = ("commands", "servers", "on_status")                    # by owner: {owner: ...}

# The items a filter applies to: a section's and the run items; a tie, the branches as well.
_ITEMS = "(.lists[]?.items[]?, .run_items[]?)"
_TIE = "(.lists[]?.items[]?, .run_items[]?, .branches[]?)"
PROGRAMS = {
    "tie": _TIE + ' |= (. as $i | ($i | ({})) as $r | if ($r // "") == "" then $i else $i + {{run_id: $r}} end)',
    "map": _ITEMS + " |= ({})",
}


def compose(parts: list[dict], base: dict | None = None, runner: Runner | None = None, failed: list | None = None) -> dict:
    """The view: `base` (what is the project's whatever its parts say: where a run's checkout is),
    then the parts' views laid together in their order, after every part's filters. Each filter
    that failed is a note, and is added to `failed` too, where one is given."""
    views = [dict(p.get("view") or {}) for p in parts]
    notes = []
    for k, part in enumerate(parts):
        filters = part.get("filters") or []
        for f in filters if isinstance(filters, list) else [filters]:
            kind = f[0] if isinstance(f, list) and f and isinstance(f[0], str) else "tie or map"
            if k == 0:
                continue  # nothing before it to apply to
            try:
                if not (isinstance(f, list) and len(f) == 2):
                    raise ValueError(f"not a filter: {f!r}")
                views[:k] = apply(kind, f[1], views[:k], runner)
            except ValueError as e:
                notes.append(f"{part.get('owner') or 'A plugin'}'s {kind} filter failed: {e}")
                if failed is not None:
                    failed.append(notes[-1])
    view = merge(views, base)
    view["notes"] += notes
    return view


class Runner:
    """What runs the filters' jq, each held to FILTER_TIMEOUT; stop() kills and reaps every one
    running and has none start any more: what a process that leaves (the polling service) calls,
    as its plugins' filters may never end."""

    def __init__(self):
        self.lock = threading.Lock()
        self.running: set = set()
        self.stopped = False

    def jq(self, program: str, data: str) -> subprocess.CompletedProcess:
        with self.lock:
            if self.stopped:
                raise ValueError("the composer has stopped")
            proc = subprocess.Popen(["jq", "-c", program], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True)
            self.running.add(proc)
        try:
            out, err = proc.communicate(data, timeout=FILTER_TIMEOUT)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise ValueError(f"it ran longer than {FILTER_TIMEOUT:g} s") from None
        finally:
            with self.lock:
                self.running.discard(proc)
        return subprocess.CompletedProcess(proc.args, proc.returncode, out, err)

    def stop(self) -> None:
        with self.lock:
            self.stopped = True
            running = list(self.running)
        for proc in running:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait()


RUNNER = Runner()  # this process's, unless a caller has one of its own


def apply(kind: str, text: str, views: list[dict], runner: Runner | None = None) -> list[dict]:
    """`views` with a tie or map filter (`text`, jq) applied to each one's items. ValueError where
    jq refuses it."""
    if kind not in PROGRAMS or not isinstance(text, str) or not text.strip():
        raise ValueError(f"not a filter: {kind} {text!r}")
    done = (runner or RUNNER).jq("map(" + PROGRAMS[kind].format(text) + ")", json.dumps(views))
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


DECLARATIONS = ("commands", "servers", "on_status")
STRINGS = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)  # noqa: E731
DICTS = lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v)  # noqa: E731


def check(part, owner: str) -> dict:
    """`part`, a source of plugin `owner`'s answer, as the composer takes it; ValueError naming
    what is wrong with it: a key that is none of a part's, a value not of its key's shape, a
    declaration of another plugin's, a filter that is none."""
    if not isinstance(part, dict):
        raise ValueError(f"its part is {type(part).__name__}, not an object")
    shapes = {
        "lists": lambda v: isinstance(v, list) and all(isinstance(s, dict) and isinstance(s.get("title"), str)
                                                       and DICTS(s.get("items")) for s in v),
        "run_items": DICTS, "session_items": DICTS, "branches": DICTS,
        "live": lambda v: isinstance(v, list) and all(isinstance(x, (str, dict)) for x in v),
        "notes": STRINGS,
        "branches_error": lambda v: isinstance(v, str),
        "commands": lambda v: isinstance(v, dict) and all(isinstance(c, dict) and all(STRINGS(a) and a for a in c.values())
                                                          for c in v.values()),
        "servers": lambda v: isinstance(v, dict) and all(STRINGS(a) and a for a in v.values()),
        "on_status": lambda v: isinstance(v, dict) and all(STRINGS(a) and a for a in v.values()),
        "filters": lambda v: isinstance(v, list) and all(isinstance(f, list) and len(f) == 2 and f[0] in PROGRAMS
                                                         and isinstance(f[1], str) and f[1].strip() for f in v),
        "poll": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v,
    }
    wrong = sorted(k for k in part if k not in shapes)
    if wrong:
        raise ValueError(f"its part has what no part has: {', '.join(map(str, wrong))}")
    bad = sorted(k for k, v in part.items() if v is not None and not shapes[k](v))
    if bad:
        raise ValueError(f"its part's {', '.join(bad)} not of their shape")
    theirs = sorted({k for key in DECLARATIONS for k in (part.get(key) or {}) if k != owner})
    if theirs:
        raise ValueError(f"its part declares for another plugin: {', '.join(theirs)}")
    return part
