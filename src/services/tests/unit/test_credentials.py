"""src/services/credentials/host/credentials.py: short-lived credentials, registered by a plugin's or
an agent's host hook, minted once every host stage is done, refreshed for the life of the run and
mounted read-only at /run/credentials (the refresher's rounds: test_credentials_py.py)."""
import os
import threading

import pytest

from services.credentials.host import credentials
from services.sandbox.host.spec import Helpers, Refused
from services.sandbox.host.stage import Stage


@pytest.fixture
def stage(tmp_path):
    """A run's stage, its TMPDIR the test's; finished after."""
    s = Stage({"TMPDIR": str(tmp_path)})
    yield s
    s.finish()


def helpers(stage, who="Plugin 'demo'"):
    return Helpers(stage.spec, who, stage.env)


@pytest.mark.parametrize("name, interval, mint, message", [
    ("Bad_Name", 60, lambda: "t", "credential name 'Bad_Name' must be lowercase letters, digits, '.' and '-'."),
    (".hidden", 60, lambda: "t", "must be lowercase letters"),
    ("tok", 59, lambda: "t", "credential 'tok' needs a refresh interval of at least 60 seconds."),
    ("tok", "60", lambda: "t", "at least 60 seconds"),
    ("tok", True, lambda: "t", "at least 60 seconds"),
    ("tok", 60, "mint", "credential 'tok' names 'mint', which is not a function."),
])
def test_register_credential_validates_naming_the_caller(stage, name, interval, mint, message):
    with pytest.raises(Refused) as refused:
        credentials.register_credential(helpers(stage), name, interval, mint)
    assert str(refused.value).startswith("Plugin 'demo': credential") and message in str(refused.value)
    assert stage.spec.afters == [] and stage.spec.entries == []


def test_minting_replaces_the_file_and_a_failure_keeps_the_old_one(tmp_path):
    credentials.mint_into(tmp_path, "tok", lambda: "fresh")
    for bad in (lambda: 1 / 0, lambda: "", lambda: None):
        with pytest.raises(Exception):
            credentials.mint_into(tmp_path, "tok", bad)
    assert (tmp_path / "tok").read_text() == "fresh" and os.listdir(tmp_path) == ["tok"]


def test_no_credentials_means_no_mount(stage):
    stage.after_host_stages()
    assert stage.spec.entries == [] and stage.spec.state == {}


def test_credentials_are_minted_after_the_host_stages_and_mounted_read_only(stage, capsys):
    """Registering is all there is to it: the first registration has them all minted once every host
    stage is done, with what a later stage set by then; the directory goes with the run."""
    env, h = {"LATER": "early"}, helpers(stage)
    credentials.register_credential(h, "one", 60, lambda: f"t-{env['LATER']}")
    credentials.register_credential(helpers(stage, "Agent 'a'"), "two", 3600, lambda: b"bytes")
    assert len(stage.spec.afters) == 1 and stage.spec.entries == []
    env["LATER"] = "late"
    stage.after_host_stages()
    directory, log = credentials.credentials_dir(h)
    root = directory.parent
    assert stage.spec.entries == [f"mount:ro:/run/credentials:{directory}"]
    assert (directory / "one").read_text() == "t-late" and (directory / "two").read_bytes() == b"bytes"
    assert [oct(p.stat().st_mode & 0o777) for p in (root, directory, directory / "one")] == ["0o700", "0o700", "0o644"]
    assert log == root / "refresh.log" and log.exists()
    assert f"🔑 Credentials: one two (refresh log: {log})" in capsys.readouterr().out
    stage.finish()
    assert not root.exists(), "the credentials dir outlived the run"


def test_the_runs_directory_is_made_once_in_its_tmpdir(stage, tmp_path):
    h = helpers(stage)
    first = credentials.credentials_dir(h)
    assert credentials.credentials_dir(helpers(stage, "Plugin 'other'")) == first
    assert first[0].parent.parent == tmp_path and first[0].parent.name.startswith("sandbox-credentials-")
    assert len(stage.spec.entries) == 1 and len(stage.spec.exits) == 1


def test_a_credential_that_cannot_be_minted_stops_the_run_naming_who_registered_it(stage):
    credentials.register_credential(helpers(stage, "Plugin 'first'"), "ok", 60, lambda: "t")
    credentials.register_credential(helpers(stage, "Plugin 'keyless'"), "tok", 60,
                                    lambda: (_ for _ in ()).throw(RuntimeError("no key here")))
    with pytest.raises(Refused, match="Plugin 'keyless': Could not mint credential 'tok':\nno key here"):
        stage.after_host_stages()


def test_the_refresher_runs_beside_the_stage_and_stops_with_the_run(stage, monkeypatch):
    monkeypatch.setattr(credentials, "TICK", 0.01)
    minted = []
    credentials.register_credential(helpers(stage), "tok", 60, lambda: minted.append(1) or "t")
    stage.after_host_stages()
    [refresher] = [t for t in threading.enumerate() if t.name == "credentials"]
    assert refresher.daemon  # nothing it does keeps the run's process (PLG-42)
    stage.finish()
    refresher.join(5)
    assert not refresher.is_alive() and minted == [1]
