"""Acceptance tests of REQUIREMENTS.md › Workspace mirror, the web UI server's part (MIR-07, MIR-09,
MIR-12, MIR-13), and of how it reaches a plugin's page server (SECURITY.md: SEC-114): a plugin's page commands (api.command), as its page asks for them, through the
server's HTTP API (GET /api/sessions/<id>/plugins/<plugin>/commands/<name>[?arg=…]).

The server runs on its own, as `ui` does, from a checkout of the test's own (SEC-28: plugin code
runs only from the checkout the server and the executors run from) with a plugin of the test's own ("pages") beside
the stand-in ones, its project entered (acceptance/entered.py); a session of project "proj" runs run 0a1b2c, open on the sandbox service with its executor (vscode_run.py: page commands
run under it, SBX-22), whose mirror is ~/.agent-workspaces/proj-20261112-0a1b2c, of which a command is told nothing. Each of the plugin's commands logs that it
ran."""
import http.client
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import pytest
from support.harness import REPO, load

from acceptance.checkout import stood_in
from acceptance.entered import served
from acceptance.services import POLL, SANDBOX, host_environment, needs_services, service_daemon, token
from support.poll import leave

vscode_run = load("drivers/web/tests/acceptance/vscode_run.py")

PLUGIN_PY = '''
def register(api):
    api.on_start(lambda run: run.workspace_mirror() and None)  # it has the run's mirror made (MIR-08)
    api.command("where", ["./where.sh"])
    api.command("echo", ["./echo.sh", "{arg}"])
    api.command("slow", ["./slow.sh"])
    api.command("nojson", ["./nojson.sh"])
    api.command("missing", ["./missing.sh"])
    api.command("who", ["./who.py"])
    api.server(["./who.py", "serve"])
'''

# SVC-67, SVC-32: the token it was handed, as a process a plugin starts is: in SANDBOX_SERVICE_TOKEN, or on
# a descriptor it inherits; and its own command line. As a page command, printed; as the plugin's server
# (`serve`), answered to each request that carries its secret (SEC-114), which it is handed on its standard input with the port it is to listen on, on a loopback
# address of its own, so that the port is no other test's; and of the request what it got, but the secret: how often the header came, and whether each time with it.
WHO = '''#!{python}
import base64, hashlib, json, os, re, socket, stat, sys
tokens = [os.environ["SANDBOX_SERVICE_TOKEN"]] if os.environ.get("SANDBOX_SERVICE_TOKEN") else []
for fd in range(3, 64):
    try:
        if stat.S_ISFIFO(os.fstat(fd).st_mode) or stat.S_ISREG(os.fstat(fd).st_mode):
            os.set_blocking(fd, False)
            said = os.read(fd, 4096).decode(errors="replace").strip()
            tokens += [said] if "@" in said else []
    except OSError:
        pass
said = json.dumps({{"tokens": tokens, "argv": open("/proc/self/cmdline").read().split(chr(0))}})
if sys.argv[1:] != ["serve"]:
    print(said)
    sys.exit()
job = json.loads(sys.stdin.read() or sys.exit("it was handed no port and no secret on its standard input"))
pid = os.getpid()
here = f"127.{{192 + (pid >> 16 & 31)}}.{{pid >> 8 & 255}}.{{pid & 255}}"
s = socket.create_server((here, job["port"]))
print(json.dumps({{"host": here, "port": job["port"]}}), flush=True)
while True:
    c, _ = s.accept()
    got = b""
    while b"\\r\\n\\r\\n" not in got and (more := c.recv(65536)):
        got += more
    head, _, body = got.partition(b"\\r\\n\\r\\n")
    first, *lines = head.decode("latin-1").split("\\r\\n")
    headers = [(k.strip().lower(), v.strip()) for k, _, v in (line.partition(":") for line in lines)]
    of = dict(headers)
    while len(body) < int(of.get("content-length", 0)):
        body += c.recv(65536)
    carried = [v == job["secret"] for k, v in headers if k == "x-claude-sandbox-page"]
    answer = json.dumps({{**json.loads(said), "request": first, "body": body.decode(), "carried": carried, "headers": sorted(k for k, _ in headers)}}).encode()
    with open("{log}.served", "a") as f:
        f.write(answer.decode() + "\\n")
    if True not in carried:
        c.sendall(b"HTTP/1.1 403 Forbidden\\r\\nConnection: close\\r\\nContent-Length: 0\\r\\n\\r\\n")
    elif of.get("upgrade", "").lower() == "websocket":
        accept = base64.b64encode(hashlib.sha1((of["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest())
        c.sendall(b"HTTP/1.1 101 Switching Protocols\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Accept: " + accept + b"\\r\\n\\r\\n" + b"\\x81\\x02{{}}")
        c.recv(1)
    else:
        c.sendall(b"HTTP/1.1 200 OK\\r\\nConnection: close\\r\\nContent-Length: " + str(len(answer)).encode() + b"\\r\\n\\r\\n" + answer)
    c.close()
'''

