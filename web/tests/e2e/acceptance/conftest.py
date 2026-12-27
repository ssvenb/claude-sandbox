"""Fixtures of the settings form's acceptance tests in a real browser: the web UI server (drivers/web, its
built pages) with a project group "work" of two projects, a role "coder", and a stand-in GitHub over
TLS that token-auth's `suggest` (github-app/permissions.py, unchanged) asks with the App's key.
Skipped without Playwright, as web/tests/e2e is."""
import datetime
import http.server
import ipaddress
import json
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import jwt as pyjwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from support.harness import REPO
from support.poll import leave

from acceptance.services import POLL, SANDBOX, host_environment, needs_services, own_block, service_daemon  # noqa: F401

sync_api = pytest.importorskip("playwright.sync_api")


@pytest.fixture(autouse=True)
def _ports_of_its_own(own_block):  # noqa: F811  the fixture, by name
    """Each test's machine has a block of ports of its own, before any other fixture starts a service: on one the
    tests share, a run's executor that outlives its test would come to the next test's services (JOB-05). What a
    test leaves running with its block ends with it."""


@pytest.fixture(autouse=True)
def _a_login_of_claudes(tmp_path):
    """Each test's home has a login of claude's, as a user's has who signed in: without one the dashboard, which finds claude signed out (AGS-17), asks on every page whether to sign in (WEB-48). There being no image of the agent's on
    that machine, the check cannot tell whether it is good, and the dashboard asks nothing (SBX-59, WEB-250). A test about the sign-in plays its container (acceptance/sign_ins.py)."""
    (tmp_path / ".claude").mkdir(mode=0o700, exist_ok=True)
    (tmp_path / ".claude/.credentials.json").write_text('{"claudeAiOauth": {"accessToken": "t"}}')
    (tmp_path / ".claude/.credentials.json").chmod(0o600)


@pytest.fixture
def board(board):
    """web/tests/e2e/conftest.py's. The page asks for /api/state every 3 s to its end: an answer a test's route is still making up as
    the browser goes would be an error of the test's teardown."""
    yield board
    board.unroute_all(behavior="ignoreErrors")


ACCEPTED = {  # what the App's installation on each repo of the group has accepted
    "acme/widgets": {"contents": "write", "pull_requests": "write", "issues": "write", "checks": "read",
                     "statuses": "read", "pages": "write", "metadata": "read"},
    "other/thing": {"contents": "write", "pull_requests": "write", "metadata": "read"},
}


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _tls(directory):
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, key = _key(), _key()
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "stand-in GitHub CA")])
    ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
          .serial_number(x509.random_serial_number()).not_valid_before(now - datetime.timedelta(days=1))
          .not_valid_after(now + datetime.timedelta(days=30))
          .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
          .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                       key_encipherment=False, data_encipherment=False, key_agreement=False,
                                       encipher_only=False, decipher_only=False), critical=True)
          .add_extension(x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False)
          .sign(ca_key, hashes.SHA256()))
    cert = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")]))
            .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca_key, hashes.SHA256()))
    files = directory / "ca.pem", directory / "cert.pem", directory / "key.pem"
    files[0].write_bytes(ca.public_bytes(serialization.Encoding.PEM))
    files[1].write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    files[2].write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                           serialization.NoEncryption()))
    return files


# The web UI asks in the page itself, not in the browser's confirm(): each question an
# [role=alertdialog] card of its own in .notices (its text in its <p>), answered with its .yes or
# .no button. This script, in every document of a page, answers each one as it appears.
_ANSWER = """() => {
  if (window.__answering) return;
  window.__answering = true;
  const done = new WeakSet();
  const look = () => document.querySelectorAll('[role=alertdialog]').forEach(async q => {
    if (done.has(q)) return;
    done.add(q);
    const yes = await window.__answerQuestion((q.querySelector('p') || q).textContent);
    q.querySelector(yes ? 'button.yes' : 'button.no').click();
  });
  new MutationObserver(look).observe(document, {childList: true, subtree: true});
  look();
}"""


def answer_in_page(page, answers=None):
    """Has `page` answer the web UI's in-page questions: `answers` (booleans) in turn, yes once none
    are left. Returns the list of the questions asked (their text), in turn."""
    answers = [] if answers is None else answers
    asked = []

    def answer(text):
        asked.append(text)
        return not answers or answers.pop(0)
    page.expose_function("__answerQuestion", answer)
    page.add_init_script(f"({_ANSWER})()")
    page.evaluate(_ANSWER)  # the document already loaded, if any
    return asked


@pytest.fixture
def answering():
    """answer_in_page, for the tests: `answering(page, answers)` returns the questions asked."""
    return answer_in_page


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except sync_api.Error:
            exe = shutil.which("chromium") or shutil.which("chromium-browser")
            if not exe:
                pytest.skip("no browser: run `python -m playwright install chromium`")
            b = p.chromium.launch(executable_path=exe)
        yield b
        b.close()


