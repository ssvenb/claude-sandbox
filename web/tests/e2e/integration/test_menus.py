"""The web UI in a real browser (the menus: a project's plugins, roles and their models, this machine's settings, groups and authentications), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""
import json

from support.browser import RUN, choices, choose


def test_the_gear_configures_the_projects_plugins_in_its_file(board):
    """Every setting made in a project's file gets a control of its type; what the form has none
    for is kept; a role's authentication methods and this machine's are not there. Its group is
    picked from those there are."""
    file = board.project.parent / ".config/claude-sandbox/projects/proj.json"
    file.write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git",
                                "plugins": {"git-workspace": {"enabled": True, "baseBranch": "dev", "extra": 1},
                                            "retired": {"x": 1}}}))
    board.click("button[aria-label='Settings']")
    board.wait_for_selector("dialog[open] [data-nav='plugin-virtualization']:has-text('Docker and VMs')")  # its readable name
    assert board.eval_on_selector_all("dialog[open] .path .crumb, dialog[open] .path h2", "es => es.map(e => e.textContent)") == [
        "Projects", "work", "proj"]  # where the sheet is: the layers above it, then its name
    assert board.is_visible("select[name='group']") and not board.is_visible("input[name='plugins.git-workspace.baseBranch']")  # one section at a time
    assert not board.query_selector("dialog .nav .lamp")  # the nav: names alone
    assert board.input_value("input[name='plugins.git-workspace.baseBranch']") == "dev"
    assert board.input_value("input[name='repo']") == "https://github.com/o/proj.git"  # the repo it works on: the sandbox's own (CFG-04)
    assert board.input_value("select[name='group']") == "work"
    assert board.eval_on_selector_all("select[name='group'] option", "os => os.map(o => o.value)") == ["", "work", "home"]
    assert "extra" in board.text_content("[data-card='plugin-git-workspace'] .kept")
    assert not board.query_selector("[data-card='plugin-ca-certs']")  # this machine's
    assert not board.query_selector("[data-card='plugin-token-auth']")  # a role's, per group: nothing of it here
    # Run by their settings: no switch of their own; git-workspace by its own (GW-01).
    for name in ("permissions", "virtualization", "project-setup", "upstream-proxy"):
        assert not board.query_selector(f"button[name='enabled-{name}']"), name
    assert board.get_attribute("button[name='enabled-git-workspace']", "aria-checked") == "true"
    assert board.get_attribute("button[name='enabled-dev-server']", "aria-checked") == "false"  # every switch off until switched on
    assert board.query_selector("[data-card='plugin-permissions']")  # what the agent may do: the project's now
    assert not board.query_selector("select[name='agent']")  # which agent runs: the group's (SET-48)

    # A plugin of toggles: switching one on is what runs it.
    board.select_option("select[name='group']", "home")
    board.click("[data-nav='plugin-virtualization']")  # the section picked in the nav shows, the others stay in the form
    assert not board.is_visible("select[name='group']")
    board.click("button[name='plugins.virtualization.kvm']")

    # Lists: + Add a row each; one left empty is not saved.
    deps = "[data-card='plugin-project-setup'] .field:has(label:text-is('apt packages'))"
    board.click("[data-nav='plugin-project-setup']")
    board.click(deps + " button.add")
    board.fill("input[name='plugins.project-setup.apt.0']", "ripgrep")
    board.click(deps + " button.add")

    # A route: an object in a list, with what it may be called with (its credential) in it.
    routes = "[data-card='plugin-upstream-proxy']"
    board.click("[data-nav='plugin-upstream-proxy']")
    board.click(routes + " .field:has(label:text-is('Routes')) > .control > .entries > button.add")
    board.fill("input[name='plugins.upstream-proxy.routes.0.name']", "api")
    board.fill("input[name='plugins.upstream-proxy.routes.0.upstream']", "https://api.example.com")
    assert board.query_selector("[name^='plugins.upstream-proxy.routes.0.auth']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('routes[0].port is required')")  # the server's check
    assert json.loads(file.read_text())["group"] == "work"  # nothing saved
    board.fill("input[name='plugins.upstream-proxy.routes.0.port']", "8081")

    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {
        "group": "home", "repo": "https://github.com/o/proj.git",
        "plugins": {"git-workspace": {"enabled": True, "baseBranch": "dev", "extra": 1}, "retired": {"x": 1},
                    "virtualization": {"kvm": True}, "project-setup": {"apt": ["ripgrep"]},
                    "upstream-proxy": {"routes": [{"name": "api", "upstream": "https://api.example.com", "port": 8081}]}}}

    board.click("button[aria-label='Settings']")  # opens on what the file holds now
    board.wait_for_selector("dialog[open] input[type=search]")  # read: the form, not the spinner
    assert board.get_attribute("button[name='plugins.virtualization.kvm']", "aria-checked") == "true"
    board.fill("input[type=search]", "base branch")  # the filter keeps the matching settings
    board.wait_for_selector("input[name='plugins.git-workspace.baseBranch']", state="visible")  # its section shown
    assert not board.is_visible("button[name='plugins.virtualization.kvm']")

    # The JSON view edits the whole file; a typo there is reported, not saved.
    board.click(".modes button:has-text('JSON')")
    text = board.input_value("textarea[name='json']")
    assert json.loads(text)["plugins"]["git-workspace"] == {"enabled": True, "baseBranch": "dev", "extra": 1}  # "extra": what no form control holds stays
    edited = json.loads(text)
    edited["plugins"]["git-workspace"]["baseBranch"] = "main"
    text = json.dumps(edited)
    board.fill("textarea[name='json']", text)
    board.click(".modes button:has-text('Form')")
    assert board.input_value("input[name='plugins.git-workspace.baseBranch']") == "main"
    board.click(".modes button:has-text('JSON')")
    board.fill("textarea[name='json']", "{oops")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('Not valid JSON')")
    board.fill("textarea[name='json']", text)
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text())["plugins"]["git-workspace"] == {"enabled": True, "baseBranch": "main", "extra": 1}


def test_a_roles_form_offers_the_effort_and_the_listed_models_where_the_groups_agent_takes_them(board):
    """WEB-186..WEB-189, SET-64: work runs claude (both), home copilot (neither); this HOME has no
    Claude login, so its models cannot be listed: the form says why and keeps the saved one."""
    home = board.project.parent / ".config/claude-sandbox"
    (home / "groups").mkdir(exist_ok=True)
    (home / "groups/home.json").write_text(json.dumps({"agent": "copilot"}))
    roles = home / "roles.json"
    roles.write_text(json.dumps({"coder": {"groupSettings": {"work": {"model": "claude-fable-5-2"}}}}))
    board.click("button[aria-label='Roles']")
    board.click("button[aria-label='Edit role coder']")
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    board.click("[data-nav='group-work']")
    effort = "select[name='groupSettings.work.effort']"
    assert board.eval_on_selector_all(effort + " option", "os => os.map(o => o.value)") == ["low", "medium", "high", "xhigh", "max"]
    board.wait_for_selector("[data-card='group-work'] .models .note.error")
    assert "The models cannot be listed" in board.inner_text("[data-card='group-work'] .models .note")
    assert board.is_disabled("select[name='groupSettings.work.model']")
    assert board.input_value("select[name='groupSettings.work.model']") == "claude-fable-5-2"
    assert not board.query_selector("[name='groupSettings.home.effort']") and not board.query_selector("[name='groupSettings.home.model']")
    board.select_option(effort, "high")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(roles.read_text())["coder"] == {"groupSettings": {"work": {"model": "claude-fable-5-2", "effort": "high"}}}


def test_saving_a_role_whose_model_is_no_longer_listed_removes_it_from_roles_json(board):
    """WEB-190, WEB-191: group home runs deepseek, whose API (its profile's apiUrl, a local stand-in)
    no longer lists the role's model; the form shows none picked, and saving it removes the model."""
    import http.server
    import threading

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
    try:
        home = board.project.parent / ".config/claude-sandbox"
        (home / "auth.json").write_text(json.dumps({"ds": {"type": "api-key", "key": "sk-ds-secret"}}))
        (home / "auth.json").chmod(0o600)
        (home / "settings.json").write_text(json.dumps({"groups": ["work", "home"], "agents": {"deepseek": {"profiles": [
            {"name": "p", "auth": "ds", "apiUrl": f"http://127.0.0.1:{server.server_port}"}]}}}))
        (home / "groups").mkdir(exist_ok=True)
        (home / "groups/home.json").write_text(json.dumps({"agent": "deepseek", "agentProfile": "p"}))
        roles = home / "roles.json"
        roles.write_text(json.dumps({"coder": {"groupSettings": {"home": {"model": "deepseek-v3-retired"}, "work": {"effort": "high"}}}}))
        board.click("button[aria-label='Roles']")
        board.click("button[aria-label='Edit role coder']")
        board.wait_for_selector("dialog[open] form h2:text-is('coder')")
        board.click("[data-nav='group-home']")
        model = "select[name='groupSettings.home.model']"
        board.wait_for_selector(model + ":not([disabled]) option[value='deepseek-v4-flash']", state="attached")  # listed
        assert board.input_value(model) == ""  # the saved one is not among them: none picked
        board.click("dialog button[type=submit]")
        board.wait_for_selector("dialog[open]", state="detached")
    finally:
        server.shutdown()
    coder = json.loads(roles.read_text())["coder"]
    assert "model" not in coder["groupSettings"].get("home", {})  # its runs start on the agent's default
    assert coder["groupSettings"]["work"] == {"effort": "high"}  # the rest of the role as it was


def test_the_menus_roles_are_made_and_edited_and_a_session_picks_one(board):
    """A role is a briefing and, for each project group, its settings there: its authentication
    methods, picked from those of their type by name; every project can be started as every role."""
    home = board.project.parent / ".config/claude-sandbox"
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app"}, "reviewer": {"type": "github-app"},
                                                "openai": {"type": "api-key", "key": "never-shown"}, "gcs": {"type": "gcp-service-account"}}))
    (home / "auth.json").chmod(0o600)
    roles = home / "roles.json"
    tokens = lambda name: {"token-auth": {"tokens": [{"kind": "github-app", "auth": name}]}}  # noqa: E731
    roles.write_text(json.dumps({"coder": {"label": "Coder", "description": "Writes code.", "groupSettings": {"work": {"plugins": tokens("coder")}}}}))
    board.click("button[aria-label='Roles']")
    board.wait_for_selector("dialog[open] form h2:text-is('Roles')")
    # What a role is for is behind its ⓘ, not in the row.
    assert "Writes code." not in board.inner_text("button[aria-label='Edit role coder']")
    board.click("button[aria-label='About Coder']")
    assert board.inner_text(".tip:popover-open") == "Coder\n\nWrites code."
    board.keyboard.press("Escape")  # closes the tip, not the dialog
    board.wait_for_selector(".tip:popover-open", state="detached")

    # Added at once, then opened.
    board.fill("input[name='new-role']", "reviewer")
    board.click("dialog button.add")
    board.wait_for_selector("dialog[open] form h2:text-is('reviewer')")
    assert json.loads(roles.read_text())["reviewer"] == {}
    board.click("dialog[open] button:text-is('Cancel')")
    board.click("button[aria-label='Roles']")
    assert board.inner_text("button[aria-label='Edit role coder']") == "Coder"  # its label alone
    board.click(".row:has(> [aria-label='Edit role coder'])", position={"x": 400, "y": 20})  # anywhere on the row opens it
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    cards = board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)")
    assert cards == ["general", "group-work", "group-home"]  # a section per group: nothing else is a role's
    assert board.input_value("input[name='label']") == "Coder"
    assert board.eval_on_selector("textarea[name='briefing']", "e => e.getBoundingClientRect().height") >= 300  # a page of text
    board.fill("textarea[name='briefing']", "You write code.")
    heads = board.eval_on_selector_all("[data-card=group-home] h4.group", "hs => hs.map(h => h.textContent)")
    # each owner's under its name (Claude Code's MCP servers, the mermaid plugin's switch, the orchestrator's switch and limits, token-auth's
    # methods); who works on the repo is the group's
    assert heads == ["Claude Code", "Mermaid diagrams", "Orchestrator", "Authentication methods"]
    assert board.query_selector("[data-card=group-home] input[name='groupSettings.home.targetBranch']")  # the sandbox's own, a role's
    options = lambda sel: board.eval_on_selector_all(sel + " option", "os => os.map(o => o.value)")  # noqa: E731
    assert board.input_value("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']") == "coder"
    assert options("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']") == ["", "coder", "gcs", "reviewer"]  # either kind
    assert "never-shown" not in board.content()  # names, never what they hold
    board.click("[data-nav='group-work']")
    board.click("[data-card='group-work'] .item .head .toggle")
    board.select_option("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']", "reviewer")
    board.click("dialog .path .crumb:text-is('Roles')")  # the path leads back to the list, dropping what was typed
    board.wait_for_selector("dialog[open] form h2:text-is('Roles')")
    board.click("button[aria-label='Edit role coder']")
    board.wait_for_selector("dialog[open] form h2:text-is('coder')")
    assert board.input_value("textarea[name='briefing']") == ""
    board.fill("textarea[name='briefing']", "You write code.")
    board.click("[data-nav='group-work']")
    board.click("[data-card='group-work'] .item .head .toggle")
    board.select_option("select[name='groupSettings.work.plugins.token-auth.tokens.0.auth']", "reviewer")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(roles.read_text())["coder"] == {
        "label": "Coder", "description": "Writes code.", "briefing": "You write code.",
        "groupSettings": {"work": {"plugins": tokens("reviewer")}}}

    # A new session of any project is started as the role picked.
    board.wait_for_selector(".starter .pick[aria-label=Role]")
    choose(board, "Role", "reviewer")
    with board.context.expect_page() as tab:
        board.click("button[aria-label='Start session']")
    # …which its chat's header names, and so does its window on the board.
    tab.value.wait_for_selector("#bar .who span:has-text('/ reviewer')")
    tab.value.close()
    board.wait_for_selector(".window .badge.role[aria-label='Role: reviewer']")
    started = json.loads(board.evaluate("fetch('/api/sessions').then(r => r.text())"))["sessions"]
    assert [s["role"] for s in started if s["kind"] == "run"] == ["reviewer"]

    # …and on the branch of the open pull request picked, which the run is given again (--branch).
    assert choices(board, "Branch") == ["New branch", f"claude-code/20261112-{RUN}", "fix/by-hand"]  # #3's and #4's; #2 is merged
    choose(board, "Branch", "fix/by-hand")
    with board.context.expect_page() as tab:
        board.click("button[aria-label='Start session']")
    # Its run is worked out before it is a session (USR-02): until then the list goes without it.
    board.wait_for_function("() => document.querySelectorAll('.window .badge.role').length === 2")
    tab.value.close()
    started = json.loads(board.evaluate("fetch('/api/sessions').then(r => r.text())"))["sessions"]
    assert sorted(s["branch"] for s in started if s["kind"] == "run") == ["", "fix/by-hand"]

    # Deleted at once.
    board.click("button[aria-label='Roles']")
    board.click("button[aria-label='Delete role coder']")
    board.wait_for_selector("button[aria-label='Delete role coder']", state="detached")
    assert list(json.loads(roles.read_text())) == ["reviewer"]


