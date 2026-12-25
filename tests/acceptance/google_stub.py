"""A federated Google credential and the Google that takes it (REQUIREMENTS.md › A run's plan and the user's own files: USR-12, USR-13, USR-14; TOK-28; UPX-13): Google's
own library reads the credential, so what is checked is that it finds the files it names, wherever they were put for it.

    google = Google()                its security token service, over HTTP at an address of this machine that is not loopback's (USR-14, CPX-10): each token it gives says
                                     which subject it was asked for (`token_of(subject)`), and `.subjects` has each; `lifetime`: a token's, in seconds
    Federated(kind, folder, google)  such a credential, with the files it names in `folder`, one of KINDS: `.credential` its JSON text; `.files` {path: what it holds} of the further files; `.subject()` what
                                     it proves itself with now; `.renew()` its token, or its certificate and key, are others from now on, each file replaced in one step"""
from __future__ import annotations

import base64
import datetime
import hashlib
import http.server
import json
import os
import threading
import urllib.parse
from pathlib import Path

from acceptance.services import reachable

KINDS = ("a-token-file", "a-named-certificate", "the-default-certificate", "an-impersonating-one")


def token_of(subject: str) -> str:
    return f"ya29.for-{hashlib.sha256(subject.encode()).hexdigest()[:24]}"


class Google(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, lifetime: int = 3600):
        self.subjects, self.lifetime = [], lifetime
        super().__init__((reachable(), 0), self.Handler)
        self.url = "http://%s:%s" % self.server_address[:2]
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.shutdown()
        self.server_close()

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if self.path.endswith(":generateAccessToken"):  # a service account's, for who holds a federated token: that one, handed on
                until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=self.server.lifetime)
                said = {"accessToken": self.headers["Authorization"].removeprefix("Bearer "), "expireTime": until.strftime("%Y-%m-%dT%H:%M:%SZ")}
            else:
                form = dict(urllib.parse.parse_qsl(body))
                subject = form.get("subject_token", "")
                self.server.subjects.append(subject)
                said = {"access_token": token_of(subject), "issued_token_type": "urn:ietf:params:oauth:token-type:access_token", "token_type": "Bearer",
                        "expires_in": self.server.lifetime}
            data = json.dumps(said).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)


def certificate(name: str) -> tuple[str, str]:
    """A certificate of its own for `name`, and its key (PEM)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.datetime.now(datetime.timezone.utc)
    who = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    made = (x509.CertificateBuilder().subject_name(who).issuer_name(who).public_key(key.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=2)).sign(key, hashes.SHA256()))
    return (made.public_bytes(serialization.Encoding.PEM).decode(),
            key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()).decode())


def der(pem: str) -> str:
    return "".join(pem.strip().splitlines()[1:-1])


class Federated:
    def __init__(self, kind: str, folder: Path, google: Google):
        """`folder`: of the further files; it is gcloud's directory (CLOUDSDK_CONFIG) too, where a default certificate configuration is looked for."""
        self.kind, self.folder = kind, Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        base = {"type": "external_account", "audience": "//iam.googleapis.com/projects/1/locations/global/workloadIdentityPools/pool/providers/host", "token_url": f"{google.url}/v1/token"}
        self.token, self.cert, self.key, self.chain = (self.folder / n for n in ("subject-token", "leaf.pem", "leaf.key", "chain.pem"))
        self.config = self.folder / ("certificate_config.json" if kind == "the-default-certificate" else "certificates.json")
        if "certificate" in kind:
            (self.root, _) = certificate("the root")
            how = {"use_default_certificate_config": True} if kind == "the-default-certificate" else {"certificate_config_location": str(self.config)}
            found = {**base, "subject_token_type": "urn:ietf:params:oauth:token-type:mtls", "credential_source": {"certificate": {**how, "trust_chain_path": str(self.chain)}}}
            self._put(self.config, json.dumps({"cert_configs": {"workload": {"cert_path": str(self.cert), "key_path": str(self.key)}}}))
            self._put(self.chain, self.root)
        else:
            found = {**base, "subject_token_type": "urn:ietf:params:oauth:token-type:jwt", "credential_source": {"file": str(self.token)}}
            if kind == "an-impersonating-one":  # not `impersonated_service_account`, whose `source_credentials` Google's library takes no federated one for
                found["service_account_impersonation_url"] = f"{google.url}/v1/projects/-/serviceAccounts/sa@p.iam.gserviceaccount.com:generateAccessToken"
        self.credential = json.dumps(found)
        self.renew()

    @staticmethod
    def _put(path: Path, text: str) -> None:
        beside = path.with_name(path.name + ".new")
        beside.write_text(text)
        beside.chmod(0o600)
        os.replace(beside, path)

    def renew(self) -> None:
        if "certificate" in self.kind:
            cert, key = certificate("the leaf")
            self._put(self.key, key)
            self._put(self.cert, cert)
        else:
            self._put(self.token, f"subject-{os.urandom(12).hex()}")

    @property
    def files(self) -> dict:
        paths = (self.config, self.cert, self.key, self.chain) if "certificate" in self.kind else (self.token,)
        return {str(p): p.read_text() for p in paths}

    @property
    def secret(self) -> str:
        """What of the further files is a secret: a word of the key, or the token."""
        return self.key.read_text().splitlines()[2] if "certificate" in self.kind else self.token.read_text()

    def subject(self) -> str:
        return json.dumps([der(self.cert.read_text()), der(self.root)]) if "certificate" in self.kind else self.token.read_text()


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()
