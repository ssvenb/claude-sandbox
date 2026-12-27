"""A federated Google credential (USR-12..USR-14; ARCHITECTURE.md, A run's plan): one that holds no secret but says where one is, in further
files of the user's that are renewed while a run goes on (an hour's token, a certificate with its key). No container has them where they lie, so
whoever hands the credential on hands them on with it.

    found(data, env)      the Further files of the credentials file that holds `data`; None where it names none (a key, a login, one whose token a
                          URL gives). Unusable where no container can use it: a program gives its token, or a further file cannot be read
    reachable(data)       Unusable where a Google credential, of whichever type, names an address on the host's loopback, which no container reaches
    named(data, env)      the paths of those files, whether or not they are there: what the user's executor is to have mounted (USR-20)
    further.files         {path: what it holds}, each by the path the user's own files name it by
    further.versions      {path: its version as it was before it was read} (USR-09)
    further.placed(at)    (the credential, {name: what it holds}): the same with the files under `at`, each by a name of its own there, and the
                          credential and its certificate configuration naming them so

What of a credential names a file is Google's library's to say (google.auth.identity_pool): `credential_source.file`; the certificate
configuration, named or the default one, with the certificate and the key that one names; `trust_chain_path`."""
from __future__ import annotations

import copy
import json
import os
import shlex
from pathlib import Path

from common.host import Die, bare_url, on_loopback

from . import auth, config, scopes, versions

FILE_MAX = 1 << 20  # bytes of one
CONFIG = "certificate_config.json"  # in gcloud's directory, or where the variable says
CONFIG_VARIABLE = "GOOGLE_API_CERTIFICATE_CONFIG"


class Unusable(Exception):
    """Why no container can mint by the credential: the program, or the file, named."""


class Further:
    def __init__(self, credential: dict):
        self.credential = credential
        self.files: dict[str, bytes] = {}
        self.versions: dict = {}
        self.names: dict[str, str] = {}  # {path: its name under `at`}
        self.pairs: str | None = None  # the certificate configuration's path

    def read(self, path, name: str) -> bytes:
        if not isinstance(path, str) or not os.path.isabs(path):
            raise Unusable(f"it names the file {path!r}, which is no absolute path")
        if path not in self.files:
            version = versions.version(path)  # before it is read (USR-09)
            try:
                data = auth.read_file(Path(path), FILE_MAX)
            except OSError as e:
                raise Unusable(f"it names the file {path}, which cannot be read: {e.strerror} ({scopes.SEEN})") from None
            if data is None:
                raise Unusable(f"it names {path}, which is no file")
            self.files[path], self.versions[path], self.names[path] = data, version, name
        return self.files[path]

    def placed(self, at: str) -> tuple[bytes, dict[str, bytes]]:
        def there(path):
            return f"{at}/{self.names[path]}" if path in self.names else path
        credential, held = copy.deepcopy(self.credential), {self.names[p]: data for p, data in self.files.items()}
        source = credential["credential_source"]
        if "file" in source:
            source["file"] = there(source["file"])
        if self.pairs is not None:
            certificate = source["certificate"]
            certificate.pop("use_default_certificate_config", None)
            certificate["certificate_config_location"] = there(self.pairs)
            if certificate.get("trust_chain_path"):
                certificate["trust_chain_path"] = there(certificate["trust_chain_path"])
            pairs = _workload(self.files[self.pairs])
            if pairs is not None:
                found = json.loads(self.files[self.pairs])
                found["cert_configs"]["workload"] = {**pairs, **{k: there(pairs[k]) for k in ("cert_path", "key_path") if k in pairs}}
                held[self.names[self.pairs]] = json.dumps(found).encode()
        return json.dumps(credential).encode(), held


def _object(data: bytes) -> dict:
    try:
        found = json.loads(data)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def _workload(data: bytes) -> dict | None:
    """What a certificate configuration says of the workload's certificate; None where it says nothing of one."""
    found = _object(data).get("cert_configs")
    found = found.get("workload") if isinstance(found, dict) else None
    return found if isinstance(found, dict) else None


def found(data: bytes, env: dict) -> Further | None:
    credential = _object(data)
    source = credential.get("credential_source")
    if credential.get("type") != "external_account" or not isinstance(source, dict):
        return None
    if "executable" in source:
        command = source["executable"].get("command") if isinstance(source["executable"], dict) else None
        try:  # the program alone: its arguments are nobody's to read in a terminal's history
            program = shlex.split(command)[0]
        except (AttributeError, TypeError, ValueError, IndexError):
            program = "(none is named)"
        raise Unusable(f"it takes its token from the program {program}, which is on this machine alone and in no container")
    further = Further(credential)
    if source.get("file"):
        further.read(source["file"], "subject-token")
    certificate = source.get("certificate")
    if isinstance(certificate, dict):
        further.pairs = _certificates(certificate, env)
        pairs = _workload(further.read(further.pairs, "certificates.json")) or {}
        for key, name in (("cert_path", "certificate.pem"), ("key_path", "key.pem")):
            if pairs.get(key):
                further.read(pairs[key], name)
        if certificate.get("trust_chain_path"):
            further.read(certificate["trust_chain_path"], "trust-chain.pem")
    return further if further.files else None


def named(data: bytes, env: dict) -> list[str]:
    """The paths of the further files it names, whether or not each is there: as found() reads them."""
    credential = _object(data)
    source = credential.get("credential_source")
    if credential.get("type") != "external_account" or not isinstance(source, dict):
        return []
    names, certificate = [source.get("file")], source.get("certificate")
    if isinstance(certificate, dict):
        pairs = _certificates(certificate, env)
        names += [pairs, certificate.get("trust_chain_path")]
        try:
            its = _workload(auth.read_file(Path(pairs), FILE_MAX) or b"") or {}
        except (OSError, Die):
            its = {}
        names += [its.get("cert_path"), its.get("key_path")]
    return [n for n in names if isinstance(n, str) and os.path.isabs(n)]


def _certificates(certificate: dict, env: dict) -> str:
    """Where the certificate configuration is that a credential's `certificate` goes by."""
    return certificate.get("certificate_config_location") or str(config.expanded(env, env.get(CONFIG_VARIABLE) or f"{config.gcloud_dir(env)}/{CONFIG}"))


def reachable(data: bytes) -> None:
    def texts(value):
        for one in value.values() if isinstance(value, dict) else value if isinstance(value, list) else ():
            yield from [one] if isinstance(one, str) else texts(one)
    for text in texts(_object(data)):
        if text.lstrip().lower().startswith(("http://", "https://")) and on_loopback(text):
            raise Unusable(f"it names {'/'.join(bare_url(text).split('/')[:3])}, an address on this machine's loopback, which no container reaches: have what "
                           "listens there listen on an address of Docker's bridge too, and name it as host.docker.internal")


def refused(whose: str, why: Unusable) -> Die:
    """USR-14."""
    return Die(f"{whose}: this Google credential does not work in a run: {why}.")
