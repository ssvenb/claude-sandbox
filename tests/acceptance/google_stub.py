"""Google, stood in for (REQUIREMENTS.md: AUTH-37 to AUTH-46, USR-12 to USR-14, SEC-140, SEC-141): its security token service, its service accounts' tokens and its sign-ins' token server, at the
addresses that Google's library and the sandbox know them by, over HTTPS behind a proxy of the test's (https_hosts.py). What it takes and refuses is Google's documented behaviour, as the assumptions
have it; whether Google itself does the same only a person can try (ASM-40, ASM-41; ARCHITECTURE.md, To be tried with Google).

    google = Google(folder)            `.env` sends a process's HTTPS to it, trusting it: the environment of the services, the executors and a run
      .register(provider, issuer, jwks)   the user's step at Google: the provider `provider` (projects/<number>/…/providers/<name>) takes tokens of `issuer` signed by a key of the set; again: replaced whole
      .grant(account, subject)            the user's other step: the pool's `subject` may act as the service account `account` (roles/iam.workloadIdentityUser)
      .keys[key id] = account             a service account's key file (`key_file(account)` makes one), which may act as that account, and as those of `.creators[account]`
      .logins[refresh token] = who        a login file's (`login_file()`), likewise
      .exchanges                          each token presented to the exchange: {"token", "claims", "header", "audience", "scope", "why": None, or why it was refused}
      .access                             each access token of a service account that was given: {"account", "by": the principal, "token"}
      .refuse[host] = (status, body)      whatever comes to that host is answered so; `.away` a set of hosts that answer nothing
    A token of the exchange is a token of the pool's principal alone; one of a service account is `ya29.<account>.<n>`, which `account_of` reads."""
from __future__ import annotations

import base64
import json
import re
import threading
import time
import urllib.parse
from pathlib import Path

import jwt

from acceptance.https_hosts import Https

STS, IAM, OAUTH, PROJECTS = "sts.googleapis.com", "iamcredentials.googleapis.com", "oauth2.googleapis.com", "cloudresourcemanager.googleapis.com"
NUMBER, POOL = "123456789012", "claude-sandbox"
PROVIDER = f"projects/{NUMBER}/locations/global/workloadIdentityPools/{POOL}/providers/sandbox"
LEEWAY = 5  # seconds: Google takes no token of the future; this machine's clock is one for both sides here
JWT = "urn:ietf:params:oauth:token-type:jwt"
ACCESS = "urn:ietf:params:oauth:token-type:access_token"


def principal(subject: str, provider: str = PROVIDER) -> str:
    pool = provider.partition("/providers/")[0]
    return f"principal://iam.googleapis.com/{pool}/subject/{subject}"


def account_of(token: str) -> str | None:
    found = re.fullmatch(r"ya29\.(.+)\.\d+", token or "")
    return found[1] if found else None