def test_the_menus_settings_and_agents_hold_this_machines_own(board):
    file = board.project.parent / ".config/claude-sandbox/settings.json"
    file.write_text(json.dumps({"groups": ["work", "home"]}))  # without the board's own profile
    board.click("button[aria-label='General settings']")
    board.wait_for_selector("dialog[open] form h2:text-is('General')")
    assert board.eval_on_selector_all("dialog[open] .nav button .name", "bs => bs.map(b => b.textContent)") == [
        "General", "Authentications", "CA certificates", "GitHub", "Server"]
    # GH-19: the role an issue's Resolve runs as, this machine's (github's): unset, asked each time.
    board.click("[data-nav='plugin-github']")
    assert board.eval_on_selector("[data-card='plugin-github'] select", "s => s.options[s.selectedIndex].textContent") == "Ask each time"
    board.click("[data-nav='server']")
    board.wait_for_selector("[data-card='server'] pre:has-text('./install.sh')")  # what updates the server
    board.click("[data-nav='plugin-ca-certs']")
    assert board.query_selector("[data-card='plugin-ca-certs']") and not board.query_selector("[data-card='plugin-permissions']")
    assert not board.query_selector("[data-card='plugin-agent-status']")  # a project's
    assert not board.query_selector("[data-card='agents']") and not board.query_selector("[data-card='projects']")  # the menu's own
    board.click("button[name='enabled-ca-certs']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {"groups": ["work", "home"], "plugins": {"ca-certs": {"enabled": True}}}

    # The agents: one block, each one's directory, mount and token; the rest of the file kept.
    board.click("button[aria-label='Agents']")
    board.wait_for_selector("dialog[open] form h2:text-is('Agents')")
    assert board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)") == [
        "agents-claude-code", "agents-github-copilot", "agents-deepseek"]  # a section per agent
    assert board.eval_on_selector_all("dialog[open] .nav .name", "hs => hs.map(h => h.textContent)") == ["Claude Code", "GitHub Copilot", "DeepSeek"]
    assert board.is_visible("[data-card='agents-claude-code'] button[aria-label='Sign in to Claude']")  # its own row
    for agent in ("claude", "copilot"):
        for name in ("homeDir", "homeMount"):
            assert board.query_selector(f"[name='agents.{agent}.{name}']"), (agent, name)
        assert not board.query_selector(f"[name='agents.{agent}.auth']")  # a profile's (SET-46)
    # Its profiles: added, named, given a version (WEB-159); no model or effort, a role's now (SET-46).
    board.click("[data-card='agents-claude-code'] .field:has(label:text-is('Profiles')) button.add")
    board.fill("input[name='agents.claude.profiles.0.name']", "team")
    assert not board.query_selector("[name='agents.claude.profiles.0.model']") and not board.query_selector("[name='agents.claude.profiles.0.effort']")
    board.fill("input[name='agents.claude.profiles.0.agentVersion']", "2.1.0")
    board.fill("input[name='agents.claude.homeDir']", "/h")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(file.read_text()) == {"groups": ["work", "home"], "plugins": {"ca-certs": {"enabled": True}},
                                            "agents": {"claude": {"homeDir": "/h", "profiles": [{"name": "team", "agentVersion": "2.1.0"}]}}}



