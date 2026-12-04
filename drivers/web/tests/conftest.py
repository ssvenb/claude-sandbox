"""The web server's tests: each with sessions of its own."""
import pytest
from infra import paths


@pytest.fixture(autouse=True)
def session_folders(tmp_path, monkeypatch):
    """Where sessions' holders keep their sockets and output: one place per test."""
    monkeypatch.setattr(paths, "STATE", tmp_path / "state")
    return tmp_path / "state"
