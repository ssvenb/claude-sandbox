"""Fixtures of token-auth's acceptance tests: a run end to end (the driver interface's run, as a session
starts it: runs.command()) against the stand-in docker, a stand-in GitHub API over TLS that token-auth's
own github-app minter talks to unchanged, and a probe plugin that asks the token interface what a
consumer would.

    github_api     the stand-in GitHub (https://localhost:PORT/api/v3, its CA in SSL_CERT_FILE) and two
                   GitHub App authentications of auth.json naming it: "coder" (App 7) and "reviewer"
                   (App 8), each with its private key in place
    run            run(*args, config=…, **env): the run, done; .calls (docker's), .probe (what the
                   probe was answered), .build/.create (the image's build, the sandbox's create body).
                   Its helpers: run.tokens(*entries, …) a configuration, run.answer(done, which),
                   run.ok(done), run.copy_plugin(name)
"""
import datetime
import http.server
import ipaddress
import json
import os
import re
import ssl
import subprocess
import sys
import threading
import time
import types

import jwt as pyjwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from support.harness import FakeDocker
from acceptance import on_its_own
from acceptance.services import agents_creates

from acceptance.checkout import BASE, TOK
from acceptance.services import credentials_service, pytest_runtest_call, settings_of  # noqa: F401  the credentials service's daemon

# The agent runs on a token of auth.json; plugins off unless a test switches them on.

# A consumer of the token interface that names no provider: what it is answered for each request,
# one JSON line each, in $PROBE_LOG (PLG-33). Its kinds and requests: $PROBE_ASK ("kind:which …").
PROBE = '''
import json, os, time

def register(api):
    api.on_start(start)
    api.source("tokens", 60, source)

def ask(asking, asked):
    answers = []
    for pair in asked.split():
        kind, which = pair.split(":")
        try:
            answer = {"token": asking(kind, which)}
        except Exception as e:
            if type(e).__name__ != "TokenError":
                raise
            answer = {"failed": e.reason, "message": str(e)}
        answers.append({"kind": kind, "which": which, **answer})
    return answers

def start(run):
    with open(run.env["PROBE_LOG"], "a") as f:
        f.write(json.dumps({"stage": time.time()}) + "\\n")
        for answer in ask(run.token, run.env.get("PROBE_ASK", ASK)):
            f.write(json.dumps(answer) + "\\n")

def source(view):
    """The view's answers, a note each (JSON); where there is none, the view's own note says why."""
    asked = ask(lambda kind, which: view.token(kind, which), view.env.get("PROBE_ASK", ASK))
    return {"notes": [json.dumps(a) for a in asked]}

ASK = "github-app:repo github-app:all github-app:granted github-app:host"
'''

# A plugin that has the run's github-app tokens kept as its credentials: a file of the sandbox's each, minted once every host stage is done and every 40 minutes after (CRED-06).
KEEPS = '''
from functools import partial

def register(api):
    for name, which in (("github-token", "repo"), ("github-token-all", "all"), ("github-permissions", "granted")):
        api.credential(name, 2400, partial(kept, which))

def kept(which, run):
    return run.token("github-app", which)
'''


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL,
                             serialization.NoEncryption())


def _tls(directory):
    """A CA, and a certificate of it for localhost and 127.0.0.1: (ca file, cert file, key file)."""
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
    files[2].write_bytes(_pem(key))
    return files


ALL = {"actions": "write", "checks": "write", "contents": "write", "issues": "write", "metadata": "read",
       "pull_requests": "write", "statuses": "write", "workflows": "write", "pages": "write", "deployments": "write"}