def test_the_update_commands_are_copied_where_the_page_has_no_clipboard_api(board):
    """WEB-335 regression (#553's review): over plain http off localhost the browser has no Clipboard API, and what the page copied
    through lay outside the General sheet, a modal dialog: "Copied" was said and the clipboard kept what it had. The page is
    this board's, at a name that is not localhost; what was copied is what pasting gives."""
    here = board.url.rstrip("/")

    def serve(route):  # by the board's server, which knows itself by its own name alone
        headers = {k: v for k, v in route.request.headers.items() if k not in ("host", "origin", "referer")}
        route.fulfill(response=route.fetch(url=route.request.url.replace("http://box.test", here), headers=headers))
    board.context.route("http://box.test/**", serve)
    board.goto("http://box.test/")
    assert board.evaluate("navigator.clipboard === undefined"), "the check itself: the page has the Clipboard API"
    board.click("button[aria-label='General settings']")
    board.click("dialog[open] [data-nav='server']")
    board.click("[data-card='server'] button.copy")
    board.focus("dialog[open] input[type=search]")
    board.keyboard.press("ControlOrMeta+V")
    pasted = board.input_value("dialog[open] input[type=search]")  # one line: its line breaks are gone
    assert "git pull" in pasted and "./install.sh" in pasted, pasted
    board.context.unroute_all(behavior="ignoreErrors")

