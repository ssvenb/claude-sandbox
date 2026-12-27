"""Acceptance: how the web UI links a session's demo, and that the link opens it (REQUIREMENTS.md › Web UI › Demo servers behind sign-in: WEB-330, WEB-331, WEB-332; › Plugins › dev-server: DEV-60),
in real browsers, on the dashboard of web/tests/e2e/conftest.py (`board`): its session's demo is listed as the dev-server plugin lists it, and a server on this machine stands in its container's
place (acceptance/demos.py). The web UI is opened on loopback, behind a sign-in proxy's name, off loopback without a login, and behind a proxy of the user's own.

What part 4.4 rests on (ARCHITECTURE.md, "To be shown first", step 1), a name under `localhost` leading a browser to this machine with no entry anywhere, is shown in Chromium, Firefox and
WebKit as Playwright has them; so is the demo's link itself. Everything else is Chromium's, whose names the tests lead where they want them."""
import errno
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time

import pytest
import support.browser as ui
from support.harness import load
from support.poll import write_whole

from acceptance import demos
from acceptance.services import until

sync_api = pytest.importorskip("playwright.sync_api")
conftest = load("web/tests/e2e/acceptance/conftest.py")
ENGINES = ["chromium", "firefox", "webkit"]
TAG = ui.HEADING  # where the branch's demo tag is, on the dashboard
BUTTON = "header"  # where the demo's button is, in the session's chat
PULL = "/pr/3"  # how the link of the run's own pull request ends, which `board`'s source lists: it is in both places too, before the demo's
WITHIN = 60  # seconds an effect is waited for: no requirement's limit
ECHO = """() => new Promise((said, failed) => {
  const ws = new WebSocket(`${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/`);
  ws.onopen = () => ws.send('hello');
  ws.onmessage = e => { said(e.data); ws.close(); };
  ws.onerror = () => said('the WebSocket failed');
})"""


@pytest.fixture
def browser(request):
    """Chromium, or the engine a test is parametrized with. One that is not installed skips the test on a developer's machine; CI installs all three (tests.yml)."""
    name = getattr(request, "param", "chromium")
    with sync_api.sync_playwright() as p:
        try:
            b = getattr(p, name).launch()
        except sync_api.Error as e:
            assert not os.environ.get("CI"), f"{name} does not start: {e}"
            pytest.skip(f"no {name}: `python -m playwright install --with-deps {name}`")
        yield b
        b.close()


@pytest.fixture
def demo():
    one = demos.Demo()
    yield one
    one.close()


@pytest.fixture
def running(board, web, demo):
    """The board with a session of its run, whose demo is `demo`, opened at a server that knows the demo's container by its name, as the web UI's container does (demos.names); the board's own, whose environment is not a test's to say, knows it not."""
    board.resume()
    board.publish(demos.items(demos.listed(ui.RUN, demo.port), ui.RUN))
    board.base = f"http://127.0.0.1:{web('--port', 0).port}"
    board.goto(board.base)
    board.wait_for_selector(".window")
    return board


class Front(threading.Thread):
    """A TLS proxy in front of `port`, at `.port` of 127.0.0.1: it passes each connection on as it is, Host and all."""

    def __init__(self, port, folder):
        super().__init__(daemon=True)
        folder.mkdir()
        _, cert, key = conftest._tls(folder)
        self.tls, self.to, self.server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER), port, socket.create_server(("127.0.0.1", 0))
        self.tls.load_cert_chain(cert, key)
        self.port = self.server.getsockname()[1]
        self.start()

    def run(self):
        while True:
            try:
                c, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._one, args=(c,), daemon=True).start()

    def _one(self, c):
        try:
            with self.tls.wrap_socket(c, server_side=True) as inner, socket.create_connection(("127.0.0.1", self.to)) as up:
                back = threading.Thread(target=self._pass, args=(up, inner), daemon=True)
                back.start()
                self._pass(inner, up)
                back.join()
        except OSError:
            pass  # a browser that hung up

    @staticmethod
    def _pass(a, b):
        try:
            while data := a.recv(1 << 16):
                b.sendall(data)
        except OSError:
            pass
        try:
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def close(self):
        self.server.close()


