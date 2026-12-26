"""Acceptance: REQUIREMENTS.md › Plugins › mermaid, the web UI's part (MMD-08..MMD-14), a plugin's page
part given the session's tool calls (WEB-282) and its page in a tab of its own (WEB-283, WEB-284), and
SECURITY.md › Plugins › mermaid (SEC-83, SEC-84) and the pages' own dependencies (SEC-85). In a real
browser: the dashboard of web/tests/e2e/conftest.py (`board`), its project proj with the mermaid plugin
enabled (what the stand-in polling job says of it), and its stand-in run.sh taught one more turn here:
a prompt "diagram <key>…" runs, for each key in turn, a tool whose output is what the mermaid plugin's
own show-mermaid printed for that diagram (MMD-03), as an agent running it would see it come back.

A diagram reaches the page only through the session's conversation, as it does in a run."""
import json
import re
import subprocess
import time
import urllib.request

import pytest
from support.browser import opens_tab
from support.harness import REPO
from support.poll import write_whole

FLOW = "graph LR\n  Alpha --> Beta\n"
NEWER = "graph TD\n  Gamma --> Delta\n"

# The stand-in's extra turn: "diagram one two" runs a tool per key, each answering the output kept in
# tools.json beside it ({key: [tool name, output]}); the agent it says it is, from agent.txt beside it.
TURN = '''    elif text.startswith("diagram"):
        shown = json.loads((HERE / "tools.json").read_text())
        for k, key in enumerate(text.split()[1:]):
            name, output = shown[key]
            emit(type="tool", id=f"m{n}{k}", name=name, input={"command": f"show-mermaid {key}.mmd"})
            emit(type="result", id=f"m{n}{k}", output=output, error=False)
        say(f"a{n}", "Shown.")
'''


def show_mermaid():
    found = sorted(p for p in (REPO / "plugins/mermaid").rglob("show-mermaid") if p.is_file()) \
        if (REPO / "plugins/mermaid").is_dir() else []
    assert found, "MMD-02: the mermaid plugin (plugins/mermaid) has no command show-mermaid"
    return found[0]


