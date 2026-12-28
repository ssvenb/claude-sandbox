"""The sandbox as its own identity provider, seen from outside (REQUIREMENTS.md: AUTH-37 to AUTH-46, USR-12 to USR-14; SECURITY.md: SEC-140, SEC-141): a run of a checkout of the test's own whose
plugin `minter` mints with Google entries, the services and the executors behind the stand-in for Google (google_stub.py), and the user's part of it.

    identity.google                      the stand-in
    identity.entry(name, account, …)     an authentication of the type gcp-service-account, entered with the others; `credential` its uploaded credentialFile
    identity.registered(provider)        the provider made at Google with what the sandbox shows, and its name saved in the sandbox (AUTH-41, AUTH-38)
    identity.state(), .check(entry), .go_over(entry), .new_key()      the credentials service's op `google` (entered.py)
    identity.run(auth=…, attached=…, filled=…, routes=…, **env)       a run whose settings name entries so; `popen=True`: it runs until `.let_go()`; `.found` what its hook logged:
                                         {"settings": {file in its settings directory: text}, "credentials": {entry: {"file": the credential, "token": what the file it names holds}}, "minted": {entry: …}}
    claims(token), header(token)         a signed token's, unchecked: whether it is a good one Google says"""
from __future__ import annotations

import json
import time

import jwt
import pytest

from acceptance import entered
from acceptance.google_stub import PROVIDER, Google
from acceptance.services import settings_of, until

GCP = {"gcp-service-account": {"required": ["serviceAccount"], "optional": ["project", "credentialFile"], "secrets": []}}
MINTER = {"priority": 50, "scope": "project", "authTypes": GCP, "settings": [
    {"key": "auth", "env": "MINTER_AUTH", "type": "auth", "auth": "gcp-service-account", "label": "To mint with"},
    {"key": "attached", "env": "MINTER_ATTACHED", "type": "auth", "auth": "gcp-service-account", "label": "Whose account is attached to something", "fills": {"serviceAccount": "MINTER_ACCOUNT"}},
    {"key": "filled", "env": "MINTER_FILLED", "type": "auth", "auth": "gcp-service-account", "label": "To mint with, by its file",
     "fills": {"serviceAccount": "MINTER_FILLED_ACCOUNT", "credentialFile": "MINTER_FILLED_FILE"}},
    {"key": "routes", "env": "MINTER_ROUTES", "type": "list", "label": "Routes", "items": {"type": "object", "fields": [{"key": "auth", "type": "auth", "auth": "gcp-service-account"}]}}]}
CODE = '''
import json, os, time

def register(api):
    api.on_start(start)

def text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return None

def look(run, accounts):
    settings = run.env["SANDBOX_SETTINGS_DIR"]
    held = {os.path.relpath(os.path.join(at, f), settings): text(os.path.join(at, f)) for at, _, files in os.walk(settings) for f in files}
    credentials, minted = {}, {}
    for name, entry in json.loads(held.get("auth.json") or "{}").items():
        place = os.path.join(settings, "auth-files", name, "credential")
        if (found := text(place)) is None:
            continue
        source = json.loads(found).get("credential_source", {}).get("file")
        credentials[name] = {"file": found, "place": source, "token": text(source) if source else None}
        if entry.get("type") == "gcp-service-account" and run.env.get("MINT"):
            minted[name] = mint(place, accounts.get(name) or entry["serviceAccount"])
    said = {"env": {n: v for n, v in run.env.items() if n.startswith(("MINTER_", "GOOGLE_", "CLOUDSDK_", "SANDBOX_SETTINGS_DIR"))}, "settings": held, "credentials": credentials, "minted": minted, "at": time.time()}
    with open(run.env["LOG"], "a") as f:
        f.write(json.dumps(said) + "\\n")

def mint(place, account):
    import google.auth, google.auth.exceptions
    from google.auth import impersonated_credentials
    from google.auth.transport.requests import Request
    scopes = ["https://www.googleapis.com/auth/cloud-platform"]
    try:
        made, _ = google.auth.load_credentials_from_file(place, scopes=scopes)
        if getattr(made, "service_account_email", None) != account:
            made = impersonated_credentials.Credentials(made, account, scopes)
        made.refresh(Request())
        return made.token
    except google.auth.exceptions.GoogleAuthError as e:
        return f"failed: {e}"

def start(run):
    look(run, {})
    again = run.env.get("AGAIN")
    while again and not os.path.exists(again):  # a look and a mint each half second, until the test has seen enough
        time.sleep(0.5)
        look(run, {})
    run.pass_value("MINTED", "yes")
'''