@pytest.fixture
def github(tmp_path):
    """The stand-in GitHub: GET /api/v3/repos/{owner}/{name}/installation answers .accepted's (404
    for a repo it lacks), for the App whose key signed the JWT; .requests: each (path, the JWT's iss)."""
    tls = tmp_path / "tls"
    tls.mkdir()
    ca, cert, key = _tls(tls)
    app_key = _key()
    api = types.SimpleNamespace(accepted={k: dict(v) for k, v in ACCEPTED.items()}, requests=[], ca=ca)

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            bearer = (self.headers.get("Authorization") or "").split()[-1]
            try:
                app = str(pyjwt.decode(bearer, app_key.public_key(), algorithms=["RS256"],
                                       options={"verify_exp": False, "verify_iat": False})["iss"])
            except Exception:  # noqa: BLE001
                app = None
            path = self.path.removeprefix("/api/v3")
            api.requests.append((path, app))
            m = re.fullmatch(r"/repos/([^/]+)/([^/]+)/installation", path)
            found = api.accepted.get(f"{m[1]}/{m[2]}") if m and app else None
            data = json.dumps({"id": 1, "permissions": found} if found else {"message": "Not Found"}).encode()
            self.send_response(200 if found else 404 if app else 401)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api.host = f"localhost:{server.server_port}"
    api.pem = app_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                                    serialization.NoEncryption())
    yield api
    server.shutdown()


