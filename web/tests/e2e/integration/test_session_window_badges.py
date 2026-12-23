"""The dashboard's session windows in a real browser, on the dashboard of web/tests/e2e/conftest.py
(`board`): their badge row, the role's monogram among it (WEB-321, WEB-324), stays inside the window's
padding at its one height (WEB-317), its badges of one height and apart, in the orchestrators band and
in running now, at every width."""
import pytest


def session(**over):
    return {"id": "s-" + over["run_id"], "project": "proj", "group": "", "parent": "", "kind": "run",
            "role": "", "branch": "", "started": 1765000000.0, "exit": None, "status": "idle",
            "workspace": None, "plugins": [], "items": [], "title": "", "activity": "", "said": "Reading",
            "agent": "claude", "model": None, "cost": None, "context": None, "waiting": 0, "todos": None, **over}


VM = {"url": "https://console.cloud.google.com/vm", "title": "VM sbx", "ref": "VM", "icon": "vm", "run_id": "be0002"}
PR = {"url": "https://github.com/o/r/pull/13", "title": "One schema", "ref": "#13", "status": "ok", "run_id": "be0001"}
SESSIONS = [session(run_id="be0001", title="Band", project="", group="work", role="coding-agent", items=[PR]),
            session(run_id="be0002", title="Running", role="reviewer", parent="be0001", items=[VM]),
            session(run_id="be0003", title="Coder", role="coding-agent", parent="be0001")]
ROLES = [{"name": "reviewer", "label": "Reviewer"}, {"name": "coding-agent", "label": "Coding agent"}]


def listed(board):
    def answer(route):
        got = route.fetch()
        body = got.json()
        body["groups"] = sorted(set(body.get("groups") or []) | {"work"})
        body["sessions"] = body["sessions"] + SESSIONS
        body["roles"] = [r for r in body.get("roles") or [] if r.get("name") not in {"reviewer", "coding-agent"}] + ROLES
        route.fulfill(response=got, json=body)
    board.route("**/api/state", answer)
    board.reload()
    board.wait_for_selector(".orchestrators .window .badge.role")
    board.wait_for_selector(".running .window .badge.role >> nth=1")


# Per window: what of its badge row runs into its padding (or out of it), its badges' heights, and
# badges that overlap one another.
_ROW = """w => { const b = w.getBoundingClientRect(), s = getComputedStyle(w);
    const inner = {top: b.top + parseFloat(s.borderTopWidth) + parseFloat(s.paddingTop), bottom: b.bottom - parseFloat(s.borderBottomWidth) - parseFloat(s.paddingBottom),
                   left: b.left + parseFloat(s.borderLeftWidth), right: b.right - parseFloat(s.borderRightWidth)};
    const all = [...w.querySelectorAll('.badges > *')].map(e => ({k: e.className, r: e.getBoundingClientRect()}));
    const out = all.filter(x => x.r.bottom > inner.bottom + 0.5 || x.r.top < inner.top - 0.5 || x.r.left < inner.left - 0.5).map(x => x.k);
    const over = all.filter((x, i) => all.some((y, j) => j > i && x.r.right > y.r.left + 0.5 && y.r.right > x.r.left + 0.5)).map(x => x.k);
    return {out, over, heights: [...new Set(all.map(x => Math.round(x.r.height)))], height: Math.round(b.height)}; }"""


@pytest.mark.parametrize("width", [1400, 1100, 800, 500])
def test_the_badge_row_and_its_role_monogram_stay_inside_the_window_at_one_height(board, width):
    board.set_viewport_size({"width": width, "height": 900})
    listed(board)
    got = {}
    for where in (".orchestrators", ".running"):
        ws = board.locator(f"{where} .window:has(.badge.role)")
        for k in range(ws.count()):
            got[f"{where} {k}"] = ws.nth(k).evaluate(_ROW)
    assert got and all(not g["out"] and not g["over"] and len(g["heights"]) == 1 for g in got.values()), \
        f"at {width} px a window's badges run into its padding, overlap or differ in height: {got}"
    assert len({g["height"] for g in got.values()}) == 1, f"at {width} px the windows' heights differ: {got}"
