"""The web UI in a real browser (the dashboard's layout: its chat bar, sessions, projects and orchestrators, and how each side scrolls), on the dashboard of
web/tests/e2e/conftest.py (`board`)."""

from support.browser import choose, icon


def test_the_dashboard_is_a_chat_bar_over_running_sessions_and_projects(board):
    assert board.title() == "Dashboard" and "<rect" in icon(board)
    assert board.query_selector("h1") is None and board.query_selector(".totals") is None
    assert board.locator("h2.band").all_inner_texts() == ["Projects"]  # nothing runs: no side for it, and no word about it
    assert "Nothing running" not in board.inner_text("#board")
    for name in ("New session", "Settings"):  # the project's buttons, on its panel on the right
        button = board.query_selector(f".project button[aria-label='{name}']")
        assert button.inner_text() == "" and button.query_selector("svg") and button.get_attribute("title")
    assert board.inner_text(".project .head h3 small") == "claude"  # the project's agent, as run.sh --web says
    assert " ".join(board.inner_text(".project h4").split()) == "Issues 1"  # what its plugins list, under it
    assert board.query_selector(".project button.session") is None  # and no sessions there
    board.resume()
    assert board.locator("h2.band").all_inner_texts() == ["Running now", "Projects"]
    assert board.inner_text(".running .group > h3") == "proj"  # a running session, under its project
    assert board.query_selector("button[aria-label='VS Code']") is None  # that is the session's own page's
    # The left is beside the right, both under the chat bar.
    bar, left, right = (board.locator(sel).bounding_box() for sel in (".starter", ".running", ".projects"))
    assert bar["y"] + bar["height"] <= left["y"] and left["x"] + left["width"] <= right["x"]


def test_with_nothing_running_each_project_sits_right_under_the_one_before(board):
    board.set_viewport_size({"width": 1280, "height": 800})
    board.evaluate("""() => {
        const {state, plugins} = dashboard, p = state.projects[0];
        plugins[p].lists[0].items = Array.from({length: 12}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        state.projects = [p, ...['/b', '/c', '/d'].map(q => p + q)];
        state.project_groups = Object.fromEntries(state.projects.map(q => [q, state.project_groups[p]]));  // one group's columns
        dashboard.render();
    }""")
    boxes = [board.locator(".project").nth(k).bounding_box() for k in range(4)]
    stacked = [(a, b) for a, b in zip(boxes, boxes[1:]) if a["x"] == b["x"]]
    assert stacked and all(abs(b["y"] - (a["y"] + a["height"]) - 12) < 1 for a, b in stacked)  # no row's gap under a short one


def test_with_nothing_running_no_project_is_cut_across_columns_and_the_projects_only_scroll_down(board):
    # WEB-33: the columns sit under each group's heading, not on the side that scrolls; a panel taller than
    # what is left of the window once cut into strips, one to a column, and the side scrolled sideways.
    board.set_viewport_size({"width": 1280, "height": 600})
    board.evaluate("""() => {
        const {state, plugins} = dashboard, p = state.projects[0];
        plugins[p].lists[0].items = Array.from({length: 30}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        const groups = {[p]: 'work', [p + '/b']: 'work', [p + '/c']: 'home', [p + '/d']: 'home', [p + '/e']: 'play', [p + '/f']: 'play'};
        state.groups = ['work', 'home', 'play'];
        state.projects = Object.keys(groups);
        state.project_groups = groups;
        dashboard.render();
    }""")
    assert board.locator(".board.quiet h3.cluster").all_text_contents() == ["work", "home", "play"]
    side = ".board.quiet .projects"
    assert board.eval_on_selector(side, "e => e.scrollWidth <= e.clientWidth")  # never sideways
    assert board.eval_on_selector(side, "e => e.scrollHeight > e.clientHeight")  # taller than the window: it scrolls down
    rects = board.eval_on_selector_all(".project", "ps => ps.map(p => p.getClientRects().length)")
    assert rects == [1] * 6  # each panel whole, in one column
    boxes = [board.locator(".project").nth(k).bounding_box() for k in range(6)]
    assert boxes[0]["height"] > 600 and all(b["height"] > 40 for b in boxes)  # the tall one whole, none a strip