def claims(token: str) -> dict:
    return jwt.decode(token, options={"verify_signature": False})


def header(token: str) -> dict:
    return jwt.get_unverified_header(token)


def public(state: dict) -> list:
    """The key IDs of each key set shown."""
    return [[k["kid"] for k in keys["keys"]] for keys in state["key_sets"]]


class Identity:
    def __init__(self, cred, services, google: Google):
        self.cred, self.sb, self.services, self.google = cred, cred.sb, services, google
        self.entries, self.again = {}, cred.sb.tmp / "again"
        cred.copy.plugin("minter", MINTER, CODE)

    @property
    def home(self):
        return self.sb.home

    # --- what the user does ------------------------------------------------------------------------------------------

    def entry(self, name: str, account: str | None = None, credential: dict | None = None, **more) -> str:
        """The entry, there from the next `enter()` on: its service account."""
        account = account or f"{name}@p.iam.gserviceaccount.com"
        file = settings_of(self.sb) / "auth.json"
        file.write_text(json.dumps({**json.loads(file.read_text()), name: {"type": "gcp-service-account", "serviceAccount": account, **more}}))
        if credential is not None:
            place = settings_of(self.sb) / "auth-files" / name / "credential"
            place.parent.mkdir(parents=True, exist_ok=True)
            place.write_text(json.dumps(credential))
        return account

    def enter(self) -> None:
        self.services.enter()

    def registered(self, provider: str = PROVIDER) -> dict:
        state = self.state()
        self.google.register(state["issuer"], state["key_sets"][0], provider)
        return self.ask("AUTH-38", provider=provider)

    # --- what the sandbox says ----------------------------------------------------------------------------------------

    def ask(self, whose: str, **what) -> dict:
        return entered.ok(entered.google(self.home, **what), whose)

    def state(self) -> dict:
        state = self.ask("AUTH-37, AUTH-41")
        assert isinstance(state, dict) and {"issuer", "provider", "key_sets", "subjects"} <= set(state), f"AUTH-41: the sandbox's own identity is answered {state}"
        return state

    def check(self, entry: str) -> dict:
        return self.ask("AUTH-44", check=entry)

    def go_over(self, entry: str) -> dict:
        return self.ask("AUTH-46", go_over=entry)

    def new_key(self) -> dict:
        return self.ask("AUTH-45", new_key=True)

    # --- a run -------------------------------------------------------------------------------------------------------------

    def run(self, popen: bool = False, mint: bool = False, **settings):
        env = {**({"MINT": "1"} if mint else {}), **({"AGAIN": str(self.again)} if popen else {})}
        self.again.unlink(missing_ok=True)
        done = self.cred(popen=popen, config={"plugins": {"minter": {"enabled": True, **settings}}}, **env)
        return done

    def looked(self) -> list:
        return self.cred.log()

    def until(self, what, within: float, said: str):
        """The first look of the open run's hook that `what` holds of."""
        found = until(lambda: next((one for one in self.looked() if what(one)), None), within, 0.2)
        assert found, f"{said}; its last look: {str(self.looked()[-1:])[:1500]}"
        return found

    def let_go(self, proc) -> str:
        self.again.write_text("")
        out, err = proc.communicate(timeout=120)
        assert proc.returncode == 0, f"exit {proc.returncode}\n{out}{err}"
        return out + err


@pytest.fixture
def google(sb):
    made = Google(sb.tmp / "google")
    yield made
    made.close()


@pytest.fixture
def identity(cred, google, credentials_service):  # noqa: F811  the fixtures, by name
    credentials_service.extra.update(google.env)
    cred.sb.env.update(google.env)
    made = Identity(cred, credentials_service, google)
    yield made
    made.again.write_text("")


def since(token: str) -> float:
    """How long ago the token was signed, by its own times."""
    return time.time() - claims(token)["iat"] - 60