@pytest.fixture
def web(board, tmp_path):
    """`web(*args, **env)`: another web UI server of the board's machine, started with these arguments: `.port`, `.pid`; `web.front(port)` a TLS proxy before it; `web.opened(url, rules)` the
    dashboard opened at `url` by a Chromium that is led to the addresses of `rules`, as --host-resolver-rules has them: its page."""
    procs, fronts, browsers = [], [], []

    def start(*args, **env):
        its = {k: v for k, v in os.environ.items() if not k.startswith(("SANDBOX_", "XDG_"))}
        its.update(HOME=str(tmp_path), PATH=f"{tmp_path}/bin:/usr/bin:/bin", CLAUDE_SANDBOX_BROKER="", **{**demos.names({ui.RUN: demos.ADDRESS}), **env})
        proc = subprocess.Popen([sys.executable, board.web_json.parent / "drivers/web/main.py", *map(str, args)], stdout=subprocess.PIPE, text=True, env=its)
        procs.append(proc)
        line = proc.stdout.readline()
        assert line.startswith("Sandboxes: http://"), f"the server did not start: {line}"
        proc.port = int(line.split()[1].rsplit(":", 1)[1])
        return proc

    def front(port):
        fronts.append(Front(port, tmp_path / f"tls-{len(fronts)}"))
        return fronts[-1].port

    def opened(url, *rules):
        browsers.append(board.context.browser.browser_type.launch(args=[f"--host-resolver-rules={', '.join(rules)}"] if rules else []))
        page = browsers[-1].new_context(ignore_https_errors=True).new_page()
        page.goto(url)
        return page
    start.front, start.opened = front, opened
    yield start
    for b in browsers:
        b.close()
    for f in fronts:
        f.close()
    for proc in procs:
        proc.terminate()
        proc.wait(20)
        proc.stdout.close()


CHIPS = "where => [...document.querySelectorAll(`${where} a.chip`)].map(a => [a.textContent, a.href, a.getAttribute('href')])"


def linked(page, where: str) -> tuple[str, str]:
    """Where the demo's link in `where` leads, and its `href` as it is written, once the run's pull request is there too. The page shows the demo first and asks for the pull requests then, which take their places before it: the very element that was the demo's link becomes a pull
    request's. So nothing is read, or clicked, before they are there; and what is there is read in one step, not an element found first and asked then."""
    end = time.monotonic() + WITHIN
    while True:
        chips = page.evaluate(CHIPS, where)
        demos_ = [(href, written) for text, href, written in chips if "demo" in text.lower()]
        if len(demos_) == 1 and any(href.endswith(PULL) for _, href, _ in chips):
            return demos_[0]
        assert time.monotonic() < end, f"DEV-60: at {page.url} there is not one link to the demo beside the run's pull request: {chips}"
        page.wait_for_timeout(100)


def links(page, wanted: str, where: str = TAG) -> None:
    """The demo's link is `wanted`, once the page has it: what the server knows of a demo comes with the page's next look."""
    end = time.monotonic() + 30  # a page that asks every 3 s
    while (found := linked(page, where)[0]) != wanted and time.monotonic() < end:
        page.wait_for_timeout(200)
    assert found == wanted, f"WEB-332: opened at {page.url}, the web UI links the demo at {found}, not {wanted}"


# What a page's own server knows, as it says to the page: each of its sessions, with what it shows of it.
KNOWS = """() => fetch('/api/state').then(r => r.json()).then(s => s.sessions.map(o => ({id: o.id, run_id: o.run_id, exit: o.exit, lost: o.lost, items: o.items})))"""


