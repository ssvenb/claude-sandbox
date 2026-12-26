"""A plugin's page loads nothing from another address, whatever the session's agent put in it
(SEC-84, SEC-85): the mermaid plugin's diagram page, drawing a state diagram whose styles name an
address in ways a filter of `url(` misses (a CSS escape, image-set). The server at that address,
one of the test's own, must hear nothing. In a real browser, on the dashboard of
web/tests/e2e/conftest.py (`board`), its stand-in taught to run a tool whose output is what
show-mermaid printed."""
import http.server
import json
import subprocess
import threading
import time
import urllib.request

import pytest
from support.browser import opens_tab
from support.harness import REPO
from support.poll import write_whole

TURN = '''    elif text.startswith("diagram"):
        emit(type="tool", id=f"m{n}", name="Bash", input={"command": "show-mermaid"})
        emit(type="result", id=f"m{n}", output=(HERE / "shown.txt").read_text(), error=False)
        say(f"a{n}", "Shown.")
'''


@pytest.fixture
def elsewhere():
    """A server at another address: the paths asked of it."""
    asked = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            asked.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", asked
    server.shutdown()


def test_a_diagram_page_loads_nothing_from_another_address_named_in_ways_a_url_filter_misses(board, elsewhere):
    url, asked = elsewhere
    diagram = (f"stateDiagram-v2\n  classDef x mask-image:\\75 rl({url}/escaped)\n"
               f"  classDef y background-image:image-set(\"{url}/image-set\" 1x)\n"
               f"  style B fill:\\75 rl({url}/style)\n  A:::x --> B\n  B:::y --> C\n")
    shown = subprocess.run([str(REPO / "plugins/mermaid/bin/show-mermaid"), "--title", "Styled"], input=diagram,
                           capture_output=True, text=True, check=True).stdout
    stub = board.web_json.parent / "src/interfaces/driver/host/__main__.py"
    code = stub.read_text()
    anchor = '    elif "ask" in text:\n'
    started = 'PLUGINS = ["git-workspace", "vs-code"]'  # what its run starts with: only that gets a button (WEB-306)
    assert anchor in code and started in code
    stub.write_text(code.replace(anchor, TURN + anchor, 1).replace(started, started[:-1] + ', "mermaid"]', 1))
    (board.web_json.parent / "shown.txt").write_text(shown)
    said = json.loads(board.web_json.read_text())
    said["plugins"] = [*said["plugins"], "mermaid"]
    write_whole(board.web_json, json.dumps(said))
    s = board.resume()
    for _ in range(100):
        if any(x["id"] == s["id"] and "mermaid" in (x.get("plugins") or [])
               for x in json.load(urllib.request.urlopen(board.base + "/api/state"))["sessions"]):
            break
        time.sleep(0.1)
    tab = board.context.new_page()
    tab.goto(f"{board.base}/chat#{s['id']}")
    tab.wait_for_selector("header .state.idle")  # its agent is there: what follows is this turn's time alone
    tab.fill("#input", "diagram")
    tab.keyboard.press("Enter")
    button = tab.locator("header button[aria-label='Diagram']")
    button.wait_for(timeout=10_000)
    page = opens_tab(tab, lambda: button.click())
    page.wait_for_function("() => [...document.querySelectorAll('svg')].some(s => s.textContent.includes('C'))", timeout=10_000)
    page.reload()
    page.wait_for_function("() => [...document.querySelectorAll('svg')].some(s => s.textContent.includes('C'))", timeout=10_000)
    page.wait_for_timeout(1500)
    assert asked == [], f"the diagram's page loaded from another address: {asked}"
