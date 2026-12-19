"""Acceptance tests: REQUIREMENTS.md › Web UI › Project settings form (WEB-52, WEB-54, WEB-56, WEB-60,
WEB-130, WEB-146, WEB-184), › Settings menu › General (WEB-64, WEB-270, WEB-271, WEB-280: what the
page says), › Agents (WEB-72, WEB-134) and › Roles (WEB-74, WEB-191, WEB-275), in a real browser: conftest.py's
`settings` (the web UI's server on a home of the test's own: project group work of projects proj
and other, role coder) and `board` (web/tests/e2e/conftest.py's dashboard, its server a copy of the
checkout's with the stand-in run.sh)."""
import http.server
import json
import os
import re
import shutil
import threading

import pytest

FADED = """e => { let o = 1, f = false;
    for (let n = e; n && n.nodeType === 1; n = n.parentElement) {
        const s = getComputedStyle(n); o *= parseFloat(s.opacity);
        if (/opacity|grayscale|contrast|brightness/.test(s.filter)) f = true; }
    return o < 1 || f; }"""


def open_project(page, name="proj"):
    page.click("button[aria-label='Projects']")
    page.click(f"button[aria-label='Settings of project {name}']")
    page.wait_for_selector(f"dialog[open] form h2:text-is('{name}')")


def open_group(page, name="work"):
    page.click("button[aria-label='Projects']")
    page.click(f"button[aria-label='Settings of group {name}']")
    page.wait_for_selector(f"dialog[open] form h2:text-is('{name}')")


def open_role(page, name="coder"):
    page.click("button[aria-label='Roles']")
    page.click(f"button[aria-label='Edit role {name}']")
    page.wait_for_selector(f"dialog[open] form h2:text-is('{name}')")


def save(page):
    page.click("dialog button[type=submit]")
    page.wait_for_selector("dialog[open]", state="detached")


# --- WEB-52 ------------------------------------------------------------------------------------------

def test_WEB_52_an_unset_setting_shows_its_default_as_placeholder_switch_state_or_dropdown_choice(settings):
    """WEB-52: in proj's form, unset: gcp-vm's machineType (text, default n2-standard-4) and
    diskSizeGb (number, 50) show their defaults as placeholders, dev-server's run (a switch,
    default on) is on, agent-status's webhookType (a dropdown, default generic) shows generic; in
    group work's form its agent (default claude) is the choice shown."""
    open_project(settings)
    assert settings.get_attribute("input[name='plugins.gcp-vm.machineType']", "placeholder") == "n2-standard-4"
    assert settings.input_value("input[name='plugins.gcp-vm.machineType']") == ""
    assert settings.get_attribute("input[name='plugins.gcp-vm.diskSizeGb']", "placeholder") == "50"
    assert settings.get_attribute("button[name='plugins.dev-server.run']", "aria-checked") == "true"
    assert settings.eval_on_selector("select[name='plugins.agent-status.webhookType']",
                                     "s => s.options[s.selectedIndex].value") == "generic"
    settings.click("dialog[open] button:text-is('Cancel')")
    open_group(settings)
    assert settings.eval_on_selector("select[name='agent']", "s => s.options[s.selectedIndex].value") == "claude"
    assert json.loads(settings.group_file.read_text()) == {}  # all of it unset


# --- WEB-54 ------------------------------------------------------------------------------------------

def test_WEB_54_a_roles_json_view_edits_the_roles_entry_of_roles_json(settings):
    """WEB-54: the role form's JSON view holds coder's entry of roles.json (not the whole file), and
    what is saved from it is that entry, the other roles left as they were."""
    coder = {"label": "Coder", "briefing": "You write code.", "groupSettings": {"work": {"effort": "high"}}}
    settings.roles_file.write_text(json.dumps({"coder": coder, "reviewer": {"label": "Reviewer"}}))
    open_role(settings)
    settings.click(".modes button:has-text('JSON')")
    assert json.loads(settings.input_value("textarea[name='json']")) == coder
    settings.fill("textarea[name='json']", json.dumps({**coder, "label": "Writer"}))
    save(settings)
    assert json.loads(settings.roles_file.read_text()) == {"coder": {**coder, "label": "Writer"}, "reviewer": {"label": "Reviewer"}}


