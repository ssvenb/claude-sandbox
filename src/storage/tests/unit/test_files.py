"""src/storage/files.py, the storage port's file backend: what is its own to do beside what the port guarantees
(the contract test's) and where each item lies (the port's acceptance tests)."""
import fcntl
import os
import threading

import pytest

import storage
from storage import files

KEEPS = {"things": ("record", 1), "pairs": ("record", 2), "lines": ("log", 1), "runs": ("record", 1), "homes": ("record", 1)}


@pytest.fixture
def backend(tmp_path):
    return files.Backend("agent", KEEPS, {"HOME": str(tmp_path)})


@pytest.fixture
def top(tmp_path):
    return tmp_path / ".local/state/claude-sandbox"


def test_with_its_last_item_goes_a_directory_named_after_a_key_and_no_other(backend, top):
    for collection, key in (("runs", ["r"]), ("homes", ["r"]), ("pairs", ["a", "b"])):
        backend.record_put(collection, key, b"1")
    assert backend.record_remove("runs", ["r"]) and (top / "agent/runs/r/home.json").is_file()
    assert backend.record_remove("homes", ["r"]) and backend.record_remove("pairs", ["a", "b"])
    assert sorted(str(p.relative_to(top)) for p in top.rglob("*")) == ["agent", "agent/pairs", "agent/runs"]


def test_a_directory_that_holds_something_else_stays_with_it(backend, top):
    backend.record_put("runs", ["r"], b"1")
    (top / "agent/runs/r/sockets").mkdir()
    assert backend.record_remove("runs", ["r"]) and (top / "agent/runs/r/sockets").is_dir()


def test_what_a_killed_put_left_is_no_item_and_goes_with_the_item(backend, top):
    backend.record_put("runs", ["r"], b"1")
    (top / "agent/runs/r/.run.json.put").write_bytes(b"half")
    assert [key for key, _ in backend.record_list("runs", [])] == [["r"]]
    assert backend.record_remove("runs", ["r"]) and not (top / "agent/runs/r").exists()


def test_a_directory_another_is_changing_something_in_is_left_to_it(tmp_path, top):
    """Its lock held, as by a put on the way: it is not removed from under it."""
    entries = files.Backend("plugin-data", {"run-entries": ("log", 3)}, {"HOME": str(tmp_path)})
    entries.log_put("run-entries", ["p", "r", "k"], b"1")
    run = top / "plugin-data/runs/r"
    fd = os.open(run, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    try:
        assert entries.log_remove("run-entries", ["p", "r", "k"]) and list(run.iterdir()) == []
    finally:
        os.close(fd)
    entries.log_put("run-entries", ["p", "r", "k"], b"1")
    assert entries.log_remove("run-entries", ["p", "r", "k"]) and not run.exists()


def test_a_put_whose_directory_goes_as_it_waits_for_its_lock_makes_it_anew(backend, top):
    backend.record_put("runs", ["r"], b"1")
    folder = top / "agent/runs/r"
    fd = os.open(folder, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    putting = threading.Thread(target=backend.record_put, args=("runs", ["r"], b"2"))
    putting.start()
    putting.join(0.2)
    assert putting.is_alive()  # it waits
    (folder / "run.json").unlink()
    folder.rmdir()
    os.close(fd)
    putting.join(10)
    assert (folder / "run.json").read_bytes() == b"2"


def test_puts_and_removals_of_a_directorys_only_item_at_once_all_succeed(backend):
    failed = []

    def go(n):
        try:
            for _ in range(100):
                backend.record_put("runs", ["r"], b"%d" % n)
                backend.record_remove("runs", ["r"])
        except Exception as e:  # noqa: BLE001 - whichever
            failed.append(e)
    threads = [threading.Thread(target=go, args=(n,)) for n in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert failed == [] and backend.record_get("runs", ["r"]) is None


def test_a_link_in_a_listing_whose_key_is_known_is_that_items_error_and_one_before_fails_it_all(backend, top, tmp_path):
    backend.record_put("runs", ["r"], b"1")
    (tmp_path / "away").mkdir()
    (top / "agent/runs/q").symlink_to(tmp_path / "away")
    found = dict((key[0], said) for key, said in backend.record_list("runs", []))
    assert set(found) == {"q", "r"} and "agent/runs/q is a symbolic link" in str(found["q"])
    backend.record_put("pairs", ["a", "b"], b"1")
    (top / "agent/pairs/z").symlink_to(tmp_path / "away")  # its key's second part is not known
    with pytest.raises(storage.Broken, match="agent/pairs/z is a symbolic link"):
        backend.record_list("pairs", [])


def test_what_lies_beside_the_items_is_passed_over_in_a_listing(backend, top):
    backend.record_put("runs", ["r"], b"1")
    (top / "agent/runs/.lock").touch()
    (top / "agent/runs/a-file").touch()
    (top / "agent/runs/empty").mkdir()
    assert [key for key, _ in backend.record_list("runs", [])] == [["r"]]


def test_without_a_home_nothing_is_written_anywhere(tmp_path, monkeypatch):
    """Regression: a put found no directory to enter, and wrote its file in the process's own instead."""
    (tmp_path / "here").mkdir()
    monkeypatch.chdir(tmp_path / "here")
    gone = files.Backend("agent", KEEPS, {"HOME": str(tmp_path / "gone")})
    for change in (lambda: gone.record_put("things", ["x"], b"1"), lambda: gone.log_append("lines", ["x"], b"1", None),
                   lambda: gone.log_put("lines", ["x"], b"1")):
        with pytest.raises(FileNotFoundError):
            change()
    assert gone.record_get("things", ["x"]) is None and gone.record_remove("things", ["x"]) is False
    assert [str(p.relative_to(tmp_path)) for p in tmp_path.rglob("*")] == ["here"]


def test_a_pipe_in_an_items_place_blocks_nobody(backend, top):
    backend.log_put("lines", ["x"], b"1")
    (top / "agent/lines/x").unlink()
    os.mkfifo(top / "agent/lines/x")
    for ask in (lambda: backend.log_read("lines", ["x"], 0, None), lambda: backend.log_append("lines", ["x"], b"1", None)):
        with pytest.raises(storage.Broken, match="is no file"):
            ask()


def test_a_log_read_from_beyond_its_end_answers_its_end(backend):
    backend.log_put("lines", ["x"], b"12345")
    assert backend.log_read("lines", ["x"], 9, None) == (5, b"", 5)
    assert backend.log_read("lines", ["x"], 1, 0) == (1, b"", 5)


def test_a_collection_keyed_otherwise_than_its_place_is_refused(tmp_path):
    with pytest.raises(storage.Broken, match="homes of the agent service"):
        files.Backend("agent", {"homes": ("record", 2)}, {"HOME": str(tmp_path)})


def test_SEC_93_a_directory_is_tightened_and_never_opened_to_be_written_to(backend, top):
    """Regression: the state directory, which a service's container has to pass through alone (0500), could be written to from the service's first put on."""
    (top / "agent").mkdir(parents=True)
    top.chmod(0o500)
    (top / "agent").chmod(0o755)
    backend.record_put("things", ["a"], b"1")
    assert [p.stat().st_mode & 0o777 for p in (top, top / "agent")] == [0o500, 0o700]
    top.chmod(0o555)
    backend.record_put("things", ["a"], b"2")
    assert top.stat().st_mode & 0o777 == 0o700