SCRIPTS = {
    "where.sh": 'echo "where $PWD" >> "{log}"\nprintf \'{{"cwd": "%s", "listed": "%s", "run": "%s"}}\\n\' "$PWD" "$(ls -A)" "$WEB_RUN_ID"\n',
    "echo.sh": 'echo "echo $*" >> "{log}"\npython3 -c \'import json, sys; print(json.dumps({{"argv": sys.argv[1:]}}))\' "$@"\n',
    "slow.sh": 'echo "slow" >> "{log}"\nsleep 25\necho \'{{"late": true}}\'\n',
    "nojson.sh": 'echo "nojson" >> "{log}"\necho "this is no JSON"\n',
}


@pytest.fixture
def pages(tmp_path, ui_dist):
    """The server, project "proj" with plugin "pages" enabled, and a session resuming run 0a1b2c:
    `pages.ask(name, arg=None, run="0a1b2c")` the page command's answer (status, JSON);
    `pages.log()` what the commands logged; `pages.mirror` the run's mirror."""
    needs_services()
    own = stood_in(tmp_path / "checkout").with_the_pages_driver()
    (own.root / "web").mkdir()
    (own.root / "web/dist").symlink_to(REPO / "web/dist")  # the pages, as ui_dist built them
    root = own.plugins
    log = tmp_path / "commands.log"
    (root / "pages").mkdir()
    (root / "pages/plugin.json").write_text(json.dumps({"title": "pages", "priority": 50}))
    (root / "pages/plugin.py").write_text(PLUGIN_PY)
    for name, body in SCRIPTS.items():
        (root / "pages" / name).write_text("#!/bin/sh\n" + body.format(log=log))
        (root / "pages" / name).chmod(0o755)
    (root / "pages/who.py").write_text(WHO.format(python=sys.executable, log=log))
    (root / "pages/who.py").chmod(0o755)
    listing = tmp_path / ".config/claude-sandbox/projects"  # what is entered (served)
    listing.mkdir(parents=True)
    (listing / "proj.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/proj.git",
                                                  "plugins": {"pages": {"enabled": True}}}))
    (tmp_path / ".config/claude-sandbox/groups").mkdir(parents=True)
    (tmp_path / ".config/claude-sandbox/groups/work.json").write_text(json.dumps({}))
    (tmp_path / ".config/claude-sandbox/roles.json").write_text(json.dumps({"coder": {}}))
    (tmp_path / ".config/claude-sandbox/settings.json").write_text(json.dumps({"groups": ["work"]}))
    (tmp_path / "bin").mkdir()  # the Docker in whose containers its runs' processes and executors are (SBX-32)
    (tmp_path / "bin/docker").write_text(vscode_run.DOCKER)
    (tmp_path / "bin/docker").chmod(0o755)
    env = {"PATH": f"{tmp_path}/bin:{Path(sys.executable).parent}:/usr/bin:/bin", "SHELL": "/bin/sh", "HOME": str(tmp_path),
           "CLAUDE_SANDBOX_BROKER": "",
           "DOCKER_HOST": vscode_run.engine(tmp_path / "bin/docker")}
    host_environment(tmp_path, env)
    # The sandbox service's daemon (the session daemon) of this HOME, of the server's checkout, as its
    # unit has it answer (INST-142: no process of the sandbox starts one).
    sandbox = service_daemon(tmp_path, SANDBOX, env, root=own.root)
    # And its polling service's, which makes the project's catalog the page commands come from (POLL-01:
    # no client starts one), of the server's checkout, whose plugins it runs (SEC-28).
    polling = service_daemon(tmp_path, POLL, env, root=own.root)
    credentials = served(tmp_path, env, own.root)
    proc = subprocess.Popen([sys.executable, own.root / "drivers/web/main.py", "--port", "0"],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1].rstrip("/")

    def call(path, body=None, method=None, timeout=60, **headers):
        req = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json", **headers}, method=method)
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            return e

    running = {}

    def session(run):
        """The session of the run `run`, which runs, open on the sandbox service (SBX-22): run ffffff has no mirror here."""
        if run not in running:
            running[run] = vscode_run.Running(tmp_path, env, run_id=run, root=own.root, mirror=run != "ffffff",
                                              wait=lambda sid: vscode_run.listed(lambda path: json.load(call(path)), sid))
        return running[run].id

    class Pages:
        pass

    def ask(name, arg=None, run="0a1b2c", plugin="pages"):
        query = "" if arg is None else "?" + urllib.parse.urlencode({"arg": arg})
        got = call(f"/api/sessions/{session(run)}/plugins/{plugin}/commands/{name}{query}")
        return got.status, json.load(got)

    def ran():
        return log.read_text().splitlines() if log.exists() else []

    # The project's view lists the plugin's commands once the polling service has it.
    for _ in range(300):
        said = json.load(call("/api/projects/proj"))
        if "pages" in (said.get("plugins") or []):
            break
        time.sleep(0.1)
    Pages.ask, Pages.log, Pages.tmp = staticmethod(ask), staticmethod(ran), tmp_path
    Pages.mirror, Pages.running = tmp_path / ".agent-workspaces/proj-20261112-0a1b2c", running
    Pages.call, Pages.env, Pages.base = staticmethod(call), env, base
    yield Pages
    # The runs' records go, so that their sessions' delete tells no other service of them (SVC-36): none answers here, and each
    # would be waited for (SVC-08).
    for record in (tmp_path / ".local/state/claude-sandbox/runs").glob("*.json"):
        record.unlink()
    for s in json.load(call("/api/state"))["sessions"]:
        call(f"/api/sessions/{s['id']}", method="DELETE")
    proc.terminate()
    proc.wait(10)
    proc.stdout.close()
    if polling is not None:
        polling.stop()
    if credentials is not None:
        credentials.stop()
    if sandbox is not None:
        sandbox.stop()
    leave(env)