def test_WEB_54_a_projects_json_view_edits_the_whole_file(settings):
    """WEB-54: a project form's JSON view holds the whole project file, and saving it writes it."""
    file = settings.roles_file.parent / "projects/proj.json"
    held = json.loads(file.read_text())
    open_project(settings)
    settings.click(".modes button:has-text('JSON')")
    assert json.loads(settings.input_value("textarea[name='json']")) == held
    held.setdefault("plugins", {}).setdefault("git-workspace", {})["baseBranch"] = "dev"
    settings.fill("textarea[name='json']", json.dumps(held))
    save(settings)
    assert json.loads(file.read_text()) == held


# --- WEB-56 ------------------------------------------------------------------------------------------

def test_WEB_56_saving_from_the_form_keeps_what_the_form_has_no_control_for(settings):
    """WEB-56: proj's file holds keys no control shows (in git-workspace's section, a plugin of no
    manifest); a setting changed in its form and saved: they are still there."""
    file = settings.roles_file.parent / "projects/proj.json"
    held = json.loads(file.read_text())
    held.setdefault("plugins", {}).setdefault("git-workspace", {})["extra"] = [1, 2]
    held["plugins"]["retired"] = {"x": 1}
    file.write_text(json.dumps(held))
    open_project(settings)
    settings.click("dialog[open] [data-nav='plugin-git-workspace']")
    settings.fill("input[name='plugins.git-workspace.baseBranch']", "dev")
    save(settings)
    held["plugins"]["git-workspace"]["baseBranch"] = "dev"
    assert json.loads(file.read_text()) == held


# --- WEB-60 ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("width", [1280, 899])
def test_WEB_60_a_forms_sections_are_listed_in_a_nav_left_or_along_the_top_and_the_picked_one_shown(settings, width):
    """WEB-60: proj's form has several sections: a nav lists them on the form's left (narrower than
    900 px: along its top), and only the section picked there shows."""
    open_project(settings)  # the menu's Projects: a desk's sidebar
    settings.set_viewport_size({"width": width, "height": 900})
    nav = settings.locator("dialog[open] .nav").first
    assert nav.is_visible()
    names = settings.eval_on_selector_all("dialog[open] [data-nav]", "bs => bs.map(b => b.dataset.nav)")
    assert "general" in names and "plugin-git-workspace" in names
    settings.click("dialog[open] [data-nav='plugin-git-workspace']")
    shown = settings.locator("[data-card='plugin-git-workspace']")
    assert shown.is_visible() and not settings.is_visible("[data-card='general']")
    n, c = nav.bounding_box(), shown.bounding_box()
    if width >= 900:
        assert n["x"] + n["width"] <= c["x"] + 1, (n, c)  # on its left
    else:
        assert n["y"] + n["height"] <= c["y"] + 1 and n["width"] > c["width"] / 2, (n, c)  # along its top


# --- WEB-130 -----------------------------------------------------------------------------------------

def test_WEB_130_a_plugin_switched_off_shows_faded_and_its_settings_take_no_input(settings):
    """WEB-130: dev-server is off for proj: its section's title and settings are faded, and neither
    typing into its command nor clicking its switch changes anything; switched on, they do."""
    open_project(settings)
    settings.click("dialog[open] [data-nav='plugin-dev-server']")
    card = "[data-card='plugin-dev-server']"
    command, run = f"{card} input[name='plugins.dev-server.command']", f"{card} button[name='plugins.dev-server.run']"
    assert settings.get_attribute("button[name='enabled-dev-server']", "aria-checked") == "false"
    on_color = settings.eval_on_selector("[data-card='plugin-git-workspace'] h3", "e => getComputedStyle(e).color")
    assert settings.eval_on_selector(f"{card} h3", FADED) or settings.eval_on_selector(
        f"{card} h3", "e => getComputedStyle(e).color") != on_color, "its title is not faded"
    assert settings.eval_on_selector(command, FADED), "its settings are not faded"
    settings.click(command, force=True)
    settings.keyboard.type("npm start")
    assert settings.input_value(command) == "", "a switched-off plugin's setting took input"
    settings.click(run, force=True)
    assert settings.get_attribute(run, "aria-checked") == "true", "a switched-off plugin's switch took input"
    settings.click("button[name='enabled-dev-server']")
    assert not settings.eval_on_selector(command, FADED)
    settings.fill(command, "npm start")
    assert settings.input_value(command) == "npm start"


