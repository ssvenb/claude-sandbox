"""src/services/credentials/host/credentials.py: a run's credentials, refreshed for the life of the
run: its rounds, on the wall clock (registering and the first minting: test_credentials.py)."""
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


def test_the_refresher_follows_the_wall_clock(run, monkeypatch):
    """A host suspended between two looks (the clock jumps past the deadline): each look finds the
    credential due, a failed mint is tried again at the next."""
    monkeypatch.setattr(credentials, "TICK", 0.01)
    now = [1000.0]

    def clock():
        now[0] += 61
        return now[0]
    minted = iter(["one", RuntimeError("flaky"), "two", "three"])

    def mint():
        value = next(minted, "three")
        if isinstance(value, Exception):
            raise value
        return value
    run.entries = [("tok", 60, mint, "P")]
    thread = threading.Thread(target=run.refresh, args=(clock,), daemon=True)
    thread.start()
    for _ in range(500):
        if (run.directory / "tok").exists() and (run.directory / "tok").read_text() == "three":
            break
        threading.Event().wait(0.01)
    run.stopped.set()
    thread.join(5)
    log = run.log.read_text()
    assert (run.directory / "tok").read_text() == "three"
    assert "refreshed tok" in log and "could not refresh tok; retrying in a minute (flaky)" in log


WARNS = '''
import sys
def mint():
    print("⚠️  lacks checks: read", file=sys.stderr, flush=True)  # as token-auth says what its minter warned of
    return "t"
def register(api):
    api.on_start(lambda run: (run.register_credential("tok", 60, mint), run.register_credential("other", 60, lambda: "t")))
'''


def test_what_a_successful_mint_says_is_shown_at_startup(sb):
    """#166: what a first mint says besides its credential (mint.py's warning that the App lacks
    permissions) reaches the user at startup, once, and not only the refresh log."""
    root = sb.tmp / "plugins"
    (root / "warns").mkdir(parents=True)
    (root / "warns/plugin.json").write_text('{"title": "warns"}')
    (root / "warns/plugin.py").write_text(WARNS)
    sb.roots(plugins_dir=root)
    seen = []
    run = sb.stage(lambda stage: seen.append(sorted(p.name for p in stage.spec.state[credentials.DIRECTORY][0].iterdir())),
                   plugins="warns").ok()
    assert run.err.count("⚠️  lacks checks: read") == 1
    assert seen == [["other", "tok"]]  # both minted by then: before the container (and its TUI) starts