class Google(Https):
    def __init__(self, folder: Path):
        super().__init__(Path(folder), (STS, IAM, OAUTH, PROJECTS))
        self.providers: dict = {}
        self.granted: set = set()
        self.keys, self.creators, self.logins = {}, {}, {}
        self.exchanges, self.access, self.principals = [], [], {}
        self.refuse, self.away, self.lock = {}, set(), threading.Lock()
        self.answer = self  # Https looks a request's answer up in `.answer`: here it is worked out

    # --- what the user does at Google -----------------------------------------------------------------------------------

    def register(self, issuer: str, jwks: dict, provider: str = PROVIDER) -> None:
        private = [k for k in jwks["keys"] for part in ("d", "p", "q", "dp", "dq", "qi", "k") if part in k]
        assert jwks["keys"] and not private, "SEC-140: the key set to be registered holds a private half, or no key"
        self.providers[provider] = (issuer, {k["kid"]: jwt.PyJWK(k, algorithm="RS256") for k in jwks["keys"]})

    def grant(self, account: str, subject: str, provider: str = PROVIDER) -> None:
        self.granted.add((account, principal(subject, provider)))

    def key_file(self, account: str) -> dict:
        """A key of the service account, as Google hands it out."""
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        key, number = rsa.generate_private_key(public_exponent=65537, key_size=2048), f"{len(self.keys) + 1:040x}"
        self.keys[number] = (account, key.public_key())
        pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
        return {"type": "service_account", "project_id": "p", "private_key_id": number, "private_key": pem, "client_email": account, "client_id": "1",
                "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": f"https://{OAUTH}/token", "universe_domain": "googleapis.com"}

    def login_file(self, who: str = "a.user@example.com") -> dict:
        refresh = f"1//refresh-{len(self.logins)}"
        self.logins[refresh] = who
        return {"type": "authorized_user", "client_id": "c.apps.googleusercontent.com", "client_secret": "s", "refresh_token": refresh, "universe_domain": "googleapis.com"}

    # --- what it answers -----------------------------------------------------------------------------------------------------

    def get(self, asked, default=None):
        """Https' own way to an answer: (host, method, path) → (status, body)."""
        host, method, path = asked
        request = next(r for r in reversed(self.seen) if (r["host"], r["method"], r["path"].split("?")[0]) == asked)
        if host in self.away:
            time.sleep(120)
        if host in self.refuse:
            return self.refuse[host]
        with self.lock:
            if (host, path) == (STS, "/v1/token"):
                return self._exchange(self._form(request["body"]))
            if (host, path) == (OAUTH, "/token"):
                return self._token(self._form(request["body"]))
            if host == IAM and (found := re.fullmatch(r"/v1/projects/-/serviceAccounts/([^/:]+):generateAccessToken", urllib.parse.unquote(path))):
                return self._account(found[1], request)
            if host == PROJECTS:  # Google's library asks for the project's ID as it loads a federated credential (google.auth.load_credentials_from_file), and goes on without: a pool's principal has no right there
                return 403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "The caller does not have permission"}}
        return default

    @staticmethod
    def _form(body: str) -> dict:
        try:
            return json.loads(body)
        except ValueError:
            return {k: v[-1] for k, v in urllib.parse.parse_qs(body).items()}

    def _exchange(self, asked: dict):
        token = asked.get("subject_token") or asked.get("subjectToken") or ""
        kind = asked.get("subject_token_type") or asked.get("subjectTokenType")
        audience = asked.get("audience") or ""
        if kind == ACCESS:  # an access boundary put on a token: the same principal's
            who = self.principals.get(token)
            narrowed = f"narrow.{token}"
            self.principals[narrowed] = who
            return 200, {"access_token": narrowed, "issued_token_type": ACCESS, "token_type": "Bearer", "expires_in": 3600}
        one = {"token": token, "audience": audience, "scope": asked.get("scope"), "claims": None, "header": None, "why": None}
        self.exchanges.append(one)

        def no(error: str, why: str):
            one["why"] = why
            return 400, {"error": error, "error_description": why}
        try:
            one["header"], one["claims"] = jwt.get_unverified_header(token), jwt.decode(token, options={"verify_signature": False})
        except jwt.InvalidTokenError as e:
            return no("invalid_grant", f"The subject token is no ID Token: {e}")
        name = audience.removeprefix("//iam.googleapis.com/")
        if name == audience or name not in self.providers:
            return no("invalid_target", 'The target service indicated by the "audience" parameters is invalid. This might either be because the pool or provider is disabled or deleted or because it doesn\'t exist.')
        issuer, keys = self.providers[name]
        claims, header, now = one["claims"], one["header"], time.time()
        if claims.get("iss") != issuer:
            return no("invalid_grant", f"The issuer in ID Token {claims.get('iss')} does not match the expected ones: {issuer}.")
        if header.get("alg") != "RS256" or header.get("kid") not in keys:
            return no("invalid_grant", "Error connecting to the given credential's issuer, or the key that signed the ID Token is not in the provider's key set.")
        try:
            jwt.decode(token, keys[header["kid"]].key, algorithms=["RS256"], options={"verify_aud": False, "verify_exp": False, "verify_iat": False, "verify_nbf": False})
        except jwt.InvalidTokenError:
            return no("invalid_grant", "Invalid signature for ID Token.")
        if claims.get("aud") not in (f"https://iam.googleapis.com/{name}", f"//iam.googleapis.com/{name}"):
            return no("invalid_grant", "The audience in ID Token does not match the expected audience.")
        if not isinstance(claims.get("iat"), (int, float)) or claims["iat"] > now + LEEWAY:
            return no("invalid_grant", "ID Token issued at (iat) is in the future or missing.")
        if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] <= now or claims["exp"] - claims["iat"] > 86400:
            return no("invalid_grant", "ID Token is stale to sign-in, or its expiration is too long.")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not 1 <= len(subject.encode()) <= 127:
            return no("invalid_request", "The size of mapped attribute google.subject exceeds the 127 bytes limit.")
        given = f"federated.{len(self.principals)}"
        self.principals[given] = principal(subject, name)
        return 200, {"access_token": given, "issued_token_type": ACCESS, "token_type": "Bearer", "expires_in": 3600}

    def _given(self, account: str, by: str) -> str:
        token = f"ya29.{account}.{len(self.access)}"
        self.access.append({"account": account, "by": by, "token": token})
        self.principals[token] = account
        return token

    def _token(self, asked: dict):
        if (refresh := asked.get("refresh_token")) is not None:
            who = self.logins.get(refresh)
            if who is None:
                return 400, {"error": "invalid_grant", "error_description": "Token has been expired or revoked."}
            token = f"user.{len(self.principals)}"
            self.principals[token] = who
            return 200, {"access_token": token, "token_type": "Bearer", "expires_in": 3600, "scope": "https://www.googleapis.com/auth/cloud-platform"}
        said = asked.get("assertion", "")
        try:
            account, key = self.keys[jwt.get_unverified_header(said)["kid"]]
            jwt.decode(said, key, algorithms=["RS256"], audience=f"https://{OAUTH}/token")
        except (KeyError, jwt.InvalidTokenError):
            return 400, {"error": "invalid_grant", "error_description": "Invalid JWT Signature."}
        return 200, {"access_token": self._given(account, account), "token_type": "Bearer", "expires_in": 3600}

    def _account(self, account: str, request: dict):
        by = self.principals.get(request["headers"].get("authorization", "").removeprefix("Bearer "))
        if by is None:
            return 401, {"error": {"code": 401, "message": "Request had invalid authentication credentials.", "status": "UNAUTHENTICATED"}}
        if (account, by) not in self.granted and account not in self.creators.get(by, ()):
            return 403, {"error": {"code": 403, "status": "PERMISSION_DENIED", "message": "Permission 'iam.serviceAccounts.getAccessToken' denied on resource (or it may not exist)."}}
        end = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600))
        return 200, {"accessToken": self._given(account, by), "expireTime": end}

    # --- read back -----------------------------------------------------------------------------------------------------------

    def subjects(self) -> list:
        """Of each exchange that was given a token, the subject it was for, in their order."""
        return [e["claims"]["sub"] for e in self.exchanges if e["why"] is None]

    @property
    def env(self) -> dict:
        return {**super().env, "REQUESTS_CA_BUNDLE": str(self.ca)}


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def external(source: dict, **more) -> dict:
    """A federated credential, which takes its token from `source`."""
    return {"type": "external_account", "audience": f"//iam.googleapis.com/{PROVIDER}", "subject_token_type": JWT, "token_url": f"https://{STS}/v1/token", "credential_source": source, **more}


