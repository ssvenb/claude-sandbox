"""Acceptance: REQUIREMENTS.md › Web UI › Dashboard, the role the start box preselects (WEB-29,
WEB-310, WEB-311), and › Settings menu › General, `defaultRole` (WEB-309); in a real browser, on the
dashboard of web/tests/e2e/conftest.py (`board`: project proj of group work)."""
import json

from support.browser import choose

from acceptance.entered import Kept

ROLES = {"coder": {"label": "Coder"}, "reviewer": {"label": "Reviewer"}, "tester": {"label": "Tester"}}


def home(board):
    return Kept(board.project.parent)


def machine(board, **settings):
    """settings.json: the board's groups, with `settings` at its top level."""
    path = home(board) / "settings.json"
    roles = home(board) / "roles.json"
    roles.write_text(json.dumps({**json.loads(roles.read_text()), **ROLES}))  # there before a setting names one (USR-19)
    path.write_text(json.dumps({**json.loads(path.read_text()), **settings}))
    return path


def ready(board, roles=ROLES):
    (home(board) / "roles.json").lay(roles)  # past the save, which leaves no setting that names a role there is not (USR-19)
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Role']")


def pick(board, name):
    p = board.query_selector(f".starter .pick[aria-label='{name}']")
    return " ".join(p.inner_text().split()) if p else None


def plus(board, name="proj"):
    board.click(f".project:has(.head h3:text-matches('^{name}')) button[aria-label='New session']")
    board.wait_for_timeout(500)


# --- WEB-310, WEB-29 ---------------------------------------------------------------------------------

def test_WEB_310_a_projects_plus_preselects_defaultRole_and_another_role_can_be_picked(board):
    """WEB-310: defaultRole reviewer (not the first role, coder): proj's + preselects Reviewer in the
    role pick, and Tester can still be picked there."""
    machine(board, defaultRole="reviewer")
    ready(board)
    plus(board)
    assert pick(board, "Role") == "Reviewer", f"proj's + preselects {pick(board, 'Role')!r}, not defaultRole's Reviewer"
    choose(board, "Role", "Tester")
    assert pick(board, "Role") == "Tester"


def test_WEB_29_WEB_310_a_start_box_not_opened_by_a_plus_preselects_the_first_role(board):
    """WEB-29 (changed), WEB-310: defaultRole reviewer: proj's + preselects Reviewer; the page
    reloaded, the start box not opened by a +, the first role of roles.json (Coder) is preselected."""
    machine(board, defaultRole="reviewer")
    ready(board)
    plus(board)
    assert pick(board, "Role") == "Reviewer", f"proj's + preselects {pick(board, 'Role')!r}, not defaultRole's Reviewer"
    ready(board)
    assert pick(board, "Role") == "Coder", f"the start box not opened by a + preselects {pick(board, 'Role')!r}"


# --- WEB-311 -----------------------------------------------------------------------------------------

def test_WEB_311_defaultRole_naming_no_role_of_roles_json_preselects_the_first_role(board):
    """WEB-311: defaultRole reviewer, then reviewer taken out of roles.json (tester, coder left, in
    that order): proj's + preselects the first role, Tester, as with defaultRole unset; the same
    box opened again after defaultRole names reviewer again and roles.json holds it shows Reviewer
    (the fallback is no stale preselection)."""
    machine(board, defaultRole="reviewer")
    ready(board, {"tester": {"label": "Tester"}, "coder": {"label": "Coder"}})
    choose(board, "Role", "Coder")
    plus(board)
    assert pick(board, "Role") == "Tester", f"proj's + preselects {pick(board, 'Role')!r}, not the first role Tester"
    ready(board, {"tester": {"label": "Tester"}, "reviewer": {"label": "Reviewer"}})
    plus(board)
    assert pick(board, "Role") == "Reviewer", f"proj's + preselects {pick(board, 'Role')!r}, not defaultRole's Reviewer"


# --- WEB-309 -----------------------------------------------------------------------------------------

def general(board):
    board.click("button[aria-label='General settings']")
    board.wait_for_selector("dialog[open] form h2:text-is('General')")
    select = "dialog[open] select[name='defaultRole']"
    try:
        board.wait_for_selector(select, timeout=10_000)
    except Exception:
        raise AssertionError("the General sheet has no defaultRole setting (select[name='defaultRole'])") from None
    return select


def test_WEB_309_the_general_sheet_has_start_sessions_as_a_role_unset_shown_as_first_role(board):
    """WEB-309: on the General sheet, defaultRole unset: a dropdown labelled Start sessions as, of
    roles.json's roles by label, showing First role; Reviewer picked and saved: settings.json's top
    level has defaultRole reviewer, its other settings kept; proj's + then preselects Reviewer."""
    path = machine(board)
    ready(board)
    select = general(board)
    label = board.eval_on_selector(select, """s => { const f = s.closest('.field, label, .setting, div');
        return (s.labels && s.labels[0] ? s.labels[0].textContent : '') + ' ' + (f ? f.textContent : ''); }""")
    assert "Start sessions as" in label, f"defaultRole's field is not labelled Start sessions as: {label!r}"
    options = board.eval_on_selector(select, "s => [...s.options].map(o => [o.value, o.textContent.trim(), o.selected])")
    picked = [o for o in options if o[2]]
    assert picked and "First role" in picked[0][1], f"unset defaultRole does not show First role: {options}"
    for name, shown in (("coder", "Coder"), ("reviewer", "Reviewer"), ("tester", "Tester")):
        assert any(o[0] == name and shown in o[1] for o in options), f"role {name} is not offered: {options}"
    board.select_option(select, "reviewer")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    saved = json.loads(path.read_text())
    assert saved.get("defaultRole") == "reviewer", f"settings.json's top level: {saved}"
    assert saved.get("groups") == ["work", "home"], f"settings.json lost its other settings: {saved}"
    board.reload()
    board.wait_for_selector(".starter .pick[aria-label='Role']")
    plus(board)
    assert pick(board, "Role") == "Reviewer", f"proj's + preselects {pick(board, 'Role')!r} after saving defaultRole"
