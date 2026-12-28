"""src/interfaces/driver/host/entered.py: what the user has entered, asked once of the services that keep it, stood in for."""
import pytest

from interfaces.driver.host import entered

ASKED = entered.of  # the product's own, before a test has a directory in the place of the services (conftest.py)


def test_USR_02_the_services_are_asked_as_this_process_knows_them_whatever_environment_a_run_is_worked_out_with(services_home, stand_in, monkeypatch):
    """Regression: a run started with run.sh was worked out by asking at the addresses, and with the token in the HOME, of the terminal's environment: it names none, and no run started."""
    stand_in("sandbox", lambda request: {"ok": {"held": {"project:p": {"group": "g"}}, "versions": {"project:p": 1}}})
    stand_in("credentials", lambda request: {"ok": {"entries": {"k": {"type": "t"}}, "files": {}, "versions": {}} if request["op"] == "entered" else {"entry": {"type": "t"}, "files": {}, "version": 2}})
    monkeypatch.setattr("os.environ", dict(services_home.env))
    for terminals in ({"PATH": "/usr/bin", "HOME": "/home/of-the-user"}, {}):
        monkeypatch.setattr(entered, "_now", None)
        now = ASKED(terminals)
        assert now.projects == ["p"] and now.entries == {"k": {"type": "t"}} and now.authentication("k")["version"] == 2


@pytest.fixture(autouse=True)
def _nothing_asked_yet(monkeypatch, entered_here):
    monkeypatch.undo()
    monkeypatch.setattr(entered, "_now", None)