# What a credential may not rest on, since it lies on the host or is one (AUTH-43): {what: (the credential, a text of it that the refusal names)}
OF_THE_HOST = {
    "a file": (external({"file": "/home/user/subject-token"}), "/home/user/subject-token"),
    "a certificate": ({**external({"certificate": {"certificate_config_location": "/home/user/certificates.json"}}), "subject_token_type": "urn:ietf:params:oauth:token-type:mtls"},
                      "/home/user/certificates.json"),
    "the default certificate": ({**external({"certificate": {"use_default_certificate_config": True}}), "subject_token_type": "urn:ietf:params:oauth:token-type:mtls"}, "certificate"),
    "a program": (external({"executable": {"command": "/usr/local/bin/get-token --now", "timeout_millis": 5000}}), "/usr/local/bin/get-token"),
    "an address of the host's loopback": (external({"url": "http://127.0.0.1:8080/token"}), "127.0.0.1"),
    "the same by its name": (external({"url": "http://localhost:8080/token"}), "localhost"),
    "the same in IPv6": (external({"url": "http://[::1]:8080/token"}), "::1"),
    "an address and a file": (external({"url": "https://tokens.example.com/t", "file": "/home/user/subject-token"}), "/home/user/subject-token"),
    "nothing it says": (external({}), "external_account"),
    "another type": ({"type": "impersonated_service_account", "source_credentials": {}}, "impersonated_service_account"),
    "gdch": ({"type": "gdch_service_account", "project": "p"}, "gdch_service_account"),
    "no type": ({"hello": "there"}, "type"),
}