@pytest.fixture
def github_api(sb):
    """The stand-in GitHub API. Set .installations ({"owner/name": {"id": …, "permissions": {…}}}, every
    permission write by default) and .order (the ids /app/installations lists, in that order); .fail
    (an HTTP status every request is answered with, else None); .empty (access tokens answered as "").
    Read .requests: each {method, path, app (the JWT's iss, verified with the App's key), token (a
    bearer that is no JWT), body, time}; .minted(): the POSTs for access tokens."""
    tls = sb.tmp / "tls"
    tls.mkdir()
    ca, cert, key = _tls(tls)
    apps = {}
    api = types.SimpleNamespace(installations={"acme/widgets": {"id": 7, "permissions": dict(ALL)},
                                               "other/thing": {"id": 9, "permissions": dict(ALL)}},
                                order=None, fail=None, empty=False, requests=[], count=0, ca=ca)

    class Handler(http.server.BaseHTTPRequestHandler):
        def answer(self, status, body):
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def handle_one(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n)) if n else None
            bearer = (self.headers.get("Authorization") or "").split()[-1:] or [""]
            app = None
            try:
                claims = pyjwt.decode(bearer[0], options={"verify_signature": False})
                public = apps[str(claims["iss"])]
                pyjwt.decode(bearer[0], public, algorithms=["RS256"],
                             options={"verify_exp": False, "verify_iat": False, "verify_nbf": False})
                app = str(claims["iss"])
            except Exception:  # noqa: BLE001 - not a JWT of a known App: a token, or nothing
                pass
            path = self.path.removeprefix("/api/v3")
            api.requests.append({"method": self.command, "path": path, "app": app,
                                 "token": None if app else bearer[0], "body": body, "time": time.time()})
            if api.fail:
                return self.answer(api.fail, {"message": "Bad credentials"})
            if app is None:
                return self.answer(401, {"message": "A JSON web token could not be decoded"})
            by_id = {i["id"]: i for i in api.installations.values()}
            if m := re.fullmatch(r"/repos/([^/]+)/([^/]+)/installation", path):
                found = api.installations.get(f"{m[1]}/{m[2]}")
                return self.answer(200, found) if found else self.answer(404, {"message": "Not Found"})
            if path == "/app/installations":
                order = api.order or [i["id"] for i in api.installations.values()]
                return self.answer(200, [by_id[i] for i in order])
            if (m := re.fullmatch(r"/app/installations/(\d+)/access_tokens", path)) and self.command == "POST":
                api.count += 1
                token = "" if api.empty else f"ghs_{m[1]}_{api.count}"
                return self.answer(201, {"token": token, "permissions": (body or {}).get("permissions")})
            return self.answer(404, {"message": "Not Found"})

        do_GET = do_POST = handle_one

        def setup(self):
            self.request.settimeout(30)  # a client that stalls ends its own request alone
            super().setup()

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    # Each connection's handshake in its own request thread, never in the accept loop: one client
    # stalled there would hold up every other.
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    api.host = f"localhost:{server.server_port}"

    auth = settings_of(sb) / "auth.json"
    entries = json.loads(auth.read_text()) if auth.exists() else {}
    for name, app_id in (("coder", "7"), ("reviewer", "8")):
        private = _key()
        apps[app_id] = private.public_key()
        file = settings_of(sb) / f"auth-files/{name}/privateKey"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_pem(private))
        file.chmod(0o600)
        entries[name] = {"type": "github-app", "appId": app_id, "host": api.host}
    auth.write_text(json.dumps(entries))
    auth.chmod(0o600)
    api.key = lambda name: settings_of(sb) / f"auth-files/{name}/privateKey"
    api.minted = lambda: [r for r in api.requests if r["method"] == "POST" and r["path"].endswith("/access_tokens")]
    sb.env["SSL_CERT_FILE"] = str(ca)
    yield api
    server.shutdown()


@pytest.fixture
def own_checkout(sb, credentials_service):  # noqa: F811  the fixture, by name
    """A checkout of the test's own (acceptance/on_its_own.py: this plugin, unchanged, and the stand-ins) with the
    probe and what has its tokens kept beside them: runs, the view's jobs and the credentials service's daemon start from it, since
    the sandbox runs plugin code only from the checkout it runs from (SEC-28)."""
    copy = on_its_own.a_checkout(sb, "plugins/token-auth", credentials_service)
    copy.plugin("keeps-tokens", {"priority": 12, "scope": "group"}, KEEPS)
    copy.plugin("probe", {"priority": 90, "scope": "group"}, PROBE)
    return copy