@pytest.fixture
def settings(tmp_path, browser, ui_dist, github):
    """The page, its server serving this test's home: `settings.role(entry)` writes role coder's
    github-app token entry for group work, `settings.group(entry)` the group's hostTokens entry;
    `settings.open_role()` / `settings.open_group()` open its sheet with the entry unfolded."""
    needs_services()
    home = tmp_path / ".config/claude-sandbox"
    (home / "groups").mkdir(parents=True)
    (home / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (home / "groups/work.json").write_text("{}")
    (home / "roles.json").write_text(json.dumps({"coder": {}}))
    (home / "auth.json").write_text(json.dumps({"coder": {"type": "github-app", "appId": "7", "host": github.host}}))
    (home / "auth.json").chmod(0o600)
    key = home / "auth-files/coder/privateKey"
    key.parent.mkdir(parents=True)
    key.write_bytes(github.pem)
    key.chmod(0o600)
    projects = home / "projects"  # the settings directory's (SET-31, WEB-06)
    projects.mkdir()
    for name, repo in (("proj", "https://localhost/acme/widgets.git"), ("other", "https://localhost/other/thing.git")):
        project = {"group": "work", "repo": repo}
        if name == "proj":  # git-workspace switched on (GW-01: off by default), its section live in proj's form
            project["plugins"] = {"git-workspace": {"enabled": True}}
        (projects / f"{name}.json").write_text(json.dumps(project))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/docker").write_text("#!/bin/sh\n[ \"$1\" != info ] || echo '{\"Runtimes\": {}}'\n")
    (tmp_path / "bin/docker").chmod(0o755)
    # The uv environment's python3 first, as install.sh puts it on the services' PATH.
    env = {"PATH": f"{tmp_path}/bin:{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(tmp_path), "SHELL": "/bin/sh",
           "CLAUDE_SANDBOX_BROKER": "", "SSL_CERT_FILE": str(github.ca)}
    host_environment(tmp_path, env)
    # The sandbox service, as systemd has it answer: the server reads the runs' records from it (SBX-17).
    sandbox = service_daemon(tmp_path, SANDBOX, env)
    # And the polling service with the user's job executor beside it, which run what a plugin suggests for a setting
    # (POLL-45, JOB-01): token-auth's, of what the stand-in GitHub says of the App.
    polling = service_daemon(tmp_path, POLL, env)
    proc = subprocess.Popen([sys.executable, REPO / "drivers/web/main.py", "--port", "0", "--projects", projects],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    context = browser.new_context()
    page = context.new_page()
    page.asked = answer_in_page(page)  # its in-page questions answered yes
    page.goto(base)
    page.wait_for_selector("button[aria-label='Roles']")

    roles_file, group_file = home / "roles.json", home / "groups/work.json"

    def role(entry):
        roles_file.write_text(json.dumps({"coder": {"groupSettings": {"work": {"plugins": {"token-auth": {"tokens": [entry]}}}}}}))

    def group(entry):
        group_file.write_text(json.dumps({"plugins": {"token-auth": {"hostTokens": [entry]}}}))

    def open_role():
        page.click("button[aria-label='Roles']")
        page.click("button[aria-label='Edit role coder']")
        page.wait_for_selector("dialog[open] form h2:text-is('coder')")
        page.click("[data-nav='group-work']")
        page.click("[data-card='group-work'] .item .head .toggle")
        page.wait_for_selector("[data-card='group-work'] .permissions")

    def open_group():
        page.click("button[aria-label='Projects']")
        page.click("button[aria-label='Settings of group work']")
        page.wait_for_selector("dialog[open] form h2:text-is('work')")
        page.click("dialog[open] [data-nav='plugin-token-auth']")
        entry = "[data-card='plugin-token-auth'] .item .head .toggle"
        try:
            page.wait_for_selector(entry, timeout=10_000)
        except Exception:
            raise AssertionError("the group's settings show no hostTokens entry (TOK-54) for the "
                                 f"group file's {json.loads(group_file.read_text())}") from None
        page.click(entry)
        page.wait_for_selector("[data-card='plugin-token-auth'] .permissions")

    def save():
        page.click("dialog button[type=submit]")
        page.wait_for_selector("dialog[open]", state="detached")

    page.role, page.group, page.open_role, page.open_group, page.save = role, group, open_role, open_group, save
    page.roles_file, page.group_file, page.github, page.key = roles_file, group_file, github, key
    yield page
    context.close()
    proc.terminate()
    proc.wait(10)
    for daemon in (polling, sandbox):
        if daemon is not None:
            daemon.stop()
    leave(env)



# --- runs' records (SET-82, SET-83, SET-87), as run.sh keeps them -----------------------------------

ROLES = {"coder": {"label": "Coder"}, "reviewer": {"label": "Reviewer"},
         "lead": {"label": "Lead", "groupSettings": {"work": {"orchestrates": True}}}}


@pytest.fixture
def recorded(tmp_path, short_tmp):
    """`recorded(run_id, *args, keep=True)`: run.sh's run (the driver interface's of this repo, not the
    board's stand-in) with `args` and `--run-id run_id` (or, with `"--resume"` among `args`, that run
    resumed), on a machine of its own whose settings are the board's (project group work of projects
    proj and other, the roles of ROLES, lead orchestrating work), against the stand-in docker; then the
    record it keeps of the run (~/.local/state/claude-sandbox/runs/<RUN_ID>.json, whatever its author
    keeps in it) put on the board's machine (its HOME, tmp_path), as a run started there would have
    left it, unless `keep` is false (a run whose record this machine does not keep). The board's
    settings get the same roles, and project other once a run of it is recorded. `recorded.drop(run_id)` takes a record off the board's
    machine."""
    needs_services()
    from acceptance.services import ADDRESSES, Block, Pending, end_strays
    from support.harness import Sandbox

    from interfaces.driver.host import runs
    board_settings = tmp_path / ".config/claude-sandbox"
    board_settings.mkdir(parents=True, exist_ok=True)
    (board_settings / "roles.json").write_text(json.dumps(ROLES))
    (board_settings / "projects").mkdir(exist_ok=True)
    machine = Sandbox(short_tmp)
    for name in ("RUN_ID", "RUN_DATE", "RESUME"):
        machine.env.pop(name, None)
    machine.env["TMPDIR"] = str(short_tmp)
    block = Block()  # its services' ports: the board's answer at the test's own, on a key of their own (SVC-71, SEC-97)
    machine.env[ADDRESSES] = block.value
    own = machine.home / ".config/claude-sandbox"
    (own / "groups").mkdir(parents=True)
    (own / "projects").mkdir()
    (own / "settings.json").write_text(json.dumps({"groups": ["work"], "agents": {"claude": {
        "homeMount": False, "profiles": [{"name": "p", "auth": "tok", "agentVersion": "1.2.3"}]}}}))
    (own / "roles.json").write_text(json.dumps(ROLES))
    (own / "auth.json").write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    (own / "auth.json").chmod(0o600)
    (own / "groups/work.json").write_text(json.dumps({"agentProfile": "p"}))
    for name in ("proj", "other"):
        (own / f"projects/{name}.json").write_text(json.dumps({"group": "work", "repo": f"https://github.com/o/{name}.git"}))
    services = Pending(machine)
    kept_here = machine.home / ".local/state/claude-sandbox/runs"
    kept_there = tmp_path / ".local/state/claude-sandbox/runs"

    started = []

    def record(run_id, *args, keep=True):
        # Project other on the board only for a test with a run of it: a second project gives the start
        # box a Project pick, whose first project (alphabetically) is then other, not proj.
        if "other" in args and not (board_settings / "projects/other.json").exists():
            (board_settings / "projects/other.json").write_text(json.dumps({"group": "work", "repo": "https://github.com/o/other.git"}))
        if not started:
            services.start(wait=True)
            started.append(True)
        machine.docker()
        argv = [*args] if "--resume" in args else [*args, "--run-id", run_id]
        done = subprocess.run([*runs.command(), *argv], cwd=machine.cwd, env=machine._env({}), capture_output=True,
                              text=True, timeout=120, check=False)
        assert done.returncode == 0, f"run.sh {' '.join(argv)}: exit {done.returncode}\n{done.stdout}\n{done.stderr}"
        made = kept_here / f"{run_id}.json"
        assert made.is_file(), f"SET-82: run.sh {' '.join(argv)} kept no record of run {run_id} at {made}"
        if keep:
            kept_there.mkdir(parents=True, exist_ok=True)
            shutil.copy(made, kept_there / made.name)
        time.sleep(1.1)  # the next run starts a second later (SET-87: which was started last)
        return json.loads(made.read_text())

    def drop(run_id):
        (kept_there / f"{run_id}.json").unlink(missing_ok=True)

    record.drop = drop
    yield record
    services.stop()
    machine.close()
    end_strays(block.value)  # its runs' executors, say
    block.release()