def test_the_menus_projects_add_and_delete_groups_and_their_projects_and_set_a_groups_settings(board):
    board.click("button[aria-label='Projects']")
    board.wait_for_selector("dialog[open] form h2:text-is('Projects')")

    # Groups, each listing its projects; a project is added under its group. All at once.
    settings = board.project.parent / ".config/claude-sandbox/settings.json"
    groups = lambda: board.eval_on_selector_all("dialog[open] section .head b", "bs => bs.map(b => b.textContent)")  # noqa: E731
    assert groups() == ["work", "home"] and board.text_content("[aria-label='Group work'] .project-row .mono") == "proj"
    board.fill("input[name='new-group']", "play")
    board.click("dialog[open] button:text-is('Add group')")
    board.wait_for_selector("[aria-label='Group play']")
    assert json.loads(settings.read_text())["groups"] == ["work", "home", "play"]
    board.fill("input[name='new-project.play.name']", "other")
    board.fill("input[name='new-project.play.repo']", "https://github.com/o/other.git")
    board.click("[aria-label='Group play'] button.add")
    board.wait_for_selector("[aria-label='Group play'] button[aria-label='Delete project other']")
    assert json.loads((board.project.parent / ".config/claude-sandbox/projects/other.json").read_text()) == {"group": "play", "repo": "https://github.com/o/other.git"}  # WEB-293
    board.click("button[aria-label='Delete group play']")
    board.wait_for_selector("dialog .error:has-text('still used by project other')")  # a group with a project stays
    board.click("button[aria-label='Delete project other']")
    board.wait_for_selector("button[aria-label='Delete project other']", state="detached")
    assert not (board.project.parent / ".config/claude-sandbox/projects/other.json").exists()
    board.click("button[aria-label='Delete group play']")
    board.wait_for_selector("[aria-label='Group play']", state="detached")
    assert json.loads(settings.read_text())["groups"] == ["work", "home"]

    # A group's settings, behind its gear: who works on the repo, for every project of it.
    board.click("button[aria-label='Settings of group work']")
    board.wait_for_selector("dialog[open] form h2:text-is('work')")
    # github's switch and token-auth's tokens without a role are the group's too (GH-01, TOK-54).
    assert board.eval_on_selector_all("dialog[open] .card", "cs => cs.map(c => c.dataset.card)") == [
        "general", "agent", "plugin-gcp-vm", "plugin-git-workspace", "plugin-github", "plugin-token-auth"]
    board.click("dialog[open] [data-nav='agent']")
    assert board.is_visible("select[name='agent']") and board.query_selector("select[name='agentProfile']")  # which agent, which profile (WEB-158)
    board.click("dialog[open] [data-nav='plugin-git-workspace']")  # its sections: one at a time
    assert not board.query_selector("[name='plugins.git-workspace.baseBranch']")  # the project's
    board.click("dialog[open] [data-nav='general']")
    board.fill("input[name='branchPrefix']", "bot")  # the sandbox's own, the group's (SET-23)
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    group = board.project.parent / ".config/claude-sandbox/groups/work.json"
    assert json.loads(group.read_text()) == {"branchPrefix": "bot"}

    # A project's settings, behind its gear.
    board.click("button[aria-label='Projects']")
    board.click("button[aria-label='Settings of project proj']")
    board.wait_for_selector("dialog[open] form h2:text-is('proj')")
    board.click("dialog .path .crumb:text-is('work')")  # its path leads to its group's sheet, and on to the projects
    board.wait_for_selector("dialog[open] form h2:text-is('work')")
    assert board.input_value("input[name='branchPrefix']") == "bot"
    board.click("dialog .path .crumb:text-is('Projects')")
    board.click("button[aria-label='Settings of project proj']")
    board.wait_for_selector("dialog[open] form h2:text-is('proj')")
    assert not board.query_selector("[name='branchPrefix']")  # the group's
    board.click("dialog[open] button:text-is('Cancel')")