def test_each_side_of_the_dashboard_scrolls_on_its_own_under_a_chat_bar_that_stays(board):
    board.set_viewport_size({"width": 1280, "height": 500})
    board.resume()
    # More on each side than fits: sessions on the left, a long list on the right.
    board.evaluate("""() => {
        const {state, plugins} = dashboard, s = state.sessions[0];
        state.sessions = Array.from({length: 30}, (_, i) => ({...s, id: 'x' + i, run_id: null}));
        const said = plugins[state.projects[0]];
        said.lists[0].items = Array.from({length: 40}, (_, i) => ({ref: '#' + i, title: 'Issue ' + i, url: location.origin + '/i/' + i}));
        dashboard.render();
    }""")
    box = lambda sel: board.locator(sel).bounding_box()  # noqa: E731
    bar = box(".starter")
    for side, other in ((".running", ".projects"), (".projects", ".running")):
        assert board.eval_on_selector(side, "e => e.scrollHeight > e.clientHeight + 200")
        board.eval_on_selector(side, "e => e.scrollTo(0, 300)")
        assert board.eval_on_selector(side, "e => e.scrollTop") == 300
        assert board.eval_on_selector(other, "e => e.scrollTop") == 0  # the other side stays where it was
        board.eval_on_selector(side, "e => e.scrollTo(0, 0)")
    board.eval_on_selector(".running", "e => e.scrollTo(0, e.scrollHeight)")
    board.mouse.move(400, 300)
    board.mouse.wheel(0, 2000)  # the page itself has nowhere to go
    assert board.evaluate("[scrollY, document.documentElement.scrollHeight - innerHeight]") == [0, 0]
    assert box(".starter") == bar
    for side in (".running", ".projects"):  # both end at the window's bottom edge
        assert abs(box(side)["y"] + box(side)["height"] - 500) < 1

    board.set_viewport_size({"width": 600, "height": 500})  # one column: the page scrolls, the bar stays at its top
    board.mouse.wheel(0, 900)
    board.wait_for_function("scrollY > 300")
    assert box(".starter")["y"] < 20



def test_the_orchestrators_band_is_one_row_across_the_page_that_scrolls_sideways(board):
    board.set_viewport_size({"width": 1280, "height": 800})
    board.resume()
    board.evaluate("""() => {
        const {state} = dashboard, s = state.sessions[0];
        state.groups = ['work'];
        state.sessions = [...state.sessions, ...Array.from({length: 8}, (_, i) =>
            ({...s, id: 'o' + i, project: '', group: 'work', run_id: 'o' + i, title: 'Run ' + i, exit: i % 2 ? 0 : null}))];
        dashboard.render();
    }""")
    box = lambda sel: board.locator(sel).bounding_box()  # noqa: E731
    assert board.locator("h2.band").all_inner_texts() == ["Orchestrators", "Running now", "Projects"]
    windows = [board.locator(".orchestrators .window").nth(k).bounding_box() for k in range(8)]
    assert len({w["y"] for w in windows}) == 1  # one row
    band = box(".orchestrators")
    assert box(".starter")["y"] + box(".starter")["height"] <= band["y"] and band["y"] + band["height"] <= box(".running")["y"]
    assert board.eval_on_selector(".orchestrators .strip", "e => e.scrollWidth > e.clientWidth")  # wider than the page: it scrolls
    assert board.evaluate("document.documentElement.scrollWidth <= innerWidth")  # not the page
    assert board.eval_on_selector(".orchestrators .window.ended", "e => getComputedStyle(e).opacity") == "0.6"


def test_on_a_phone_the_chat_bar_keeps_its_picks_and_button_apart_and_inside_it(board):
    board.set_viewport_size({"width": 375, "height": 700})
    board.evaluate("""() => {  // every pick there is, with names as long as real ones
        const {state} = dashboard, p = state.projects[0], q = p + '-claude-sandbox-with-a-long-name';
        state.projects = [p, q];
        state.project_groups = {...state.project_groups, [q]: state.project_groups[p]};
        state.roles = [{name: 'coder', description: null}, {name: 'reviewer', description: null}];
        dashboard.render();
    }""")
    assert board.locator(".starter .pick").count() == 4
    choose(board, "Project", board.evaluate("dashboard.state.projects[1]").split("/")[-1])
    card = board.locator(".starter").bounding_box()
    parts = [board.locator(sel).nth(k).bounding_box()
             for sel in (".starter .pick", ".starter .picks > span", ".starter button[type=submit]")
             for k in range(board.locator(sel).count())]
    assert len(parts) == 5
    for b in parts:  # each one whole, inside the card
        assert card["x"] <= b["x"] and b["x"] + b["width"] <= card["x"] + card["width"] + 0.5, (b, card)
    for i, a in enumerate(parts):  # and none over another
        for b in parts[i + 1:]:
            apart = (a["x"] + a["width"] <= b["x"] + 0.5 or b["x"] + b["width"] <= a["x"] + 0.5
                     or a["y"] + a["height"] <= b["y"] + 0.5 or b["y"] + b["height"] <= a["y"] + 0.5)
            assert apart, (a, b)

    board.set_viewport_size({"width": 1280, "height": 700})  # on a desk they fit: one line, a long one cut, side by side
    pills = [board.locator(".starter .pick").nth(k).bounding_box() for k in range(4)]
    assert len({b["y"] for b in pills}) == 1 and pills[1]["width"] <= 260
    assert all(abs(b["x"] - (a["x"] + a["width"]) - 6) < 1 for a, b in zip(pills, pills[1:]))