def printed(diagram, title=None):
    """What show-mermaid prints for `diagram` (its title `title`), as the agent's tool call gets it back."""
    done = subprocess.run([str(show_mermaid()), *(["--title", title] if title else [])], input=diagram,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, f"show-mermaid refused the test's diagram: {done.stderr}"
    return done.stdout


@pytest.fixture
def mm(board):
    """The board, its project with mermaid enabled and its run started with it, its stand-in taught the "diagram" turn.
    mm.tools(key=(name, diagram, title), …) says what each key's tool answers; mm.agent(name) which
    agent the stand-in says it is."""
    stub = board.web_json.parent / "src/interfaces/driver/host/__main__.py"
    code = stub.read_text()
    anchor = '    elif "ask" in text:\n'
    assert anchor in code and 'emit(type="hello", agent="claude"' in code, "the stand-in run.sh changed: teach it again"
    code = code.replace(anchor, TURN + anchor, 1)
    code = code.replace('emit(type="hello", agent="claude"',
                        'AGENT = (HERE / "agent.txt").read_text().strip() if (HERE / "agent.txt").exists() else "claude"\n'
                        'emit(type="hello", agent=AGENT', 1).replace('emit(type="ready", agent="claude"', 'emit(type="ready", agent=AGENT', 1)
    stub.write_text(code)
    said = json.loads(board.web_json.read_text())
    said["plugins"] = [*said["plugins"], "mermaid"]
    write_whole(board.web_json, json.dumps(said))
    tools = {}

    def set_tools(**keys):
        for key, (name, diagram, title) in keys.items():
            tools[key] = [name, printed(diagram, title) if diagram is not None else title]
        (board.web_json.parent / "tools.json").write_text(json.dumps(tools))
    board.tools = set_tools
    board.agent = lambda name: (board.web_json.parent / "agent.txt").write_text(name)
    run_started_with(board, ["token-auth", "git-workspace", "mermaid"])  # WEB-282, WEB-305: the run's plugins
    return board


def session_with_plugin(mm):
    """A session of RUN, once /api/state lists mermaid among its plugins (the project's view read)."""
    s = mm.resume()
    for _ in range(100):
        listed = json.load(urllib.request.urlopen(mm.base + "/api/state"))["sessions"]
        if any(x["id"] == s["id"] and "mermaid" in (x.get("plugins") or []) for x in listed):
            return s
        time.sleep(0.1)
    raise AssertionError("the session's project never listed the mermaid plugin")


def chat(mm, s, width=1400):
    tab = mm.context.new_page()
    tab.set_viewport_size({"width": width, "height": 800})
    tab.goto(f"{mm.base}/chat#{s['id']}")
    tab.wait_for_selector("#input")
    tab.wait_for_selector(".say:has-text('An earlier answer.')")
    return tab


def ask(tab, prompt):
    """`prompt` sent, and its turn done (one more turn ended in the chat)."""
    done = tab.locator(".turn").count()
    tab.fill("#input", prompt)
    tab.keyboard.press("Enter")
    tab.wait_for_function(f"document.querySelectorAll('.turn').length > {done}", timeout=15_000)


def diagram_button(tab):
    return tab.locator("header").get_by_role("button", name=re.compile("^Diagram$|Diagram", re.I))


def button_shown(tab):
    """MMD-09: the chat's header shows the Diagram button within 5 s of the turn that showed one."""
    from playwright.sync_api import TimeoutError as Late
    try:
        diagram_button(tab).first.wait_for(timeout=5000)
    except Late:
        raise AssertionError("MMD-09: the session's tool calls hold a diagram, and the chat's header has no Diagram button") from None


def drawn(page, label, timeout=60_000):
    """The diagram tab draws a node labelled `label` (in an SVG): within `timeout` where a requirement has one."""
    page.wait_for_function("l => [...document.querySelectorAll('svg')].some(s => s.textContent.includes(l))", arg=label,
                           timeout=timeout)


def titled(page, *parts, within=5):
    """Whether the tab's title comes to hold each of `parts`: it is set on its own, after what the page draws."""
    for _ in range(within * 10):
        if all(part in page.title() for part in parts):
            return True
        page.wait_for_timeout(100)
    return False


def open_diagram(tab):
    page = opens_tab(tab, lambda: diagram_button(tab).click())
    page.set_viewport_size({"width": 1200, "height": 800})
    return page


# --- MMD-09, MMD-08, WEB-282 -----------------------------------------------------------------------

@pytest.mark.parametrize("agent, tool", [("claude", "Bash"), ("copilot", "shell")])
def test_MMD_09_MMD_08_WEB_282_one_diagram_button_its_tooltip_the_newest_diagrams_title(mm, agent, tool):
    """MMD-09: no Diagram button while the session's tool calls hold no diagram; once they do, one, its
    tooltip the newest diagram's title. MMD-08, WEB-282: the newest is the last block in the
    conversation's order, whatever tool ran show-mermaid and whatever agent the session runs."""
    mm.agent(agent)
    mm.tools(one=(tool, FLOW, "First flow"), two=("Run", NEWER, "Second flow"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "change main")  # a turn of tools, none of them a diagram
    tab.wait_for_timeout(1000)
    assert diagram_button(tab).count() == 0, "a Diagram button without a diagram"
    ask(tab, "diagram one")
    button_shown(tab)
    assert diagram_button(tab).count() == 1
    assert "First flow" in (diagram_button(tab).get_attribute("title") or ""), diagram_button(tab).get_attribute("title")
    ask(tab, "diagram one two")
    tab.wait_for_function("() => [...document.querySelectorAll('header button')].some(b => (b.title || '').includes('Second flow'))",
                          timeout=5000)
    assert diagram_button(tab).count() == 1


# --- MMD-10, WEB-283, WEB-284 ----------------------------------------------------------------------

def test_MMD_10_WEB_283_WEB_284_the_button_opens_one_diagram_tab_per_session_drawn_and_titled(mm):
    """MMD-10, WEB-283: the Diagram button opens the mermaid plugin's page for the session
    (/page#<id>/mermaid/…) in a tab of its own, the newest diagram drawn, titled with the diagram's
    title and the session's, under a header naming the session's title and project. WEB-284: clicked
    again, no second tab."""
    mm.tools(one=("Bash", FLOW, "Request flow"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    title = tab.inner_text("header .who b").strip()
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    assert page.url.startswith(f"{mm.base}/page#{s['id']}/mermaid/"), page.url
    drawn(page, "Alpha")
    assert titled(page, "Request flow", title), (page.title(), title)
    head = " ".join(page.locator("header").all_inner_texts())
    assert title in head and "proj" in head, head
    count = len(mm.context.pages)
    diagram_button(tab).click()
    page.wait_for_timeout(1000)
    assert len(mm.context.pages) == count, "a second diagram tab of the session"


def test_MMD_10_a_diagram_without_a_title_is_titled_diagram(mm):
    """MMD-10: the newest diagram has no title: the tab is titled Diagram, and the session's title."""
    mm.tools(one=("Bash", FLOW, None))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    title = tab.inner_text("header .who b").strip()
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    drawn(page, "Alpha")
    assert titled(page, "Diagram", title), page.title()


# --- MMD-11 ----------------------------------------------------------------------------------------

def test_MMD_11_an_open_diagram_tab_shows_a_newer_diagram_within_3_s(mm):
    """MMD-11: the diagram's tab open, the agent shows a newer diagram: the tab draws it within 3 s
    of the turn showing it, without a click."""
    mm.tools(one=("Bash", FLOW, "One"), two=("Bash", NEWER, "Two"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    drawn(page, "Alpha")
    ask(tab, "diagram two")
    drawn(page, "Gamma", timeout=3500)


# --- MMD-12 ----------------------------------------------------------------------------------------

def test_MMD_12_the_diagram_is_drawn_in_the_pages_light_or_dark_theme(mm):
    """MMD-12: the diagram is drawn in the theme the pages show: the browser light, then dark (the
    switch on auto, WEB-98), the drawing's colours differ, and set to night (WEB-137) they are dark's."""
    mm.tools(one=("Bash", FLOW, "One"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    colours = """() => { const s = [...document.querySelectorAll('svg')].find(s => s.textContent.includes('Alpha'));
      const shape = s.querySelector('.node rect, .node polygon, .node circle, rect');
      const label = [...s.querySelectorAll('text, span, p, div')].find(e => e.textContent.trim() === 'Alpha');
      return [getComputedStyle(shape).fill, getComputedStyle(label).color, getComputedStyle(shape).stroke].join(' '); }"""

    def seen(scheme):
        page.emulate_media(color_scheme=scheme)
        page.reload()
        drawn(page, "Alpha")
        page.wait_for_timeout(300)
        return page.evaluate(colours)
    light, dark = seen("light"), seen("dark")
    assert light != dark, f"the same colours in light and dark: {light}"
    mm.click(".top .theme button[aria-label='Night']")  # the switch, on the dashboard: kept by the browser
    assert seen("light") == dark, "set to night, the diagram is not drawn in the dark theme"
    mm.click(".top .theme button[aria-label='Follow the browser']")


# --- MMD-13 ----------------------------------------------------------------------------------------

def test_MMD_13_a_diagram_mermaid_cannot_parse_shows_its_error_and_source_as_text(mm):
    """MMD-13: Mermaid cannot parse the diagram: the tab shows Mermaid's error message and the
    diagram's source as text, in place of a drawing."""
    broken = "graph LR\n  Alpha --> \n  ((( nope\n"
    mm.tools(one=("Bash", broken, "Broken"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    page.wait_for_function("() => document.body.innerText.includes('((( nope')", timeout=10_000)
    body = page.inner_text("body")
    assert "Alpha -->" in body and "((( nope" in body, body
    assert re.search(r"error|expecting", body, re.I), f"no error message of Mermaid's: {body}"


# --- MMD-14 ----------------------------------------------------------------------------------------

def test_MMD_14_a_diagram_tab_of_a_session_with_none_says_so_then_shows_one_within_3_s(mm):
    """MMD-14: the diagram's tab opened for a session whose tool calls hold no diagram (its address
    that of a session that has one, the session's id swapped) says it has shown no diagram yet; once
    one is shown, it is drawn within 3 s."""
    mm.tools(one=("Bash", FLOW, "One"), two=("Bash", NEWER, "Two"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    url = open_diagram(tab).url
    # A second session of the same run, which has shown none yet.
    other = mm.context.new_page()
    other.goto(mm.base)
    other.wait_for_selector(".starter textarea")
    other.fill(".starter textarea", "change main")
    fresh = opens_tab(other, lambda: other.click(".starter button[type=submit]"))
    fresh.wait_for_selector(".turn")
    sid = fresh.url.split("#", 1)[1]
    page = mm.context.new_page()
    page.goto(url.replace(f"#{s['id']}/", f"#{sid}/"))
    page.wait_for_function("() => /no diagram|not shown any|has shown none|nothing shown/i.test(document.body.innerText)",
                           timeout=10_000)
    ask(fresh, "diagram two")
    drawn(page, "Gamma", timeout=3500)


# --- SEC-83 ----------------------------------------------------------------------------------------

HOSTILE = """%%{init: {"securityLevel": "loose", "startOnLoad": true}}%%
graph LR
  A["<img src=x onerror=window.__pwned='img'><b>bold</b>"] --> B["<script>window.__pwned='script'</script>Beta"]
  C["<a href='https://example.org/out'>link</a>"] --> D[Delta]
  E[Echo] --> F[Foxtrot]
  click A call pwn()
  click B href "javascript:window.__pwned='href'"
  click D "https://example.org/d" _self
  click E pwn "a tooltip"
"""


def test_SEC_83_a_diagrams_html_script_click_handler_and_link_do_nothing(mm):
    """SEC-83: a diagram holding HTML (an img with onerror, a script), click handlers (call, a
    callback, a javascript: href) and links, its init directive asking for securityLevel loose: the
    diagram's tab runs none of it, shows its HTML as text, and follows none of its links when each
    node is clicked."""
    mm.tools(one=("Bash", HOSTILE, "Hostile"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    mm.context.add_init_script("window.pwn = () => { window.__pwned = 'callback'; };")
    page = open_diagram(tab)
    page.reload()
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    drawn(page, "Delta")
    url, count = page.url, len(mm.context.pages)
    for label in ("bold", "Beta", "link", "Delta", "Echo"):
        node = page.locator("svg").get_by_text(label, exact=False).first
        if node.count():
            node.click(force=True)
            page.wait_for_timeout(300)
    assert page.evaluate("window.__pwned") is None, f"the diagram ran code: {page.evaluate('window.__pwned')}"
    assert page.url == url and len(mm.context.pages) == count, f"a link of the diagram's was followed: {page.url}"
    assert not [r for r in requests if "example.org" in r], requests
    html = page.evaluate("[...document.querySelectorAll('svg')].map(s => s.innerHTML).join('')")
    assert not re.search(r"<(img|script|b|a)\b", html, re.I), "the diagram's HTML is drawn as HTML"
    text = page.evaluate("[...document.querySelectorAll('svg')].map(s => s.textContent).join(' ')")
    assert "<b>bold</b>" in text, f"the diagram's HTML is not shown as text: {text}"


# --- SEC-84, SEC-85 --------------------------------------------------------------------------------

FETCHING = """graph LR
  A["<img src='http://localhost:9/elsewhere.png'>"] --> B[fa:fa-car Beta]
  classDef far fill:url(http://localhost:9/fill.svg),stroke:#f00
  class B far
  style A fill:url(https://example.org/x.svg)
"""


def test_SEC_84_SEC_85_the_diagram_tab_loads_nothing_from_another_address(mm):
    """SEC-84: the diagram's tab loads nothing for the diagram from an address but the web UI server's,
    though the diagram names images elsewhere; SEC-85: Mermaid itself (the plugin's own dependency) is
    loaded from the server alone. Every request the tab makes is the server's (index.html's web font
    stylesheet, the pages' own and stood in for by the fixture, aside)."""
    mm.tools(one=("Bash", FETCHING, "Fetching"))
    s = session_with_plugin(mm)
    tab = chat(mm, s)
    ask(tab, "diagram one")
    button_shown(tab)
    page = open_diagram(tab)
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    page.reload()
    drawn(page, "Beta")
    page.wait_for_timeout(1500)
    elsewhere = [u for u in requests if not u.startswith(mm.base + "/") and not u.startswith(("data:", "blob:"))
                 and not u.startswith("https://fonts.googleapis.com/")]
    assert not elsewhere, f"the diagram's tab loaded from elsewhere: {elsewhere}"
    scripts = page.evaluate("[...document.scripts].map(s => s.src).filter(Boolean)")
    assert all(src.startswith(mm.base + "/") for src in scripts), scripts


# --- WEB-305, WEB-306, WEB-282, MMD-16: a session's plugins are its run's ---------------------------

def run_started_with(mm, plugins, role=""):
    """The session's run started with `plugins`: its environment on the sandbox service, where it is open
    (open_run, SVC-34: ENABLED_PLUGINS), and its boot line (🔌 Plugins: …) say so. One the fixture opened before is
    closed first: a run held open is not opened again (SVC-77)."""
    from acceptance.services import SANDBOX, close_run, open_run
    from support.browser import RUN
    home = mm.web_json.parent.parent
    env = {"ENABLED_PLUGINS": " ".join(plugins), "PROJECT": "proj", "PROJECT_GROUP": "work"}
    if role:
        env["ROLE"] = role
    close_run(home, RUN, SANDBOX[1])
    said = open_run(home, RUN, env, SANDBOX[1], agent="claude", plugins=[])
    assert "ok" in said, f"open_run: {said}"
    stub = mm.web_json.parent / "src/interfaces/driver/host/__main__.py"
    code = stub.read_text()
    found = re.search(r"['\"]🔌 Plugins: [^'\"]*['\"]", code)
    assert found, "the stand-in run.sh changed: teach it again"
    stub.write_text(code.replace(found[0], repr("🔌 Plugins: " + " ".join(plugins)), 1))
    if role:
        roles = home / ".config/claude-sandbox/roles.json"
        roles.write_text(json.dumps({role: {"groupSettings": {"work": {"plugins": {"mermaid": {"enabled": True}}}}}}))


def project_view(mm, plugins):
    """The project's view (resolved without a role) lists `plugins`."""
    said = json.loads(mm.web_json.read_text())
    said["plugins"] = plugins
    write_whole(mm.web_json, json.dumps(said))


def test_MMD_16_WEB_305_WEB_282_a_role_only_mermaid_run_gets_the_diagram_button(mm):
    """MMD-16, WEB-305, WEB-282: the project's view (no role) does not list mermaid; the session's run
    started with it, its role alone switching it on for the project group (roles.json), as its
    environment's ENABLED_PLUGINS and its boot line say. Once the agent shows a diagram, the chat's header
    shows the Diagram button: the plugin's page part got the session and its tool calls."""
    run_started_with(mm, ["token-auth", "git-workspace", "github", "vs-code", "mermaid"], role="requirements-engineer")
    project_view(mm, ["vs-code", "github", "git-workspace", "token-auth"])
    mm.tools(one=("Bash", FLOW, "Role flow"))
    s = mm.resume()
    tab = chat(mm, s)
    ask(tab, "diagram one")
    from playwright.sync_api import TimeoutError as Late
    try:
        diagram_button(tab).first.wait_for(timeout=5000)
    except Late:
        raise AssertionError("MMD-16/WEB-305: the run started with mermaid (its role alone switching it on), the "
                             "agent showed a diagram, and the chat's header has no Diagram button: the session's "
                             "plugins were taken from the project's view without a role") from None
    assert "Role flow" in (diagram_button(tab).get_attribute("title") or "")


def test_WEB_306_a_plugin_the_run_did_not_start_with_gets_no_session(mm):
    """WEB-306: the project's view lists mermaid, but the session's run did not start with it (its
    environment's ENABLED_PLUGINS and boot line leave it out): the agent's tool calls holding a diagram,
    the mermaid part gets no session, and the chat's header shows no Diagram button."""
    run_started_with(mm, ["token-auth", "git-workspace", "github", "vs-code"])
    project_view(mm, ["vs-code", "github", "git-workspace", "token-auth", "mermaid"])
    mm.tools(one=("Bash", FLOW, "Not the run's"))
    s = session_with_plugin(mm)  # the project's view lists mermaid
    tab = chat(mm, s)
    ask(tab, "diagram one")
    tab.wait_for_timeout(3000)
    assert diagram_button(tab).count() == 0, ("WEB-306: the run did not start with mermaid, yet its web part got "
                                              "the session (a Diagram button in the chat's header)")