def test_the_menus_settings_edit_your_authentications(board):
    auth = board.project.parent / ".config/claude-sandbox/auth.json"
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text(json.dumps({"coder": {"type": "github-app", "appId": "1", "privateKeyFile": "~/k.pem", "extra": 1}}))
    auth.chmod(0o600)  # AUTH-05: a file its group or others may read is refused
    board.click("button[aria-label='General settings']")
    board.wait_for_selector("dialog[open] form h2:text-is('General')")
    board.click("[data-nav='auth']")  # the sandbox's General card leads (WEB-309)

    # Authentications: an entry each, its fields those of its type; what the form has none for is kept.
    assert board.input_value("input[name='auth.0.appId']") == "1"
    assert board.text_content("[data-card=auth] .kind h5") == "github-app"  # grouped by type

    # A file is no path to type: it has its place under the entry's name, uploaded there at once.
    key = auth.parent / "auth-files/coder/privateKey"
    board.click("[data-card=auth] .item .toggle:has-text('coder')")
    field = ".field:has(label:text-is('privateKeyFile'))"
    assert "auth-files" not in board.text_content(field)  # its place is not shown
    board.wait_for_selector(f"{field} button.dropzone")
    assert board.text_content(f"{field} .file").strip() == ""  # icons only
    with board.expect_file_chooser() as chooser:
        board.click(f"{field} button.dropzone")
    chooser.value.set_files([{"name": "coder.pem", "mimeType": "application/x-pem-file", "buffer": b"PEM"}])
    board.wait_for_selector(f"{field} .filecard .tile[aria-label^='Not a PEM key · 3 B']")  # what it is, on hover
    assert key.read_bytes() == b"PEM" and key.stat().st_mode & 0o777 == 0o600
    board.click(".field:has(label:text-is('Entries')) > .control > .entries > button.add")
    board.fill("input[name='auth.1.name']", "openai")
    board.select_option("select[name='auth.1.type']", "api-key")
    assert not board.is_visible("input[name='auth.1.appId']")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog .error:has-text('lacks key')")  # the server's check
    board.fill("input[name='auth.1.key']", "sk")
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(auth.read_text()) == {"coder": {"type": "github-app", "appId": "1", "extra": 1},  # no path any more
                                            "openai": {"type": "api-key", "key": "sk"}}
    assert auth.stat().st_mode & 0o777 == 0o600

    # The JSON view edits both files, each under its key.
    board.click("button[aria-label='General settings']")
    board.click(".modes button:has-text('JSON')")
    board.fill("textarea[name='json']", json.dumps({"auth": {"openai": {"type": "api-key", "key": "sk2"}},
                                                    "machine": {"groups": ["work"], "plugins": {"ca-certs": {"enabled": True}}}}))
    board.click("dialog button[type=submit]")
    board.wait_for_selector("dialog[open]", state="detached")
    assert json.loads(auth.read_text()) == {"openai": {"type": "api-key", "key": "sk2"}}
    assert json.loads((auth.parent / "settings.json").read_text()) == {"groups": ["work"], "plugins": {"ca-certs": {"enabled": True}}}