def instead(page, tab) -> str:
    """What the tab has in the demo's place: the server's answer (502 "no live session's demo has port …": it lost the demo since it showed the link; 502 with a connection's error: it did not reach the demo; 403: its guard refused the name), what it
    answers a moment later, and what it says of its sessions."""
    first = tab.inner_text("body")[:400]
    try:
        again = tab.reload()
        then = f"{again.status if again else None} {tab.inner_text('body')[:400]}"
        return f"{first!r}; asked again: {then!r}; the server's sessions: {json.dumps(page.evaluate(KNOWS))[:1500]}"
    except sync_api.Error as e:
        return f"{first!r}; asked again: {e}"


def opens(page, demo, host: str, where: str = TAG):
    """A click on the demo's link opens the demo, asked for by `host`, and a WebSocket of that page's reaches it."""
    link, written = linked(page, where)
    tab = ui.opens_tab(page, lambda: page.click(f"{where} a.chip[href='{written}']"))
    assert tab.url == link, f"WEB-332: a click on the demo's link, {link}, opened {tab.url}: {instead(page, tab)}"
    got = demos.demos_answer(tab.content()) or {}
    assert (got.get("says"), got.get("host")) == (demo.says, host), f"WEB-332: at {tab.url}, which the demo's link opened, there answers {(got.get('says'), got.get('host'))}, not the demo, {(demo.says, host)}: {instead(page, tab)}"
    assert tab.evaluate(ECHO) == f"{demo.says}: hello"
    return tab


# --- To be shown first: a name under localhost -------------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("browser", ENGINES, indirect=True)
def test_WEB_330_WEB_332_a_name_under_localhost_leads_the_browser_to_this_machine(browser):
    """What WEB-330 and WEB-332 rest on (ARCHITECTURE.md, "To be shown first"): http://<RUN_ID>-<port>.localhost:<port>/ leads each browser to 127.0.0.1 with no entry in /etc/hosts or a DNS
    server: the page and a WebSocket of its own. No code of the sandbox's is in it: a server that listens on 127.0.0.1 alone answers."""
    one = demos.Demo(address="127.0.0.1")
    try:
        page = browser.new_context().new_page()
        host = f"0a1b2c-3000.localhost:{one.port}"
        page.goto(f"http://{host}/")
        assert demos.demos_answer(page.content())["host"] == host
        assert page.evaluate(ECHO) == f"{one.says}: hello"
    finally:
        one.close()


# --- WEB-332: the link, by where the page was opened ---------------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("browser", ENGINES, indirect=True)
def test_WEB_332_WEB_330_DEV_60_opened_on_loopback_the_demo_is_a_name_under_localhost_that_opens_it(running, demo):
    """WEB-332, WEB-330, DEV-60, WEB-230: opened at 127.0.0.1, the dashboard's demo tag and the button in the session's chat link the demo at http://<RUN_ID>-<port>.localhost:<the page's
    port>/, and a click opens the demo there, its WebSocket among it."""
    port = running.base.rsplit(":", 1)[1]
    host = f"{ui.RUN}-{demo.port}.localhost:{port}"
    links(running, f"http://{host}/")
    opens(running, demo, host).close()
    chat = ui.opens_tab(running, lambda: running.click(".window .open"))
    links(chat, f"http://{host}/", BUTTON)
    opens(chat, demo, host, BUTTON)


# Marks the demo's link; and, of the link that was marked, whether the page has it still and where it leads. Each in one step.
MARKS = """where => { const [a] = [...document.querySelectorAll(`${where} a.chip`)].filter(a => /demo/i.test(a.textContent)); window.marked = a; return a.href; }"""
MARKED = """where => ({there: window.marked.isConnected, href: window.marked.href, others: [...document.querySelectorAll(`${where} a.chip`)].map(a => a.href)})"""
LATER = "/pr/9"