# The sandbox's container, stood in for: what the run mounted at /run/credentials, as the container
# would find it (each file's content and mode, the directory's mode, the mount's), copied to $SEEN
# before the "container" ends. Refreshes are logged in the credentials service's journal (TOK-17,
# TOK-74), no refresh log.
SEEN = r"""
import json, os, stat, sys
[c] = json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")))[-1:]
binds = c["create"]["HostConfig"]["Binds"] if "create" in c and isinstance(c["create"], dict) else []
seen = {"binds": binds}
for b in binds:
    source, target, *mode = b.split(":")
    if target == "/run/credentials":
        seen["mode"] = oct(stat.S_IMODE(os.stat(source).st_mode))
        seen["owner"] = os.stat(source).st_uid
        seen["files"] = {f: {"text": open(os.path.join(source, f)).read(), "mode": oct(stat.S_IMODE(os.stat(os.path.join(source, f)).st_mode))}
                         for f in sorted(os.listdir(source))}
json.dump(seen, open(os.environ["SEEN"], "w"))
"""


@pytest.fixture
def run(sb, short_tmp, own_checkout, github_api):
    """run(*args, config=…, **env): a run of the project ("project", group "test", role "test") with
    `config` (written where each key belongs: sb.config) and auth.json's "tok" for the agent."""
    (sb.tmp / "seen.py").write_text(SEEN)
    sb.docker(on_start=f'"{sys.executable}" -I "{sb.tmp / "seen.py"}"\n', on_build=f'date +%s.%N >"{sb.tmp / "built"}"\n')
    sb.env.update(SEEN=str(sb.tmp / "seen.json"), TMPDIR=str(short_tmp))
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({**json.loads(auth.read_text()), **TOK}))
    auth.chmod(0o600)
    settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    sb.env["PROBE_LOG"] = str(sb.tmp / "probe.jsonl")

    def go(*args, config=None, timeout=120, popen=False, edit=None, **env):
        probe_to_group(sb, sb.config(merge(BASE, config or {})))
        if edit:
            edit()  # the files as sb.config wrote them, changed
        for name in ("probe.jsonl", "seen.json", "built"):
            (sb.tmp / name).unlink(missing_ok=True)
        argv = [*own_checkout.command, *args]
        if popen:
            return subprocess.Popen(argv, cwd=sb.cwd, env=sb._env(env), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        done = subprocess.run(argv, cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True, timeout=timeout, check=False)
        return finished(sb, done)
    def view(config=None, write=True, **env):
        """The project's view, as the polling service composes it (its configuration without a role),
        and the probe's answers there: (view, [answer…]); without `write` on the files as they are, untouched."""
        from support.plugins import view_env, view_of
        if write:
            probe_to_group(sb, sb.config(merge(BASE, config or {})))
        said = view_of(view_env(sb, env))
        answers = [json.loads(n[n.index("{"):]) for n in said["notes"] if n.endswith("}") and "\"which\"" in n]
        return said, answers

    go.view = view
    go.tokens, go.answer, go.ok = with_tokens, answer, ok
    go.copy_plugin = lambda name: own_checkout.plugins / name  # the checkout's own copy, to change a file of it
    go.sb = sb
    return go


def probe_to_group(sb, project_file) -> None:
    """The probe's switch moved to the project group's file, its scope's: sb.config, which places what
    the repo's own plugins declare, left it in the project's file."""
    project = json.loads(project_file.read_text())
    probe = (project.get("plugins") or {}).pop("probe", None)
    if probe is None:
        return
    project_file.write_text(json.dumps(project))
    group = settings_of(sb) / "groups" / f"{project['group']}.json"
    settings = json.loads(group.read_text()) if group.exists() else {}
    settings.setdefault("plugins", {})["probe"] = probe
    group.write_text(json.dumps(settings))


def finished(sb, done):
    """What a run did: its docker calls, the probe's answers, the build and the sandbox's create."""
    done.calls = FakeDocker(sb.tmp / "fake-docker").calls()
    log = sb.tmp / "probe.jsonl"
    lines = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    done.probe = [a for a in lines if "kind" in a]
    done.staged = [a["stage"] for a in lines if "stage" in a]  # when the probe's host stage ran
    seen, built = sb.tmp / "seen.json", sb.tmp / "built"
    done.seen = json.loads(seen.read_text()) if seen.exists() else None
    done.built = float(built.read_text()) if built.exists() else None
    builds = [c for c in done.calls if c[0] == "build"]
    creates = [c[2] for c in agents_creates(done.calls)]
    done.build = builds[0] if builds else None
    done.create = creates[0] if creates else None
    done.build_args = dict(done.build[i + 1].split("=", 1) for i, a in enumerate(done.build) if a == "--build-arg") \
        if done.build else {}
    done.env = dict(e.split("=", 1) for e in done.create["Env"]) if done.create else {}
    done.binds = done.create["HostConfig"]["Binds"] if done.create else []
    return done


def answer(done, which, kind="github-app"):
    """The probe's answer to a request for `kind`'s `which`: {"token": …} or {"failed": …}."""
    found = [a for a in done.probe if a["kind"] == kind and a["which"] == which]
    assert found, f"the probe was asked nothing of {kind} {which}: {done.probe}\n{done.stderr}"
    return found[-1]


def merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def with_tokens(*entries, kept=False, probe=True, repo="https://github.com/acme/widgets.git", **plugins):
    """A configuration whose role's tokens for the group are `entries`: the probe on, keeps-tokens on or off,
    the project's repo `repo` (the project file's own `repo`, CFG-04; none: "")."""
    found = {"token-auth": {"tokens": list(entries)}} if entries else {}
    if probe:
        found["probe"] = {"enabled": True}
    if kept:
        found["keeps-tokens"] = {"enabled": True}
    return {**({"repo": repo} if repo else {}), "plugins": {**found, **plugins}}


def ok(done):
    assert done.returncode == 0, f"exit {done.returncode}\nstdout:\n{done.stdout}\nstderr:\n{done.stderr}"
    return done


@pytest.fixture
def faketime(sb):
    """The environment that has a process run under libfaketime (multi-threaded: FAKETIME_LIB, else
    where Debian and Ubuntu put it), its clock offset by what `faketime.set("+41m")` last wrote, read
    again at most once a second (not on every clock call: a multi-threaded run's minters would contend
    for libfaketime's lock on the file). The clock alone moves: files keep the times they have
    (NO_FAKE_STAT), as on a host whose time passes. Without it, uv's Python (CI's) is told
    every file's times moved with the clock, and takes each settings file as changed (USR-05). CI
    installs it, and there it is a failure to lack it; elsewhere the test is skipped."""
    lib = next((p for p in (os.environ.get("FAKETIME_LIB"), "/usr/lib/x86_64-linux-gnu/faketime/libfaketimeMT.so.1",
                            "/usr/lib/aarch64-linux-gnu/faketime/libfaketimeMT.so.1") if p and os.path.exists(p)), None)
    if lib is None:
        if os.environ.get("CI"):
            pytest.fail("libfaketime is missing: CI installs it (apt-get install faketime)")
        pytest.skip("no libfaketime: apt-get install faketime, or name it in FAKETIME_LIB")
    file = sb.tmp / "faketime"
    file.write_text("+0\n")
    env = types.SimpleNamespace(env={"LD_PRELOAD": lib, "FAKETIME_TIMESTAMP_FILE": str(file), "FAKETIME_CACHE_DURATION": "1",
                                     "NO_FAKE_STAT": "1"})
    env.set = lambda offset: file.write_text(offset + "\n")
    return env

standins = on_its_own.standins("plugins/token-auth")
