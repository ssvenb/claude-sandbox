"""Layer 3, the polling service, host side: a project's view, composed from the parts its sources
gave. It knows no plugin and runs nothing of one: it is handed data, each part already in the order
it applies in (plugin priority, ties by name), and says what the page draws.

    view = compose([{"owner": "github", "view": {...}, "filters": []},
                    {"owner": "mapper", "view": {}, "filters": [["map", '.title |= ascii_upcase']]}],
                   base={"checkout": "..."})

A part's `view` has any of `lists` (sections: `{title, items}`), `run_items`, `session_items`,
`live`, `branches`, `branches_error`, `notes`, and the declarations `commands`, `servers`,
`on_status`. Its `filters` are jq filters in the order its owner gave them, each `["map", F]`:
once every part is in, each part's filters are applied, in the parts' order, to the items of the
parts before it alone, never its own (PLG-30, PLG-31):

    map   rewrites each item (a section's, a run item) to what F makes of it

There is no tie filter (PLG-67): which run works on a branch is the run's record's to say (SET-82).

A filter that fails, or runs longer than FILTER_TIMEOUT seconds (jq is killed then), leaves the
items as they were, and the view says so, naming its owner.

check(part, owner) is what a part may be: a source's answer is held to it before it is composed. A part
may have other keys beside those, which the view keeps as they are (PLG-23).
"""
from __future__ import annotations

import json
import subprocess
import threading

FILTER_TIMEOUT = 5  # seconds a map filter may take (a plugin's jq, which may never end)
LISTS = ("lists", "run_items", "session_items", "live", "notes")   # each part's laid one after the other
DECLARED = ("commands", "servers", "on_status")                    # by owner: {owner: ...}

# The items a filter applies to: a section's and the run items.
_ITEMS = "(.lists[]?.items[]?, .run_items[]?)"
PROGRAMS = {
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
            kind = f[0] if isinstance(f, list) and f and isinstance(f[0], str) else "map"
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
    """`views` with a map filter (`text`, jq) applied to each one's items. ValueError where
    jq refuses it."""
    if kind not in PROGRAMS or not isinstance(text, str) or not text.strip():
        raise ValueError(f"not a filter: {kind} {text!r}")
    done = (runner or RUNNER).jq("map(" + PROGRAMS[kind].format(text) + ")", json.dumps(views))
    if done.returncode:
        raise ValueError(done.stderr.strip().splitlines()[-1] if done.stderr.strip() else f"jq exit status {done.returncode}")
    return json.loads(done.stdout)


def merge(views: list[dict], base: dict | None = None) -> dict:
    """`views` laid together in their order, over `base`: their lists one after the other, the
    branches too where any lists them, the last `branches_error`, each owner's declarations."""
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
        # Any other key a source returned, kept as it gave it (PLG-23): a later part's over an earlier's.
        for key, value in view.items():
            if key not in LISTS and key not in DECLARED and key not in ("branches", "branches_error") \
                    and key not in (base or {}):
                out[key] = value
    return out


STRINGS = lambda v: isinstance(v, list) and all(isinstance(x, str) for x in v)  # noqa: E731
DICTS = lambda v: isinstance(v, list) and all(isinstance(x, dict) for x in v)  # noqa: E731


def check(part, owner: str) -> dict:
    """`part`, a source of plugin `owner`'s answer, as the composer takes it; ValueError naming
    what is wrong with it: a value not of its key's shape, a declaration of another plugin's. Other
    keys are kept (PLG-23)."""
    if not isinstance(part, dict):
        raise ValueError(f"its part is {type(part).__name__}, not an object")
    shapes = {
        "lists": lambda v: isinstance(v, list) and all(isinstance(s, dict) and isinstance(s.get("title"), str)
                                                       and DICTS(s.get("items")) for s in v),
        "run_items": DICTS, "session_items": DICTS, "branches": DICTS,
        "live": DICTS,
        "notes": STRINGS,
        "branches_error": lambda v: isinstance(v, str),
        "on_status": lambda v: isinstance(v, dict) and all(STRINGS(a) and a for a in v.values()),
    }
    wrong = sorted(k for k in part if k in DECLARED and k not in shapes)  # declared at register alone
    if wrong:
        raise ValueError(f"its part has what no part has: {', '.join(map(str, wrong))}")
    bad = sorted(k for k, v in part.items() if k in shapes and v is not None and not shapes[k](v))
    if bad:
        raise ValueError(f"its part's {', '.join(bad)} not of their shape")
    theirs = sorted(k for k in (part.get("on_status") or {}) if k != owner)
    if theirs:
        raise ValueError(f"its part declares for another plugin: {', '.join(theirs)}")
    return part
