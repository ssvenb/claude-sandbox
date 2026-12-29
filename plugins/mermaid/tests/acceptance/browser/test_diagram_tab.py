"""Acceptance tests of REQUIREMENTS.md's MMD-17: where the diagram's tab shows the drawn diagram, in a real
browser (in CI: ../ci.json). The dashboard of tests/support/board.py (`board`) with the stand-in
plugins and agents and this plugin, its stand-in run started with the plugin and taught one more turn: the
prompt "diagram" runs a tool whose output is what the plugin's own show-mermaid printed (MMD-03).
Skipped without Playwright."""
import json
import re
import subprocess

import pytest
from support.board import _no_google_fonts, board as _board, browser  # noqa: F401
from support.browser import opens_tab
from support.harness import REPO
from support.poll import write_whole

from acceptance.checkout import handed_little
from acceptance.entered import keep_login, served

# Issue #545's: a subgraph's title is the topmost element, and it is taller than the window.
TALL = """flowchart TB
  subgraph outer["Outer subgraph"]
    subgraph inner["Nested subgraph"]
      hex{{"First line<br/>Second line<br/>Third line"}}
    end
  end
  hex --> n1["Node 1"]
""" + "".join(f'  n{n} --> n{n + 1}["Node {n + 1}"]\n' for n in range(1, 15))
SMALL = """flowchart TB
  subgraph outer["Outer subgraph"]
    first["Node 1"]
  end
  first --> last["Node 15"]
"""

TURN = '''    elif text.startswith("diagram"):
        emit(type="tool", id=f"m{n}", name="Run", input={"command": "show-mermaid flow.mmd"})
        emit(type="result", id=f"m{n}", output=(HERE / "shown.txt").read_text(), error=False)
        say(f"a{n}", "Shown.")
'''


@pytest.fixture
def board(_board, tmp_path):  # noqa: F811
    """support.board's, what it wrote entered; its stand-in run starts with the plugin and has the turn above."""
    root = _board.web_json.parent  # the server's checkout
    login = tmp_path / f".{_board.agent}/login.json"  # the agent is signed in: no page asks
    login.parent.mkdir(mode=0o700, exist_ok=True)
    login.write_text("{}")
    login.chmod(0o600)
    keep_login(tmp_path, _board.agent, "{}")
    handed_little(root)
    served(_board.project.parent, {}, root)
    stub = root / "src/interfaces/driver/host/__main__.py"
    code, anchor = stub.read_text(), '    elif "ask" in text:\n'
    assert anchor in code, "the stand-in run changed: teach it again"
    code, n = re.subn(r"^(PLUGINS = .*?)(  #.*)?$", r'\1 + ["mermaid"]\2', code.replace(anchor, TURN + anchor, 1), count=1, flags=re.M)
    assert n, "the stand-in run changed: teach it again"
    stub.write_text(code)
    said = json.loads(_board.web_json.read_text())
    write_whole(_board.web_json, json.dumps({**said, "plugins": [*said["plugins"], "mermaid"]}))
    yield _board
    _board.unroute_all(behavior="ignoreErrors")


