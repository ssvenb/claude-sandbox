"""src/services/credentials/host/credentials.py: a plugin.py's credentials, refreshed for the life of
the run (minting them in the run's host stage is the plugin interface's tests')."""
import threading

import pytest

from services.credentials.host import credentials


@pytest.fixture
def run(tmp_path):
    """A run's Credentials, its directory and log made, as its start() leaves them."""
    made = credentials.Credentials(helpers=None)
    made.directory, made.log = tmp_path / "credentials", tmp_path / "refresh.log"
    made.directory.mkdir()
    return made


def test_a_credential_is_minted_again_once_its_interval_is_up(run):
    minted = iter(["one", "two"])
    run.entries = [("tok", 120, lambda: next(minted), "P"), ("other", 600, lambda: "never yet", "P")]
    due = {"tok": 1120, "other": 1600}
    run.refresh_due(due, 1060)
    assert not (run.directory / "tok").exists()
    run.refresh_due(due, 1120)
    assert (run.directory / "tok").read_text() == "one" and (run.directory / "tok").stat().st_mode & 0o777 == 0o644
    assert due == {"tok": 1240, "other": 1600}
    run.refresh_due(due, 1240)
    assert (run.directory / "tok").read_text() == "two" and not (run.directory / "other").exists()
    assert run.log.read_text().count("refreshed tok") == 2


@pytest.mark.parametrize("mint, why", [(lambda: 1 / 0, "division by zero"), (lambda: "", "it minted nothing"),
                                       (lambda: None, "it minted nothing")])
def test_a_failed_refresh_keeps_the_last_one_and_is_tried_again_at_the_next_look(run, mint, why):
    run.entries = [("tok", 60, mint, "P")]
    (run.directory / "tok").write_text("old")
    due = {"tok": 1000}
    run.refresh_due(due, 1000)
    assert (run.directory / "tok").read_text() == "old" and due == {"tok": 1000} and not list(run.directory.glob(".*"))
    assert f"could not refresh tok; retrying in a minute ({why})" in run.log.read_text()


def test_bytes_are_a_credential_too(run):
    credentials.mint_into(run.directory, "key", lambda: b"\x00\x01")
    assert (run.directory / "key").read_bytes() == b"\x00\x01"


def test_the_refresher_stops_with_the_run_or_its_directory(run, monkeypatch):
    monkeypatch.setattr(credentials, "TICK", 0.01)
    run.entries = [("tok", 60, lambda: "x", "P")]
    thread = threading.Thread(target=run.refresh, daemon=True)
    thread.start()
    run.stopped.set()
    thread.join(5)
    assert not thread.is_alive()
    run.stopped.clear()
    thread = threading.Thread(target=run.refresh, daemon=True)
    thread.start()
    run.directory.rmdir()
    thread.join(5)
    assert not thread.is_alive()