def test_WEB_332_WEB_230_the_demos_link_stays_the_demos_as_other_links_come_before_it(running):
    """WEB-332, WEB-230: another pull request of the run's branch comes while the dashboard and the session's chat are open, and has its place before the demo's: the link that was the demo's before is the demo's still, not the pull request's, so that a click that was aimed at it as the page changed opens the demo."""
    chat = ui.opens_tab(running, lambda: running.click(".window .open"))
    pages = {"the dashboard": (running, TAG), "the chat": (chat, BUTTON)}
    was = {}
    for name, (page, where) in pages.items():
        linked(page, where)  # beside the pull request there is
        was[name] = page.evaluate(MARKS, where)
    said = json.loads(running.web_json.read_text())
    [first] = [i for i in said["run_items"] if i["url"].endswith(PULL)]
    said["run_items"].insert(0, {**first, "ref": "#9", "title": "More work", "url": first["url"].removesuffix(PULL) + LATER})
    write_whole(running.web_json, json.dumps(said))  # the stand-in source is read every second
    for name, (page, where) in pages.items():
        end = time.monotonic() + WITHIN
        now = page.evaluate(MARKED, where)
        while not any(href.endswith(LATER) for href in now["others"]):
            assert time.monotonic() < end, f"the check itself: {name} does not show the new pull request: {now}"
            page.wait_for_timeout(100)
            now = page.evaluate(MARKED, where)
        hrefs = now["others"]
        assert next(i for i, href in enumerate(hrefs) if href.endswith(LATER)) < hrefs.index(was[name]), f"the check itself: on {name} the new one does not come before the demo's: {hrefs}"
        assert now["there"] and now["href"] == was[name], f"WEB-332: on {name} the link that was the demo's, {was[name]}, is now {now}"


def test_WEB_332_opened_as_localhost_or_at_the_ipv6_loopback_address_it_is_the_same_name(running, demo, web):
    """WEB-332: a page opened as localhost, or on [::1] where the server listens there, links the demo by the same name under localhost, at the page's port."""
    port = int(running.base.rsplit(":", 1)[1])
    links(web.opened(f"http://localhost:{port}/"), f"http://{ui.RUN}-{demo.port}.localhost:{port}/")
    try:
        socket.create_server(("::1", 0), family=socket.AF_INET6).close()
    except OSError:
        return  # this machine has no IPv6 loopback
    port = web("--port", 0, "--bind", "::1").port
    links(web.opened(f"http://[::1]:{port}/"), f"http://{ui.RUN}-{demo.port}.localhost:{port}/")


def test_WEB_332_WEB_20_opened_behind_the_sign_in_the_demo_is_a_subdomain_of_its_host(running, demo, web):
    """WEB-332, WEB-20: behind the sign-in (the server as it runs there, a TLS proxy before it), opened at https://<host>/, the demo is linked at https://<RUN_ID>-<port>.<host>/, and opens there."""
    front = web.front(web("--port", 0, "--allow-host", "box.example.com", SANDBOX_WEB_SUBDOMAINS="1").port)
    page = web.opened("https://box.example.com/", f"MAP box.example.com:443 127.0.0.1:{front}", f"MAP *.box.example.com:443 127.0.0.1:{front}")
    host = f"{ui.RUN}-{demo.port}.box.example.com"
    links(page, f"https://{host}/")
    opens(page, demo, host)


def test_WEB_332_WEB_331_opened_off_loopback_the_demo_is_at_its_own_port_of_the_pages_host(running, demo, web):
    """WEB-332, WEB-331: where the server listens off loopback without a login, the demo is linked at the port the server opened for it, on the host name the page was opened by (an address, a name
    of the user's), and opens there; a page of the same server's opened as localhost links the name under localhost."""
    address = demos.own_address()
    if address is None:
        pytest.skip("this machine has no IPv4 address off loopback")
    server = web("--port", 0, "--bind", "0.0.0.0", "--insecure-no-login", "--allow-host", "box.test")
    its_own = {("0.0.0.0", server.port)}
    assert until(lambda: demos.listening(server.pid) - its_own, WITHIN), "WEB-331: the server listens on no port for the live demo"
    [(_, port)] = demos.listening(server.pid) - its_own
    assert 17840 <= port <= 17871, f"WEB-331: at {port}, which the stack does not publish"
    for name in (address, "box.test"):
        page = web.opened(f"http://{name}:{server.port}/", "MAP box.test 127.0.0.1")
        links(page, f"http://{name}:{port}/")
        opens(page, demo, f"{name}:{port}")
    links(web.opened(f"http://localhost:{server.port}/"), f"http://{ui.RUN}-{demo.port}.localhost:{server.port}/")