def diagram_tab(board, diagram, width, height):
    """The diagram's tab of a session that has shown `diagram`, in a window of that size."""
    done = subprocess.run([str(REPO / "plugins/mermaid/bin/show-mermaid")], input=diagram, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    (board.web_json.parent / "shown.txt").write_text(done.stdout)
    chat = board.context.new_page()
    chat.goto(f"{board.base}/chat#{board.resume()['id']}")
    chat.wait_for_selector(".say:has-text('An earlier answer.')")
    chat.fill("#input", "diagram")
    chat.keyboard.press("Enter")
    button = chat.locator("header").get_by_role("button", name="Diagram")
    button.wait_for(timeout=15_000)
    tab = opens_tab(chat, button.click)
    tab.set_viewport_size({"width": width, "height": height})
    return tab


# What the diagram draws (its shapes and texts, no definition of a marker) from its topmost to its lowest, and
# the part of the window where it can be seen: below the header, within whatever clips it. Null until it is drawn
# (Mermaid measures what it draws in an <svg> of its own, right in the body, which it takes away again).
SEEN = """() => {
  const svg = [...document.querySelectorAll('svg')].find(s => s.textContent.includes('Node 15') && s.parentElement.parentElement !== document.body);
  if (!svg) return null;
  const drawn = [...svg.querySelectorAll('rect, polygon, path, circle, text')].filter(e => !e.closest('defs, marker'))
    .map(e => e.getBoundingClientRect()).filter(r => r.width && r.height);
  const room = {top: document.querySelector('header').getBoundingClientRect().bottom, bottom: innerHeight, left: 0, right: innerWidth};
  for (let e = svg; e && e !== document.body && e !== document.documentElement; e = e.parentElement) {
    if (getComputedStyle(e).overflowY === 'visible') continue;
    const r = e.getBoundingClientRect();
    room.top = Math.max(room.top, r.top); room.bottom = Math.min(room.bottom, r.bottom);
    room.left = Math.max(room.left, r.left); room.right = Math.min(room.right, r.right);
  }
  const title = [...svg.querySelectorAll('text')].find(t => t.textContent.includes('Outer'));
  return {room, title: title.getBoundingClientRect().top, top: Math.min(...drawn.map(r => r.top)), bottom: Math.max(...drawn.map(r => r.bottom)),
          left: Math.min(...drawn.map(r => r.left)), right: Math.max(...drawn.map(r => r.right))};
}"""
ROUNDED = 1  # px: what the browser rounds


def settled(tab):
    """SEEN once the diagram is drawn and nothing of it moves any more."""
    before = None
    for _ in range(300):
        seen = tab.evaluate(SEEN)
        if seen and seen == before:
            return seen
        before = seen
        tab.wait_for_timeout(200)
    raise AssertionError(f"the diagram's tab did not come to show the diagram: {before}")


def scrolled(tab, by):
    """The tab as the user sees it once the wheel has turned as far as it goes over the diagram, up (-1) or down (1)."""
    settled(tab)
    size = tab.viewport_size
    tab.mouse.move(size["width"] / 2, size["height"] * 0.7)
    tab.mouse.wheel(0, by * 100_000)
    tab.wait_for_timeout(300)  # the wheel's turn reaches the page after the call returns
    return settled(tab)


@pytest.mark.parametrize("width, height", [(1200, 800), (700, 420)], ids=["a desk's window", "a small window"])
def test_MMD_17_a_diagram_taller_than_the_tab_is_scrolled_from_its_topmost_element_to_its_lowest(board, width, height):
    """MMD-17 (issue #545): a diagram taller than the room below the header, a subgraph's title its topmost
    text. Scrolled to the top, the whole of its top lies below the header; scrolled down, its lowest element
    can be seen; at both its sides are within the window."""
    tab = diagram_tab(board, TALL, width, height)
    up = scrolled(tab, -1)
    assert up["bottom"] - up["top"] > up["room"]["bottom"] - up["room"]["top"], f"the test's diagram is not taller than the tab: {up}"
    cut = up["room"]["top"] - up["top"]
    assert cut <= ROUNDED, f"scrolled to the top, {cut:.0f} px of the diagram's top are out of reach: {up}"
    assert up["title"] >= up["room"]["top"] - ROUNDED, f"the topmost subgraph's title is cut off: {up}"
    down = scrolled(tab, 1)
    assert down["bottom"] <= down["room"]["bottom"] + ROUNDED, f"scrolled down, the diagram's lowest element is out of reach: {down}"
    for seen in (up, down):
        assert seen["left"] >= seen["room"]["left"] - ROUNDED and seen["right"] <= seen["room"]["right"] + ROUNDED, f"cut off at a side: {seen}"


def test_MMD_17_a_diagram_that_fits_is_shown_whole_below_the_header(board):
    """MMD-17: a diagram lower than the room below the header: every part of it is seen at once."""
    seen = settled(diagram_tab(board, SMALL, 1200, 800))
    room = seen["room"]
    assert seen["top"] >= room["top"] - ROUNDED and seen["bottom"] <= room["bottom"] + ROUNDED, seen
    assert seen["left"] >= room["left"] - ROUNDED and seen["right"] <= room["right"] + ROUNDED, seen