# --- WEB-74, WEB-275 ---------------------------------------------------------------------------------

def test_WEB_74_the_roles_sheet_lists_adds_and_deletes_roles_and_opens_each_as_its_form(settings):
    """WEB-74: the Roles sheet lists roles.json's roles; one added is in roles.json at once, one
    deleted gone at once; a role's form has its label, description, briefing, a demo switch (off
    by default) and a section per project group with its authentication methods, model and effort."""
    settings.roles_file.write_text(json.dumps({"coder": {}, "reviewer": {}}))
    settings.click("button[aria-label='Roles']")
    settings.wait_for_selector("dialog[open] form h2:text-is('Roles')")
    for name in ("coder", "reviewer"):
        assert settings.is_visible(f"button[aria-label='Edit role {name}']")
    settings.fill("input[name='new-role']", "tester")
    settings.click("dialog button.add")
    settings.wait_for_selector("dialog[open] form h2:text-is('tester')")
    assert json.loads(settings.roles_file.read_text())["tester"] == {}
    settings.click("dialog[open] button:text-is('Cancel')")
    settings.click("button[aria-label='Roles']")
    settings.click("button[aria-label='Delete role reviewer']")  # the fixture accepts the confirmation
    settings.wait_for_selector("button[aria-label='Delete role reviewer']", state="detached")
    assert sorted(json.loads(settings.roles_file.read_text())) == ["coder", "tester"]
    settings.click("button[aria-label='Edit role coder']")
    settings.wait_for_selector("dialog[open] form h2:text-is('coder')")
    for field in ("input[name='label']", "[name='description']", "textarea[name='briefing']"):
        assert settings.query_selector(field), field
    assert settings.get_attribute("button[name='demo']", "aria-checked") == "false"
    settings.click("[data-nav='group-work']")
    work = "[data-card='group-work']"
    assert settings.query_selector(f"{work} [name='groupSettings.work.model']")
    assert settings.query_selector(f"{work} [name='groupSettings.work.effort']")
    assert "Authentication methods" in settings.inner_text(work)


def orchestrator_switch(page, group):
    """The switch in the role form's section for `group` that enables the orchestrator plugin."""
    name = f"groupSettings.{group}.plugins.orchestrator.enabled"
    found = page.query_selector(f"[data-card='group-{group}'] [name='{name}']") or page.query_selector(
        f"[data-card='group-{group}'] [aria-checked][aria-label*='orchestrator' i]")
    assert found, f"no switch for the orchestrator plugin in the role form's section for group {group}"
    return found


def test_WEB_275_the_role_form_has_a_switch_per_group_for_the_orchestrator_saved_to_group_settings(settings):
    """WEB-275: groups work and home; coder has the orchestrator enabled for work: the section of
    each group has the orchestrator's switch, on for work and off for home; switching home's on
    and work's off and saving writes groupSettings.<group>.plugins.orchestrator.enabled."""
    home = settings.roles_file.parent
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home / "groups/home.json").write_text("{}")
    settings.roles_file.write_text(json.dumps({"coder": {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True}}}}}}))
    open_role(settings)
    settings.click("[data-nav='group-work']")
    work = orchestrator_switch(settings, "work")
    assert work.get_attribute("aria-checked") == "true"
    work.click()
    settings.click("[data-nav='group-home']")
    home_switch = orchestrator_switch(settings, "home")
    assert home_switch.get_attribute("aria-checked") == "false"
    home_switch.click()
    save(settings)
    groups = json.loads(settings.roles_file.read_text())["coder"]["groupSettings"]
    assert groups["home"]["plugins"]["orchestrator"]["enabled"] is True
    assert groups["work"]["plugins"]["orchestrator"].get("enabled") in (False, None)


def orchestrates_switch(page, group):
    """The switch in the role form's section for `group` for whether the role orchestrates it (ORC-222)."""
    name = f"groupSettings.{group}.orchestrates"
    found = page.query_selector(f"[data-card='group-{group}'] [name='{name}']")
    assert found, f"no switch [name='{name}'] in the role form's section for group {group}"
    return found