@pytest.mark.parametrize("scheme, at", [("http", ""), ("https", ":8443")])
def test_WEB_332_WEB_330_opened_by_a_name_of_the_users_own_proxy_the_demo_is_a_name_before_it(running, demo, web, scheme, at):
    """WEB-332, WEB-330: the server on loopback alone, opened by a name of --allow-host (WEB-05) through a proxy of the user's own: the demo is linked at <RUN_ID>-<port>. before the host name and
    port the page was opened at, with its scheme, and opens there."""
    port = web("--port", 0, "--allow-host", "box.test").port
    port, there = (port, 80) if scheme == "http" else (web.front(port), 8443)
    page = web.opened(f"{scheme}://box.test{at}/", f"MAP box.test:{there} 127.0.0.1:{port}", f"MAP *.box.test:{there} 127.0.0.1:{port}")
    host = f"{ui.RUN}-{demo.port}.box.test{at}"
    links(page, f"{scheme}://{host}/")
    opens(page, demo, host)


# --- WEB-331: no port to be had -------------------------------------------------------------------------------------------------------------------------------------------------

SHOWN = """scope => {
  const found = [...document.querySelectorAll(scope)].filter(e => /demo/i.test([e.textContent, e.title, e.getAttribute('aria-label')].join(' ')));
  return {said: found.map(e => [e.textContent, e.title, e.getAttribute('aria-label'), e.getAttribute('aria-description')].join(' ')).join(' '),
          links: found.flatMap(e => [e.closest('a[href]'), ...e.querySelectorAll('a[href]')]).filter(a => a && /demo/i.test(a.textContent)).map(a => a.href)};
}"""


def test_WEB_331_where_none_of_the_32_ports_is_free_the_demos_link_is_shown_as_unavailable_with_why(running, web):
    """WEB-331: the server listens off loopback without a login, and each of the ports 17840 to 17871 is taken by another program (in the server's process alone: demos.taken): on the dashboard and in the session's chat the demo's link is there, said to be unavailable, with
    why (that there is no port for it, or what the system answered), and it leads nowhere; the server listens at no other port, which nobody would reach."""
    if demos.own_address() is None:
        pytest.skip("this machine has no IPv4 address off loopback")
    with socket.create_server(("0.0.0.0", 0)) as s:
        port = s.getsockname()[1]
    server = web("--port", port, "--bind", "0.0.0.0", "--insecure-no-login", "--allow-host", "box.test", **demos.taken(range(17840, 17872), demos.names({ui.RUN: demos.ADDRESS})))
    page = web.opened(f"http://box.test:{server.port}/", "MAP box.test 127.0.0.1")
    for where, scope in (("the dashboard", f"{ui.HEADING} *"), ("the chat", "header *")):
        if where == "the chat":
            page = ui.opens_tab(page, lambda: page.click(".window .open"))  # noqa: B023
        end = time.monotonic() + 30
        # Until the server has tried, the page may show the demo as it does before
        while (not re.search("unavailable", (shown := page.evaluate(SHOWN, scope))["said"], re.I) or shown["links"]) and time.monotonic() < end:
            page.wait_for_timeout(200)
        assert "unavailable" in shown["said"].lower() and not shown["links"], f"WEB-331: {where} does not show the demo's link as unavailable: {shown}"
        assert re.search(r"\bports?\b", shown["said"]) or os.strerror(errno.EADDRINUSE) in shown["said"], f"WEB-331: {where} does not say why: {shown['said']}"
    assert demos.listening(server.pid) == {("0.0.0.0", port)}