def test_MIR_07_a_page_command_runs_in_an_empty_directory_with_its_run_id_and_answers_its_json(pages):
    """MIR-07: run with WEB_RUN_ID the run's, its JSON the answer; its directory is empty and none of the mirror's, though the agent has something there."""
    pages.ask("where")  # its session runs, and its mirror is there
    (pages.mirror / "of-the-agent").write_text("planted")
    status, said = pages.ask("where")
    assert status == 200, said
    cwd = said["result"].pop("cwd")
    assert said["result"] == {"listed": "", "run": "0a1b2c"}, said
    assert not os.path.realpath(cwd).startswith(os.path.realpath(pages.mirror.parent)), f"MIR-07: it runs in {cwd}"


@pytest.mark.parametrize("arg", ["--diff", "a b; rm -rf /", "$(touch pwned)"])
def test_MIR_07_the_pages_argument_takes_the_place_of_the_last_arg_as_data(pages, arg):
    """MIR-07: the page's argument in place of a last `{arg}`, one argument, as it came."""
    status, said = pages.ask("echo", arg)
    assert status == 200, said
    assert said["result"] == {"argv": [arg]}, said
    assert not (pages.mirror / "pwned").exists()


def test_MIR_09_a_run_without_a_mirror_here_runs_no_page_command(pages):
    """MIR-09: run ffffff has no mirror on this machine: no command runs, the answer has no result."""
    status, said = pages.ask("where", run="ffffff")
    assert status == 200 and said["result"] is None, said
    assert pages.log() == []


@pytest.mark.parametrize("name, arg", [("undeclared", None), ("where", "x"), ("echo", None)],
                         ids=["not-declared", "arg-it-takes-none", "no-arg-it-takes-one"])
def test_MIR_13_a_command_not_declared_or_given_the_wrong_argument_runs_none(pages, name, arg):
    """MIR-13: a command the plugin did not declare, an argument for a command whose argv does not
    end in {arg}, or none for one that does: none runs, the answer has no result."""
    status, said = pages.ask(name, arg)
    assert status == 200 and said["result"] is None, said
    assert pages.log() == []


def test_MIR_13_a_command_of_another_plugin_runs_none(pages):
    """MIR-13: asked under a plugin that did not declare it (a-plugin), the pages' command runs not."""
    status, said = pages.ask("where", plugin="a-plugin")
    assert said.get("result") is None, said
    assert pages.log() == []


@pytest.mark.parametrize("name", ["missing", "nojson"], ids=["cannot-start", "prints-no-json"])
def test_MIR_12_a_command_that_cannot_start_or_prints_no_json_answers_no_result(pages, name):
    """MIR-12: answered with no result."""
    status, said = pages.ask(name)
    assert status == 200 and said["result"] is None, said


def test_MIR_12_a_command_running_longer_than_20_s_answers_no_result(pages):
    """MIR-12: the command sleeps 25 s: it is answered with no result, near 20 s."""
    pages.ask("where")  # its session runs: what that takes is none of the command's time
    started = time.monotonic()
    status, said = pages.ask("slow")
    took = time.monotonic() - started
    assert status == 200 and said["result"] is None, said
    assert 19 <= took < 24.5, f"answered after {took:.1f} s"
    assert "slow" in pages.log(), pages.log()


# --- SVC-67: the token of the plugin of the run ------------------------------------------------------------

