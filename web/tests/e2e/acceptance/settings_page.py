"""The web UI's page over a home of the test's own, for the tests of its settings (conftest.py's `settings`, and the real plugins' in tests/real/acceptance/browser/): `opened(…)`; the
questions it asks in the page answered (`answer_in_page`); and certificates of a CA of the test's own for `localhost` (`certificates`)."""
import datetime
import ipaddress
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from support.poll import leave
from support.standins import pages_driver
from support.harness import REPO

from acceptance.entered import Kept, served
from acceptance.services import AGENT, POLL, SANDBOX, host_environment, needs_services, service_daemon

PAGES = Path("web/").name  # the pages' own folder


def a_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def certificates(directory):
    now = datetime.datetime.now(datetime.timezone.utc)
    ca_key, key = a_key(), a_key()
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


@contextmanager
def opened(tmp_path, browser, root, projects: dict, env: dict | None = None):
    """The page, the server and the services of the checkout `root` serving this test's home: project group "work" with `projects` ({name: its settings}) and role "coder". `page.kept`
    (acceptance/entered.py's Kept) is what the services keep; of it `page.roles_file`, `page.group_file`; `page.save()` saves the form that is open; `page.asked` the questions it asked, each answered yes. `env`: more of the services' environment."""
    needs_services()
    home = tmp_path / ".config/claude-sandbox"
    for folder in ("groups", "projects"):  # what is entered (served)
        (home / folder).mkdir(parents=True, exist_ok=True)
    (home / "settings.json").write_text(json.dumps({"groups": ["work"]}))
    (home / "groups/work.json").write_text("{}")
    (home / "roles.json").write_text(json.dumps({"coder": {}}))
    for name, project in projects.items():
        (home / f"projects/{name}.json").write_text(json.dumps({"group": "work", **project}))
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/docker").write_text("#!/bin/sh\n[ \"$1\" != info ] || echo '{\"Runtimes\": {}}'\n")
    (tmp_path / "bin/docker").chmod(0o755)
    # The uv environment's python3 first, as install.sh puts it on the services' PATH.
    env = {"PATH": f"{tmp_path}/bin:{Path(sys.executable).parent}:/usr/bin:/bin", "HOME": str(tmp_path), "SHELL": "/bin/sh",
           "CLAUDE_SANDBOX_BROKER": "", **(env or {})}
    host_environment(tmp_path, env)
    # The sandbox service, as systemd has it answer: the server reads the runs' records from it (SBX-17).
    sandbox = service_daemon(tmp_path, SANDBOX, env, root=root)
    # And the polling service with the stack's job executor beside it, which run what a plugin suggests for a setting (POLL-45, JOB-01).
    polling = service_daemon(tmp_path, POLL, env, root=root)
    agents = service_daemon(tmp_path, AGENT, env, root=root)
    credentials = served(tmp_path, env, root)
    proc = subprocess.Popen([sys.executable, Path(root) / pages_driver().relative_to(REPO) / "main.py", "--port", "0"],
                            stdout=subprocess.PIPE, text=True, env=env)
    base = proc.stdout.readline().split()[1]
    context = browser.new_context()
    page = context.new_page()
    page.asked = answer_in_page(page)  # its in-page questions answered yes
    page.goto(base)
    page.wait_for_selector("button[aria-label='Roles']")

    def save():
        page.click("dialog button[type=submit]")
        page.wait_for_selector("dialog[open]", state="detached")

    kept = page.kept = Kept(tmp_path)
    page.save, page.roles_file, page.group_file = save, kept / "roles.json", kept / "groups/work.json"
    yield page
    context.close()
    proc.terminate()
    proc.wait(10)
    for daemon in (polling, agents, credentials, sandbox):
        if daemon is not None:
            daemon.stop()
    leave(env)
