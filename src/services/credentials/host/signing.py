"""Layer 3, the credentials service, host side: the sandbox as its own identity provider at Google (AUTH-37 to AUTH-46, SEC-140): its key pair, one or, while the user changes
it, two; its issuer; the provider that the user has registered; and the tokens signed with it. All of it is one record of the collection `signing`, but for the
tokens, which are in memory alone.

    identity = Identity(kept)
    identity.shown(entries)          what the web UI shows (public halves alone): {issuer, provider, key_sets, subjects}
    identity.register(name)          the provider's name kept (AUTH-38); Error naming what is wrong with it
    identity.new_key()               a second key made, in place of a second there was (AUTH-45)
    identity.went_over()             the second key the only one from now on (AUTH-46)
    identity.token(entry)            {provider, token} signed for the entry, the one there is where it was signed less than RENEWED ago; {why} where nothing is (AUTH-40)
    identity.tried(entry)            the same signed anew with the second key, for the check before the change
    identity.due(entry)              whether the token there is of it is to be signed anew
    identity.number(entry)           another once another token was signed for it

A token is of an entry's name and nothing else that who asks could say."""
from __future__ import annotations

import base64
import itertools
import re
import secrets
import threading
import time

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from services.interface.wire import Error

COLLECTION = {"signing": ("record", 1)}
AT = {"collection": "signing", "key": ["identity"]}
BITS = 2048
LASTS, EARLIER = 3600, 60  # seconds a token holds from its signing on, and its time of issue lies back: Google takes none from the future
RENEWED = 1800  # seconds after which an entry that is watched has another
SUBJECT = re.compile(r"[A-Za-z0-9._-]{1,127}")
FORM = "projects/<number>/locations/global/workloadIdentityPools/<pool>/providers/<provider>"
NAME = r"[a-z0-9-]+"
PARTS = (("projects", None), ("the project's number", r"[0-9]+"), ("locations", None), ("global", None), ("workloadIdentityPools", None),
         ("the pool's name", NAME), ("providers", None), ("the provider's name", NAME))


def provider_fault(name: str) -> str:
    """AUTH-38: what is wrong with a provider's name; "" for nothing."""
    parts = name.split("/")
    for n, (what, form) in enumerate(PARTS):
        part = parts[n] if n < len(parts) else None
        if part is None:
            return f"it ends before {what!r}"
        if form is None and part != what:
            return f"it has {part!r} where {what!r} belongs"
        if form is not None and not re.fullmatch(form, part):
            before = parts[n - 1]
            return f"it has {part!r} after {before!r}, where {what} belongs" + (" (not its ID)" if n == 1 else "")
    return f"it has {'/'.join(parts[len(PARTS):])!r} after the provider's name" if len(parts) > len(PARTS) else ""


def _made() -> dict:
    key = rsa.generate_private_key(public_exponent=65537, key_size=BITS)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode()
    return {"kid": secrets.token_hex(8), "made": int(time.time()), "private": pem}


def _public(key: dict) -> dict:
    """The public half as a JSON Web Key."""
    numbers = serialization.load_pem_private_key(key["private"].encode(), None).public_key().public_numbers()
    text = lambda n: base64.urlsafe_b64encode(n.to_bytes((n.bit_length() + 7) // 8, "big")).rstrip(b"=").decode()  # noqa: E731
    return {"kty": "RSA", "use": "sig", "alg": "RS256", "kid": key["kid"], "n": text(numbers.n), "e": text(numbers.e)}


class Identity:
    def __init__(self, kept):
        self.kept = kept  # the storage port's answer (Service.kept)
        self.lock = threading.RLock()
        self.tokens: dict[str, tuple] = {}  # entry: (its token, when it was signed, its number)
        self.numbers = itertools.count(time.time_ns())  # never one that a daemon before this gave
        found = kept("record.get", **AT)
        if found is None:
            self._keep({"issuer": f"https://{secrets.token_hex(16)}.claude-sandbox.invalid", "provider": None, "keys": [_made()]})
        else:
            self.record = found["value"]

    def _keep(self, record: dict) -> None:
        self.kept("record.put", **AT, value=record)
        self.record = record

    def shown(self, entries) -> dict:
        """`entries`: the names of those on the sandbox's own identity, once a provider is registered."""
        with self.lock:
            public = [_public(key) for key in self.record["keys"]]
            sets = [{"keys": public}, *([{"keys": public[1:]}] if len(public) > 1 else [])]
            return {"issuer": self.record["issuer"], "provider": self.record["provider"], "key_sets": sets,
                    "subjects": {name: name if SUBJECT.fullmatch(name) else None for name in entries} if self.record["provider"] else {}}

    def register(self, name: str) -> None:
        if fault := provider_fault(name):
            raise Error("bad_request", f"{name!r} is no provider's name: {fault}. It has the form {FORM}")
        with self.lock:
            self._keep({**self.record, "provider": name})
            self._sign_all()

    def new_key(self) -> None:
        with self.lock:
            self._keep({**self.record, "keys": [self.record["keys"][0], _made()]})

    @property
    def has_second(self) -> bool:
        return len(self.record["keys"]) > 1

    def went_over(self) -> None:
        with self.lock:
            self._keep({**self.record, "keys": self.record["keys"][1:]})
            self._sign_all()

    def _sign_all(self) -> None:
        """Each token that was given out is another at once."""
        for entry in list(self.tokens):
            self.token(entry, anew=True)

    def _unsigned(self, entry: str) -> str:
        """Why nothing is signed for it."""
        if not self.record["provider"]:
            return "the sandbox is not registered with Google"
        return "" if SUBJECT.fullmatch(entry) else "its name can be no subject at Google (1 to 127 letters, digits, '.', '_' and '-'): it needs another name, or a credential file of its own"

    def _signed(self, entry: str, key: dict) -> str:
        now = int(time.time())
        return jwt.encode({"iss": self.record["issuer"], "sub": entry, "aud": f"https://iam.googleapis.com/{self.record['provider']}", "iat": now - EARLIER, "exp": now + LASTS},
                          key["private"], algorithm="RS256", headers={"kid": key["kid"]})

    def token(self, entry: str, anew: bool = False) -> dict:
        with self.lock:
            if why := self._unsigned(entry):
                return {"why": why}
            if anew or self.due(entry):
                self.tokens[entry] = (self._signed(entry, self.record["keys"][0]), time.time(), next(self.numbers))
            return {"provider": self.record["provider"], "token": self.tokens[entry][0]}

    def tried(self, entry: str) -> dict:
        with self.lock:
            return {"why": why} if (why := self._unsigned(entry)) else {"provider": self.record["provider"], "token": self._signed(entry, self.record["keys"][1])}

    def due(self, entry: str) -> bool:
        with self.lock:
            return entry not in self.tokens or not 0 <= time.time() - self.tokens[entry][1] < RENEWED

    def number(self, entry: str):
        with self.lock:
            return self.tokens[entry][2] if entry in self.tokens else None
