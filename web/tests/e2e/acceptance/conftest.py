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
import types
from pathlib import Path

import jwt as pyjwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from support.harness import REPO, host_environment
from support.poll import leave

sync_api = pytest.importorskip("playwright.sync_api")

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
    sys.path.insert(0, str(REPO / "src"))
    from services.sandbox.host import client as session_client
    session_client.Client(tmp_path / ".local/state/claude-sandbox/sessions", spawn=False).shutdown()
    leave(env)