def test_WEB_275_ORC_222_the_role_form_has_a_switch_per_group_for_orchestrates_saved_to_group_settings(settings):
    """WEB-275, ORC-222: groups work and home; coder orchestrates work (`orchestrates: true`, no
    orchestrator plugin switched on): the section of each group has a switch for whether the role
    orchestrates it, on for work and off for home; switching home's on and work's off and saving
    writes groupSettings.<group>.orchestrates, the orchestrator plugin's switch left as it was."""
    home = settings.roles_file.parent
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home / "groups/home.json").write_text("{}")
    settings.roles_file.write_text(json.dumps({"coder": {"groupSettings": {"work": {"orchestrates": True}}}}))
    open_role(settings)
    settings.click("[data-nav='group-work']")
    work = orchestrates_switch(settings, "work")
    assert work.get_attribute("aria-checked") == "true"
    work.click()
    settings.click("[data-nav='group-home']")
    home_switch = orchestrates_switch(settings, "home")
    assert home_switch.get_attribute("aria-checked") == "false"
    home_switch.click()
    save(settings)
    groups = json.loads(settings.roles_file.read_text())["coder"]["groupSettings"]
    assert groups["home"]["orchestrates"] is True
    assert groups["work"].get("orchestrates") in (False, None)
    for part in groups.values():
        assert not (part.get("plugins") or {}).get("orchestrator", {}).get("enabled"), groups


def plugin_switch(page, group, plugin):
    """The switch in the role form's section for `group` that enables `plugin`."""
    name = f"groupSettings.{group}.plugins.{plugin}.enabled"
    found = page.query_selector(f"[data-card='group-{group}'] [name='{name}']") or page.query_selector(
        f"[data-card='group-{group}'] [aria-checked][aria-label*='{plugin}' i]")
    assert found, f"no switch for the {plugin} plugin in the role form's section for group {group}"
    return found