@pytest.mark.parametrize("how", ["command", "server"])
def test_SVC_67_SVC_32_a_page_command_and_a_server_are_handed_the_token_of_their_plugin_of_the_run(pages, how):
    """SVC-67, SVC-45: run by the run's executor for a run whose session runs, a plugin's page command (api.command) and its server
    (api.server) have the token of plugin:pages@<run> (SVC-25, SVC-29: the run's id on the services); SVC-32:
    in SANDBOX_SERVICE_TOKEN or on a descriptor it inherits, never on its command line."""
    pages.ask("where")  # its session runs
    run = pages.running["0a1b2c"]
    if how == "command":
        status, said = pages.ask("who")
        said = said.get("result")
    else:
        got = pages.call("/plugins/pages/0a1b2c/")
        status, body = got.status, got.read()
        said = json.loads(body)
    assert status == 200 and said, (status, said)
    mine = token(pages.tmp, f"plugin:pages@{run.service_run}")
    assert said["tokens"] == [mine], f"SVC-67: the tokens the {how} was handed: {[t.rsplit('.', 1)[0] for t in said['tokens']]}"
    assert mine not in " ".join(said["argv"]), "SVC-32: the token is on the command line"


# --- SEC-114: a page server's secret -----------------------------------------------------------------------

PAGE = "X-Claude-Sandbox-Page"
SENT = {"none": [], "one of its own": [(PAGE, "forged")], "written otherwise": [(PAGE.lower(), "forged")], "two": [(PAGE, "forged"), (PAGE.upper(), "forged too")], "an empty one": [(PAGE, "")]}


def asked(pages, method: str, path: str, headers, body=None):
    """A request as a browser sends it, a header as often as it is in `headers`: (status, headers, body)."""
    c = http.client.HTTPConnection(pages.base.removeprefix("http://"), timeout=60)
    try:
        c.putrequest(method, path)
        for name, value in [*headers, *([("Content-Length", str(len(body)))] if body is not None else [])]:
            c.putheader(name, value)
        c.endheaders(body)
        r = c.getresponse()
        return r.status, str(r.headers), r.read().decode()
    finally:
        c.close()


@pytest.mark.parametrize("sent", SENT.values(), ids=SENT)
def test_SEC_114_each_request_the_web_ui_server_relays_carries_the_secret_and_none_the_browser_sent(pages, sent):
    """SEC-114: a GET, a POST with its body and a WebSocket for the plugin's page server reach it with its secret in the header X-Claude-Sandbox-Page, once, whatever a browser sent in that header, which is taken
    out; all else of the request comes as it was sent."""
    from websockets.sync.client import connect
    pages.ask("where")  # its session runs
    at = "/plugins/pages/0a1b2c/deep/page?q=1"
    for method, body in (("GET", None), ("POST", b"what the page says")):
        status, _, said = asked(pages, method, at, [("X-Of-The-Page", "kept"), *sent], body)
        assert status == 200, f"SEC-114: {method}: {status} {said[:500]}"
        got = json.loads(said)
        assert got["carried"] == [True], f"SEC-114: {method}: the header came {len(got['carried'])} times, with the secret: {got['carried']}"
        assert got["request"].startswith(f"{method} {at} ") and got["body"] == (body or b"").decode() and "x-of-the-page" in got["headers"], got
    with connect(f"ws{pages.base.removeprefix('http')}{at}", origin=pages.base, additional_headers=sent, open_timeout=60) as ws:
        assert ws.recv(timeout=60) == "{}"
    last = json.loads(Path(f"{pages.tmp}/commands.log.served").read_text().splitlines()[-1])
    assert "upgrade" in last["headers"] and last["carried"] == [True], f"SEC-114: the WebSocket: {last['carried']}"


def test_SEC_114_the_secret_never_comes_to_the_page(pages):
    """SEC-114: neither in what a page server's answer brings, its headers among them, nor in what the web UI server says of the session and its project, nor in its answer where the page server is gone."""
    pages.ask("where")  # its session runs
    status, headers, said = asked(pages, "GET", "/plugins/pages/0a1b2c/", [])
    assert status == 200, f"{status} {said[:500]}"
    where = vscode_run.reached_at(pages.running["0a1b2c"], "pages")
    seen = {"its page": headers + said}
    for path in ("/api/state", "/api/projects", "/api/projects/proj", f"/api/sessions/{pages.running['0a1b2c'].id}"):
        seen[path] = "".join(map(str, asked(pages, "GET", path, [])))
    pages.running["0a1b2c"].stop()
    status, headers, said = asked(pages, "GET", "/plugins/pages/0a1b2c/", [])
    assert status == 502, f"{status}"
    seen["its answer once the run is over"] = headers + said
    assert not [what for what, text in seen.items() if where["secret"] in text], "SEC-114: the secret came to the page"
