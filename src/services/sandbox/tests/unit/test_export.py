"""src/services/sandbox/host/export.py, as root's program runs it beside the daemon (CFG-31)."""
import json
import os
import subprocess
import sys
from pathlib import Path

from orchestration.host.storage import Storage
from services.sandbox.host import settings

PROGRAM = Path(settings.__file__).with_name("export.py")


def exported(home) -> dict:
    done = subprocess.run([sys.executable, str(PROGRAM)], env={"HOME": str(home), "PATH": os.environ["PATH"]}, capture_output=True, text=True, check=True)
    assert done.stderr == ""
    return json.loads(done.stdout)


def test_CFG_31_the_settings_are_given_as_they_are_kept_each_by_its_name(tmp_path):
    assert exported(tmp_path) == {"ok": {"settings": {}, "roles": {}, "groups": {}, "projects": {}}} and not list(tmp_path.iterdir()), "it made something"
    store = Storage("sandbox", settings.COLLECTION, {"HOME": str(tmp_path)})
    its = {"system": {"groups": ["g"]}, "roles": {"r": {"briefing": "é — $HOME"}}, "group:g": {"a": 1}, "project:my project": {"group": "g"}, "project:müller": {"group": "g"}}
    for name, value in its.items():
        store.ask("record.put", {"collection": "settings", "key": [settings.key_of(name)], "value": value})
    assert exported(tmp_path) == {"ok": {"settings": its["system"], "roles": its["roles"], "groups": {"g": {"a": 1}}, "projects": {"my project": {"group": "g"}, "müller": {"group": "g"}}}}
