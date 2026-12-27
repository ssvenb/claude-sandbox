"""What the driver interface keeps (interfaces/driver/host/kept.py), and the user's settings (settings.py), for a unit test that runs no service daemon."""
import base64
import json
import os

import pytest

from interfaces.driver.host import kept, settings, settings_job
from interfaces.service.host.client import Error
from orchestration.host import PortError
from orchestration.host.storage import Storage
from services.sandbox.host.daemon import DRIVERS


class Records:
    """The service client's Records, asking the storage port of `env`'s HOME in this process, as the sandbox
    service's daemon does: each value through JSON, as over the wire, each refusal the client's Error."""

    def __init__(self, env=None):
        self.store = Storage("sandbox", DRIVERS, env)

    def _ask(self, op, collection, expect=(), **fields):
        try:
            return self.store.ask(op, {"collection": collection, **fields, **({"expect": expect[0]} if expect else {})})
        except PortError as e:
            raise Error(e.kind, e.message) from None

    def get(self, collection, key):
        return self._ask("record.get", collection, key=[key])

    def list(self, collection):
        return self._ask("record.list", collection)

    def put(self, collection, key, value, *expect):
        return self._ask("record.put", collection, expect, key=[key], value=json.loads(json.dumps(value)))

    def remove(self, collection, key, *expect):
        return self._ask("record.remove", collection, expect, key=[key])

    swept = False  # whether another sweep holds it

    def sweep(self):
        if self.swept:
            raise Error("conflict", "another sweep of the kept runs is running")
        return open("/dev/null")  # something to close


@pytest.fixture
def records_here(monkeypatch):
    """kept.py asks Records above: no daemon, the records under the HOME of the env it is handed."""
    monkeypatch.setattr(kept, "Records", Records)
    return Records


class Settings:
    """The service client's Settings, answered by the job `settings` in this process, in the settings directory of `env`: what is asked and
    answered through JSON, as over the wire, each refusal the client's Error."""
    asked: list = []  # what each asked for

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)

    def _ask(self, **what):
        self.asked.append(what)
        said = json.loads(json.dumps(settings_job.answer(self.env, json.loads(json.dumps(what)))))
        if "error" in said:
            raise Error(said["error"]["kind"], said["error"]["message"])
        return said["ok"]

    def read(self, what):
        return self._ask(read=what)

    def save(self, what, value):
        self._ask(save=what, value=value)

    def save_file(self, entry, field, data):
        self._ask(file=[entry, field], data=base64.b64encode(data).decode())

    def remove(self, what):
        self._ask(remove=what)


@pytest.fixture
def settings_here(monkeypatch):
    """settings.py asks Settings above: no daemon and no executor, the settings of the env it is handed."""
    monkeypatch.setattr(settings, "Settings", Settings)
    monkeypatch.setattr(Settings, "asked", [])
    return Settings


def keep(env, run_id, record: dict) -> None:
    """The run's record made `record`, whatever it was."""
    kept.change_run(env, run_id, lambda _: record)


def put_beside(home, run_id: str, record: dict | None) -> None:
    """The run's record in `home`, `record` (None: none), whether or not the sandbox service answers there: put
    through the storage port beside it, as run.sh's would be."""
    store = Storage("sandbox", DRIVERS, {"HOME": str(home)})
    at = {"collection": kept.RECORDS, "key": [run_id]}
    store.ask("record.remove", at) if record is None else store.ask("record.put", {**at, "value": record})
