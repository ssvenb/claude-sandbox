"""What the driver interface keeps (interfaces/driver/host/kept.py), and the user's settings (settings.py), for a unit test that runs no service daemon."""
import base64
import json
import os

import pytest

from interfaces.driver.host import kept, settings
from interfaces.service.host.client import Error
from orchestration.host import PortError
from orchestration.host.storage import Storage
from services.sandbox.host.daemon import DRIVERS
from support import entered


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


class _Asking:
    asked: list = []  # what each asked for

    def __init__(self, env=None):
        self.env = dict(os.environ if env is None else env)

    def _ask(self, **what):
        self.asked.append(what)
        said = entered.asked(self.env, json.loads(json.dumps(what)))
        if "error" in said:
            raise Error(said["error"]["kind"], said["error"]["message"])
        return said["ok"]


class Settings(_Asking):
    """The service client's Settings, answered by the job `settings` in this process, on the directory that stands in for the services (entered.py): what is asked and
    answered through JSON, as over the wire, each refusal the client's Error."""

    def read(self, what):
        return self._ask(read=what)

    def save(self, what, value):
        self._ask(save=what, value=value)

    def remove(self, what):
        self._ask(remove=what)


class Credentials(_Asking):
    """The same of the service client's Credentials, for the authentications."""

    def read(self):
        return self._ask(read="auth")

    def save(self, entries):
        self._ask(save="auth", value=entries)

    def save_file(self, entry, field, data):
        self._ask(file=[entry, field], data=base64.b64encode(data).decode())

    def remove_file(self, entry, field):
        self._ask(remove=f"file:{entry}/{field}")


@pytest.fixture
def settings_here(monkeypatch):
    """settings.py asks Settings and Credentials above: no daemon and no executor, the settings of the env it is handed."""
    monkeypatch.setattr(settings, "Settings", Settings)
    monkeypatch.setattr(settings, "Credentials", Credentials)
    monkeypatch.setattr(_Asking, "asked", [])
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
