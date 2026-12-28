"""src/services/credentials/host/export.py, as root's program runs it beside the daemon (CFG-31)."""
import base64
import json
import os
import subprocess
import sys
from pathlib import Path

from orchestration.host.storage import Storage
from services.credentials.host import authentications

PROGRAM = Path(authentications.__file__).with_name("export.py")


def exported(home) -> dict:
    done = subprocess.run([sys.executable, str(PROGRAM)], env={"HOME": str(home), "PATH": os.environ["PATH"]}, capture_output=True, text=True, check=True)
    assert done.stderr == ""
    return json.loads(done.stdout)


def test_CFG_31_the_authentications_are_given_with_their_secrets_and_files_and_nothing_of_the_signing_key(tmp_path):
    assert exported(tmp_path) == {"ok": {"authentications": {}, "authentication-files": {}}} and not list(tmp_path.iterdir()), "it made something"
    store = Storage("credentials", authentications.COLLECTIONS, {"HOME": str(tmp_path)})
    entries = {"a b": {"type": "t", "key": "s3cret"}, "app": {"type": "app"}}
    store.ask("record.put", {**authentications.ENTRIES, "value": entries})
    store.ask("blob.put", {"collection": "authentication-files", "key": ["app", "privateKeyFile"], "data": b"\xff\0key"})
    store.ask("record.put", {**authentications.NOTES, "value": {"app": {"privateKeyFile": {"kind": "x", "size": 5, "modified": 1}}}})
    store.ask("record.put", {"collection": "signing", "key": ["identity"], "value": {"issuer": "of-this-machine"}})
    assert exported(tmp_path) == {"ok": {"authentications": entries, "authentication-files": {"app": {"privateKeyFile": base64.b64encode(b"\xff\0key").decode()}}}}


def test_CFG_31_a_file_whose_content_is_gone_is_not_exported_as_an_empty_one(tmp_path):
    """Regression: the note of it alone made it `""`, which no import takes."""
    store = Storage("credentials", authentications.COLLECTIONS, {"HOME": str(tmp_path)})
    store.ask("record.put", {**authentications.NOTES, "value": {"app": {"privateKeyFile": {"kind": "x", "size": 5, "modified": 1}}}})
    assert exported(tmp_path) == {"ok": {"authentications": {}, "authentication-files": {}}}