def test_WEB_275_the_role_form_has_a_switch_per_group_for_mermaid_saved_to_group_settings(settings):
    """WEB-275 (MMD-01): groups work and home; coder has mermaid on for work: the section of each group
    has mermaid's switch beside the orchestrator's, on for work and off for home; switching home's on
    and work's off and saving writes groupSettings.<group>.plugins.mermaid.enabled."""
    home = settings.roles_file.parent
    (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"]}))
    (home / "groups/home.json").write_text("{}")
    settings.roles_file.write_text(json.dumps({"coder": {"groupSettings": {"work": {"plugins": {"mermaid": {"enabled": True}}}}}}))
    open_role(settings)
    settings.click("[data-nav='group-work']")
    orchestrator_switch(settings, "work")
    work = plugin_switch(settings, "work", "mermaid")
    assert work.get_attribute("aria-checked") == "true"
    work.click()
    settings.click("[data-nav='group-home']")
    home_switch = plugin_switch(settings, "home", "mermaid")
    assert home_switch.get_attribute("aria-checked") == "false"
    home_switch.click()
    save(settings)
    groups = json.loads(settings.roles_file.read_text())["coder"]["groupSettings"]
    assert groups["home"]["plugins"]["mermaid"]["enabled"] is True
    assert groups["work"]["plugins"]["mermaid"].get("enabled") in (False, None)


# --- WEB-293 -----------------------------------------------------------------------------------------

def test_WEB_293_CFG_04_a_project_added_in_the_projects_sheet_gets_the_project_files_repo_and_no_plugin(settings):
    """WEB-293, CFG-04: adding project gadget with a repo under group work in the Projects sheet writes
    projects/gadget.json with the repo as its own `repo` and switches on no plugin (no plugin section)."""
    settings.click("button[aria-label='Projects']")
    settings.wait_for_selector("dialog[open] form h2:text-is('Projects')")
    settings.fill("input[name='new-project.work.name']", "gadget")
    settings.fill("input[name='new-project.work.repo']", "https://github.com/o/gadget.git")
    settings.click("[aria-label='Group work'] button.add")
    settings.wait_for_selector("[aria-label='Group work'] button[aria-label='Delete project gadget']")
    written = json.loads((settings.roles_file.parent / "projects/gadget.json").read_text())
    assert written == {"group": "work", "repo": "https://github.com/o/gadget.git"}, \
        f"the project file is not its group and its own repo alone: {written}"


# --- WEB-191 -----------------------------------------------------------------------------------------

def test_WEB_191_saving_a_role_whose_model_is_no_longer_listed_saves_it_without_that_model(board):
    """WEB-191 (with WEB-190): group home runs deepseek, whose API (a stand-in at its profile's
    apiUrl) no longer lists the role's model: the dropdown shows none, and saving the role writes
    roles.json without home's model, the rest of the role kept."""
    class Api(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            body = json.dumps({"object": "list", "data": [{"id": "deepseek-v4-pro"}, {"id": "deepseek-v4-flash"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = board.project.parent / ".config/claude-sandbox"
    roles = home / "roles.json"
    try:
        (home / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds"}}))
        (home / "auth.json").chmod(0o600)
        (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"deepseek": {"profiles": [
            {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}"}]}}}))
        (home / "groups").mkdir(exist_ok=True)
        (home / "groups/home.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
        roles.write_text(json.dumps({"coder": {"label": "Coder", "groupSettings": {"home": {"model": "deepseek-v3-gone"}, "work": {"effort": "high"}}}}))
        open_role(board)
        board.click("[data-nav='group-home']")
        model = "select[name='groupSettings.home.model']"
        board.wait_for_selector(model + ":not([disabled]) option[value='deepseek-v4-flash']", state="attached")
        assert board.input_value(model) == ""
        save(board)
    finally:
        server.shutdown()
    coder = json.loads(roles.read_text())["coder"]
    assert "model" not in coder["groupSettings"].get("home", {})  # its runs start on the agent's default
    assert coder["label"] == "Coder" and coder["groupSettings"]["work"] == {"effort": "high"}  # the rest kept


# --- WEB-72 ------------------------------------------------------------------------------------------

def test_WEB_72_sign_in_to_claude_runs_claude_auth_login_and_a_new_tab_goes_to_the_address_it_prints(board, tmp_path):
    """WEB-72: Claude's Sign in to Claude (the Agents sheet) runs `claude auth login` on the server
    (the stand-in claude on its PATH logs how it was called) and a new tab goes to the address it printed."""
    address = board.base + "/?signed-in-here"
    log = tmp_path / "claude.log"
    claude = tmp_path / "bin/claude"
    claude.write_text(f"#!/bin/sh\necho \"$*\" >> {log}\n[ \"$2\" = status ] && exit 1\necho 'Visit: {address}'\nread c\n")
    claude.chmod(0o755)
    board.click("button[aria-label='Agents']")
    board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
    with board.context.expect_page() as tab:
        board.click("[data-card='agents-claude-code'] button[aria-label='Sign in to Claude']")
    tab.value.wait_for_url(address)
    tab.value.close()
    assert "auth login" in log.read_text().splitlines(), log.read_text()


# --- WEB-134 -----------------------------------------------------------------------------------------

def test_WEB_134_an_agent_without_a_chat_bridge_is_not_offered(board):
    """WEB-134: the server's checkout gets an agent `termonly` (copilot's files under another name,
    no chat.mjs): a project group's agent choice offers the agents with a chat bridge, not it."""
    agents = board.web_json.parent / "agents"  # the server's checkout (board copies agents/ there)
    shutil.copytree(agents / "copilot", agents / "termonly", ignore=shutil.ignore_patterns("chat.mjs", "tests"))
    manifest = json.loads((agents / "termonly/agent.json").read_text())
    (agents / "termonly/agent.json").write_text(json.dumps({**manifest, "name": "termonly", "title": "Terminal only"}))
    assert not (agents / "termonly/chat.mjs").exists()
    open_group(board)
    offered = board.eval_on_selector_all("select[name='agent'] option", "os => os.map(o => o.value)")
    assert "claude" in offered and "copilot" in offered, offered  # the ones with a chat bridge
    assert "termonly" not in offered, f"an agent without chat.mjs is offered: {offered}"


# --- WEB-270, WEB-271: what the page says ------------------------------------------------------------

def update(page, answer=None):
    """Clicks General › Server › Update and restart (its question, in the page, answered Update by the
    `settings` fixture); `answer` (status, body) stands in for the server's where given. The messages
    the page then shows (the browser's own popups, after the update: CLAUDE.md's one exception)."""
    said = []
    page.on("dialog", lambda d: (said.append(d.message), d.accept()))
    asked = len(page.asked)
    if answer:
        page.route("**/api/server/sync", lambda route: route.fulfill(status=answer[0], content_type="application/json",
                                                                      body=json.dumps(answer[1])))
    page.click("button[aria-label='General settings']")
    page.wait_for_selector("dialog[open] form h2:text-is('General')")
    page.click("[data-nav='server']")
    page.click("[data-card='server'] button[aria-label='Update and restart']")
    for _ in range(100):
        if said:
            break
        page.wait_for_timeout(100)
    assert [q for q in page.asked[asked:] if "Update" in q], f"Update and restart asked nothing first: {page.asked}"
    return said


def test_WEB_270_a_failed_pull_shows_the_failing_command_and_its_output(settings, tmp_path):
    """WEB-270: the server's `git pull` fails (a stand-in git on its PATH, before install.sh): the
    page shows the failing command and the end of its output."""
    git = tmp_path / "bin/git"
    git.write_text("#!/bin/sh\ncase \"$*\" in *pull*) echo 'fatal: the remote end hung up unexpectedly' >&2; exit 1 ;; esac\n"
                   "exec /usr/bin/git \"$@\"\n")
    git.chmod(0o755)
    shown = " ".join(update(settings))
    assert "fatal: the remote end hung up unexpectedly" in shown, shown
    assert "git" in shown and "pull" in shown, shown


def test_WEB_271_not_under_systemd_the_page_says_the_server_is_updated_and_to_restart_it_by_hand(settings):
    """WEB-271: the server answers that it updated and is not restarting (not under systemd, its
    own part: drivers/web/tests/acceptance/test_update_restart.py): the page says the server is
    updated and is to be restarted by hand."""
    shown = " ".join(update(settings, (200, {"restarting": False, "failed": []}))).lower()
    assert "updated" in shown, shown
    assert "restart" in shown and ("yourself" in shown or "by hand" in shown), shown


# --- WEB-146, WEB-184: a role no longer in roles.json ------------------------------------------------

def test_WEB_146_a_list_of_roles_shows_a_role_roles_json_lacks_ticked_and_marked_so_it_can_be_taken_out(settings):
    """WEB-146: role lead, an orchestrator of group work, may start coder and ghost (roles.json holds
    lead, coder and reviewer): its section for work shows a checkbox for coder (ticked) and
    reviewer (not), none for lead, and one for ghost, ticked and marked as no such role; unticked
    and saved, ghost is gone from the list."""
    lead = {"groupSettings": {"work": {"plugins": {"orchestrator": {"enabled": True, "roles": ["coder", "ghost"]}}}}}
    settings.roles_file.write_text(json.dumps({"lead": lead, "coder": {}, "reviewer": {}}))
    open_role(settings, "lead")
    settings.click("[data-nav='group-work']")
    name = "groupSettings.work.plugins.orchestrator.roles"
    boxes = f"[data-card='group-work'] input[type=checkbox][name^='{name}.']"
    settings.wait_for_selector(boxes)
    shown = settings.eval_on_selector_all(boxes, """bs => bs.map(b => [b.name.slice(b.name.lastIndexOf('.') + 1),
        b.checked, (b.closest('label') || b.parentElement).textContent])""")
    by_role = {role: (ticked, text) for role, ticked, text in shown}
    assert set(by_role) == {"coder", "reviewer", "ghost"}, shown
    assert by_role["coder"][0] and not by_role["reviewer"][0], shown
    assert by_role["ghost"][0], f"ghost, which the list names, is not ticked: {shown}"
    assert "no such role" in by_role["ghost"][1].lower(), f"ghost is not marked as no such role: {shown}"
    assert "no such role" not in by_role["coder"][1].lower(), shown
    settings.click(f"[data-card='group-work'] input[name='{name}.ghost']")
    save(settings)
    assert json.loads(settings.roles_file.read_text())["lead"]["groupSettings"]["work"]["plugins"]["orchestrator"]["roles"] == ["coder"]


def test_WEB_184_a_role_setting_naming_a_role_roles_json_lacks_shows_it_picked_and_marked(settings):
    """WEB-184: this machine's settings name ghost (no role of roles.json) as the role Resolve runs
    as (github's resolveRole, of type role): on the General sheet its dropdown has the roles by
    label (coder) and ghost, picked and marked as no such role; another picked and saved replaces it."""
    machine = settings.roles_file.parent / "settings.json"
    machine.write_text(json.dumps({"groups": ["work"], "plugins": {"github": {"resolveRole": "ghost"}}}))
    settings.roles_file.write_text(json.dumps({"coder": {"label": "Coder"}}))
    settings.click("button[aria-label='General settings']")
    settings.wait_for_selector("dialog[open] form h2:text-is('General')")
    settings.click("dialog[open] [data-nav='plugin-github']")
    select = "dialog[open] select[name$='resolveRole']"
    settings.wait_for_selector(select)
    options = settings.eval_on_selector(select, "s => [...s.options].map(o => [o.value, o.textContent, o.selected])")
    picked = [o for o in options if o[2]]
    assert picked and picked[0][0] == "ghost", f"ghost is not the role picked: {options}"
    assert "no such role" in picked[0][1].lower(), f"ghost is not marked as no such role: {options}"
    assert ["coder", "Coder", False] in options, options
    settings.select_option(select, "coder")
    save(settings)
    assert json.loads(machine.read_text())["plugins"]["github"]["resolveRole"] == "coder"


# --- WEB-280: what the page says when the server cannot tell which unit it runs in ---------------------

def sync_answer_without_cgroup(tmp_path, monkeypatch):
    """What the web UI server answers Update and restart (POST /api/server/sync) under systemd, its
    own cgroup unreadable: the server in this process on a checkout of the test's own, with a
    driver's a.service and the server's web.service running (a stand-in systemctl), and a git and an
    install.sh that do nothing. (status, JSON)."""
    from infra import paths
    from support.web import api_server
    root, bin_dir = tmp_path / "checkout", tmp_path / "sync-bin"
    for name, unit in (("a", "a.service"), ("web", "web.service")):
        (root / "drivers" / name).mkdir(parents=True)
        (root / "drivers" / name / "driver.json").write_text(json.dumps({"name": name, "units": [{"name": unit, "command": "x.sh"}]}))
    bin_dir.mkdir()
    for path, text in {bin_dir / "git": "exit 0", root / "install.sh": "exit 0",
                       bin_dir / "systemctl": 'case "$*" in *"is-active --quiet a.service"|*"is-active --quiet web.service") exit 0 ;; '
                                              '*is-active*) exit 3 ;; esac'}.items():
        path.write_text("#!/bin/sh\n" + text + "\n")
        path.chmod(0o755)
    monkeypatch.setattr(paths, "ROOT", root)
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    monkeypatch.setenv("INVOCATION_ID", "x")
    monkeypatch.setenv("CLAUDE_SANDBOX_CGROUP", str(tmp_path / "no-such-cgroup"))
    call = api_server(tmp_path / "sync-home", monkeypatch)
    try:
        status, body, _ = call("POST", "/api/server/sync")
    finally:
        call.server.shutdown()
    return status, body


def test_WEB_280_its_cgroup_unreadable_the_general_sheet_says_the_server_and_units_are_to_be_restarted_by_hand(
        settings, tmp_path, monkeypatch):
    """WEB-280: the server's answer when, under systemd, it cannot read its own cgroup (a.service
    and its own unit running) is what the page gets: the General sheet, where WEB-238's report
    appears, says the update was not applied in full, that the web UI server and the drivers' other
    running units (a.service) were not restarted, and that they are to be restarted by hand."""
    (tmp_path / "sync-home").mkdir()
    answer = sync_answer_without_cgroup(tmp_path, monkeypatch)
    said = update(settings, answer)
    shown = " ".join(said + [settings.inner_text("dialog[open] [data-card='server']")])
    low = shown.lower()
    assert "not applied in full" in low, shown
    assert "a.service" in shown, shown
    assert "server" in low, shown
    # What it asks of the user covers the units too, not the server alone ("restart it yourself").
    asks = [s for s in re.split(r"[.\n]", low) if "by hand" in s or "yourself" in s]
    assert any("units" in s or "them" in s for s in asks), \
        f"not said that the server and the drivers' units are to be restarted by hand: {shown}"
