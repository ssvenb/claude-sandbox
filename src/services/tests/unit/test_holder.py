"""src/services/sandbox/host/holder.py's record(): how a session's process ended, written so that no
reader ever finds it half there (WEB-240)."""
import pytest

from services.sandbox.host import holder


def test_the_exit_code_is_recorded_whole_and_nothing_else_is_left_beside_it(tmp_path):
    (tmp_path / "exit").write_text("")  # what a holder killed mid-write used to leave
    holder.record(tmp_path, 7)
    assert [p.name for p in tmp_path.iterdir()] == ["exit"] and (tmp_path / "exit").read_text() == "7"


def test_a_holder_killed_before_its_exit_file_is_in_place_leaves_none_at_all(tmp_path, monkeypatch):
    """Killed between writing and moving it into place: no DIR/exit, never an empty one."""
    def killed(src, dst):
        raise KeyboardInterrupt
    monkeypatch.setattr(holder.os, "replace", killed)
    with pytest.raises(KeyboardInterrupt):
        holder.record(tmp_path, 3)
    assert not (tmp_path / "exit").exists()
