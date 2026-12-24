"""Acceptance tests of the jobs by which the user's executor reads the user's own files for the services (REQUIREMENTS.md › Services › A run's
plan and the user's own files: USR-04, USR-05; › Jobs: SVC-41; SECURITY.md: SVC-43; the jobs' kinds, arguments and lines are ARCHITECTURE.md's, Jobs and
their executors), for part 4.2 of stage 4: `user-files` (files watched, an entry of the authentication file), `user-tree` (a directory as
a tar) and `user-login` (an agent's login file, locked).

The user's executor is the real one, a process of its own; the service that hands it the jobs is the test's (test_job_executor.py's Service). What
the services do with these jobs is in test_user_files.py."""
import fcntl
import io
import json
import os
import stat
import tarfile
import time
from pathlib import Path

import pytest

from support.harness import load

from acceptance.services import Processes, UsersExecutor, alive, has_executor, holds, until

executor_tests = load("src/services/tests/acceptance/test_job_executor.py")
pytestmark = pytest.mark.skipif(os.getuid() == 0, reason="the services run as a user that is not root")

WITHIN = 2.0  # USR-05


class Service(executor_tests.Service):
    """The stand-in, its events of a worker read as lines: `.lines(job)` each it printed so far, as JSON; `.line(job, test, within)` the first that
    `test` holds of, and when it came."""

    def lines(self, job) -> list:
        with self.changed:
            text = bytes(self.told.get(job, {}).get("out", b""))
        return [json.loads(line) for line in text.split(b"\n")[:-1]]

    def line(self, job, test, within: float = 20, after: int = 0):
        def found():
            over = self.told.get(job, {}).get("last")
            return next((said for said in self.lines(job)[after:] if test(said)), None) or over and {}
        said = until(found, within, 0.02) or None
        with self.changed:
            how = {k: v for k, v in self.told.get(job, {}).items() if k != "parts"}
        assert said is not None, f"the job said nothing of the kind within {within:g} s: {str(how)[-1500:]}"
        return said

    def said(self, job, words: bytes, within: float = 30) -> bool:
        with self.changed:
            self.changed.wait_for(lambda: words in self.told.get(job, {}).get("out", b"") or self.told.get(job, {}).get("last"), within)
            return words in self.told.get(job, {}).get("out", b"")

    def say(self, job, line: dict) -> None:
        self.send({"say": {"id": job, "line": json.dumps(line)}})


@pytest.fixture
def settings(home) -> Path:
    folder = home / ".config/claude-sandbox"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@pytest.fixture
def poll(home):
    with Service(home) as service:
        yield service


@pytest.fixture
def executor(home, settings, poll):
    """The user's executor of this checkout, connected to the stand-in."""
    assert has_executor()
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)})
    ex.start()
    assert poll.connected(), f"JOB-05: the executor did not connect:\n{ex.said()}"
    yield ex
    ex.stop()


def written(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o600)
    return path


def replaced(path: Path, text: str) -> None:
    """The file replaced in one step, as an editor or a CLI writes it: another inode."""
    beside = written(path.with_name(path.name + ".new"), text)
    os.replace(beside, path)


# --- user-files (USR-05, UPX-29) ---------------------------------------------------------------------------------------

def test_USR_05_the_executor_tells_of_each_change_of_a_watched_file_within_2_s_and_of_no_other(executor, poll, tmp_path):
    """USR-05: a worker `user-files`, `ready`, is told to watch files (`{"watch": [path, …]}`), one of which is not there yet, nor its directory: each time
    one is written in place, replaced, removed or made, `{"changed": path}` comes, naming that file, within 2 s; of a file that is not
    watched, or that nobody touches, nothing is said."""
    job = poll.start("user-files")
    poll.line(job, lambda said: said == {"ready": True})
    kept, still, late, other = tmp_path / "p.json", written(tmp_path / "still.json", "{}"), tmp_path / "made/later.json", tmp_path / "other.json"
    written(kept, "0")
    poll.say(job, {"watch": [str(kept), str(still), str(late)]})

    def told(path) -> int:
        return len([said for said in poll.lines(job) if said.get("changed") == str(path)])
    # Whether it watches yet is not said: the file is changed until a change is told, and only then is anything measured.
    assert until(lambda: written(kept, str(time.monotonic())) and told(kept), 20, 0.3), f"USR-05: no change was told: {poll.lines(job)}"
    time.sleep(WITHIN + 0.5)  # what is still to come of those has
    steps = {"written in place": lambda: written(kept, "in place"), "replaced": lambda: replaced(kept, "replaced"), "removed": kept.unlink,
             "made again": lambda: written(kept, "again"), "of the same size and time": lambda: same_size(kept), "made, and its directory": lambda: written(late, "x")}

    def same_size(path):
        before = path.stat()
        replaced(path, "niaga")
        os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    took = {}
    for what, step in steps.items():
        path = late if path_is_late(what) else kept
        before, began = told(path), time.monotonic()
        step()
        written(other, what)
        assert until(lambda: told(path) > before, 20, 0.02), f"USR-05: {path.name} {what}: not told: {poll.lines(job)}"
        took[what] = time.monotonic() - began
        time.sleep(0.3)
    quick = [t for t in took.values() if t <= WITHIN + 0.3]
    assert len(quick) >= len(took) - 1, f"USR-05: told after {took} s"  # one may have met a slow machine's stall
    said = {s["changed"] for s in poll.lines(job) if "changed" in s}
    assert said == {str(kept), str(late)}, f"USR-05: told of {said}"


def path_is_late(what: str) -> bool:
    return what == "made, and its directory"


def test_USR_04_UPX_29_the_worker_gives_an_entry_of_the_authentication_file_as_it_is_with_its_files_and_nothing_else(executor, poll, settings):
    """USR-04, UPX-29: asked `{"get": <name>}`, the worker answers that entry of the authentication file as it is then, with what its files (AUTH-03)
    hold, and no other entry; asked again once the file has changed, the new one. An entry that is not there, or a file that others may read
    (AUTH-05), it says so, giving none. UPX-07: none of it is on a command line, in an environment or in what the executor says."""
    key, pem, new, other = (f"secret-{os.urandom(12).hex()}" for _ in range(4))
    file = written(settings / "auth.json", json.dumps({"k": {"type": "api-key", "key": key, "credentialFile": "nowhere"}, "o": {"type": "api-key", "key": other}}))
    written(settings / "auth-files/k/credential", pem)
    job = poll.start("user-files")
    poll.line(job, lambda said: said == {"ready": True})
    with Processes() as seen:
        poll.say(job, {"get": "k"})
        said = json.dumps(poll.line(job, lambda said: holds(json.dumps(said), key)))
        assert holds(said, pem), "UPX-29: the entry comes without what its file holds"
        assert "k" in said and not holds(said, other), "USR-04: another entry comes with it"
        written(file, json.dumps({"k": {"type": "api-key", "key": new}, "o": {"type": "api-key", "key": other}}))
        poll.say(job, {"get": "k"})
        poll.line(job, lambda said: holds(json.dumps(said), new))
        for wrong in ("nobody", "mode"):
            if wrong == "mode":
                file.chmod(0o644)
            after = len(poll.lines(job))
            poll.say(job, {"get": "nobody" if wrong == "nobody" else "k"})
            said = json.dumps(poll.line(job, lambda said: "changed" not in said, after=after))
            assert "error" in said and not holds(said, new), f"AUTH-05, UPX-34: {wrong}: {said}"
    everywhere = "\n".join([*seen.lines, *seen.environs, executor.said()])
    for secret in (key, pem, new, other):
        assert not holds(everywhere, secret), "UPX-07: a secret of the authentication file is on a command line, in an environment or in a log"


# --- user-tree (AGS-03, SVC-43) ------------------------------------------------------------------------------------------

def members(data: bytes, path: Path) -> dict:
    """{path relative to what was asked for: its TarInfo} of a tar; what a file holds is its `.pax_headers["text"]`."""
    found = {}
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        for m in tar:
            m.pax_headers = {"text": tar.extractfile(m).read() if m.isreg() else None}
            found[os.path.normpath(m.name)] = m
    tops = {n.split("/")[0] for n in found}
    if tops == {path.name}:  # the tar's one top is the directory itself
        found = {os.path.relpath(n, path.name): m for n, m in found.items()}
    return {n: m for n, m in found.items() if n != "."}


def test_AGS_03_USR_04_user_tree_gives_a_directory_as_cp_a_sees_it_less_the_names(executor, poll, tmp_path):
    """AGS-03, USR-04: the job `user-tree PATH NAME…` answers a directory as a tar: each file with what it holds, its mode and its time, a link as a link (one that
    leads nowhere too, and one to a directory), an empty directory and names of any kind, less the names given."""
    src = tmp_path / "home of the user"
    written(src / "file.txt", "the file").chmod(0o640)
    os.utime(src / "file.txt", (1_600_000_000, 1_600_000_000))
    written(src / "sub/deep/run.sh", "#!/bin/sh\n").chmod(0o755)
    (src / "sub").chmod(0o750)
    (src / "empty").mkdir()
    written(src / "-rf ü\n'x'", "odd")
    (src / "link").symlink_to("file.txt")
    (src / "nowhere").symlink_to("/no/such/place")
    (src / "to-sub").symlink_to("sub")
    written(src / ".credentials.json", "left-out")
    written(src / "projects/p/log", "left-out")
    said = poll.over(poll.start("user-tree", str(src), ".credentials.json", "projects", timeout=600))
    assert said.get("exit") == 0, f"AGS-03: {said.get('exit', said.get('error'))}: {said['err'][-500:]}"
    found = members(said["out"], src)
    assert sorted(found) == sorted(["file.txt", "sub", "sub/deep", "sub/deep/run.sh", "empty", "-rf ü\n'x'", "link", "nowhere", "to-sub"]), sorted(found)
    assert (found["file.txt"].pax_headers["text"], found["file.txt"].mode & 0o777, int(found["file.txt"].mtime)) == (b"the file", 0o640, 1_600_000_000)
    assert found["sub"].isdir() and found["sub"].mode & 0o777 == 0o750 and found["sub/deep/run.sh"].mode & 0o777 == 0o755
    assert found["empty"].isdir() and found["-rf ü\n'x'"].pax_headers["text"] == b"odd"
    assert {n: found[n].linkname for n in ("link", "nowhere", "to-sub") if found[n].issym()} == \
        {"link": "file.txt", "nowhere": "/no/such/place", "to-sub": "sub"}, "AGS-03: a link is not given as a link"
    assert b"left-out" not in said["out"], "AGS-03: a name that is to be left out is in it"


def test_USR_04_user_tree_of_what_is_not_there_fails_naming_it(executor, poll, tmp_path):
    """USR-04, SVC-46: no such directory: the job ends with another status than 0, saying which on its standard error."""
    said = poll.over(poll.start("user-tree", str(tmp_path / "gone"), timeout=600))
    assert said.get("exit") not in (0, None) and str(tmp_path / "gone") in said["err"].decode(), said


class Counting(Service):
    """The stand-in, keeping of a job's output how much there was and no more: `.count`; `.first` when it began to come."""
    count, first = 0, None

    def answered(self, request):
        if request["op"] == "job" and request["args"].get("out"):
            self.first = self.first or time.monotonic()
            encoded = request["args"].pop("out")
            self.count += len(encoded) * 3 // 4 - encoded.count("=", -2)
        return super().answered(request)


def rss(pid: int) -> int:
    """The most memory the process and its descendants have had each, in MiB: the largest."""
    peak, looking = 0, [pid]
    while looking:
        one = looking.pop()
        try:
            status = Path(f"/proc/{one}/status").read_text()
            peak = max(peak, int(next(line for line in status.splitlines() if line.startswith("VmHWM")).split()[1]) >> 10)
            for task in Path(f"/proc/{one}/task").iterdir():
                looking += map(int, (task / "children").read_text().split())
        except (OSError, StopIteration):
            continue
    return peak


def copied(home, src: Path, size: int) -> tuple[dict, int, int]:
    """A file of `size` bytes (a sparse one: it takes no room) in `src`, copied by a job of a user's executor: how the job ended, how many bytes came of it,
    and the most memory a process of the executor's had, in MiB."""
    src.mkdir()
    with open(src / "zeros", "wb") as f:
        f.truncate(size)
    with Counting(home) as service:
        ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}).start()
        try:
            assert service.connected()
            job, peak = service.start("user-tree", str(src), timeout=600), 0
            while not service.told.get(job, {}).get("last"):
                peak = max(peak, rss(ex.proc.pid))
                assert ex.answers(), ex.said()
                time.sleep(0.1)
            return service.over(job), service.count, peak
        finally:
            ex.stop()


def test_SVC_43_a_copy_of_a_directory_may_be_more_than_64_mib_and_is_passed_on_as_it_comes(home, settings, tmp_path):
    """SVC-43: a directory of 256 MiB, four times what any other job may answer: the job is not killed, and all of it comes; the executor and
    the job pass it on as it comes, holding never the whole: neither ever has more memory than half of it."""
    said, count, peak = copied(home, tmp_path / "big", 256 << 20)
    assert said.get("exit") == 0, f"SVC-43: {said.get('error') or said['err'][-500:]}"
    assert count >= 256 << 20, f"SVC-43: only {count >> 20} MiB came"
    assert peak < 128, f"SVC-43: held whole: a process of {peak} MiB"


def test_SVC_43_a_copy_of_more_than_4_gib_is_killed_as_too_large(home, settings, tmp_path):
    """SVC-43: a directory of more than 4 GiB: its copy is killed, and the service told `too_large`, no sooner than about 4 GiB have come."""
    said, count, peak = copied(home, tmp_path / "huge", (4 << 30) + (64 << 20))
    assert (said.get("error") or {}).get("kind") == "too_large", f"SVC-43: {count >> 20} MiB came, and the job ended with {said.get('exit', said.get('error'))}"
    assert (4 << 30) - (64 << 20) <= count <= (4 << 30) + (1 << 20), f"SVC-43: killed after {count >> 20} MiB"
    assert peak < 128, f"SVC-43: held whole: a process of {peak} MiB"


# --- user-login (AGS-08, AGS-13) ------------------------------------------------------------------------------------------

def free(folder: Path) -> bool:
    """Whether nobody holds the lock (flock) on the directory."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except BlockingIOError:
        return False
    finally:
        os.close(fd)


def test_AGS_13_user_login_gives_the_file_once_it_has_its_directorys_lock_and_holds_it_until_the_job_ends(executor, poll, home):
    """AGS-13: the job `user-login PATH`, while another holds the exclusive lock on the file's directory (flock: the user's own CLI), says nothing of
    the file; the lock let go, it takes it and prints the file as it is then; it holds the lock while it lives, and the lock goes with it: ended by its service, or
    its service gone. UPX-07: what the file holds is on no command line, in no environment and in no log."""
    old, new = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    file = written(home / ".claude/.credentials.json", json.dumps({"claudeAiOauth": {"accessToken": old}}, indent=2))
    theirs = os.open(file.parent, os.O_RDONLY)
    with Processes() as seen:
        try:
            fcntl.flock(theirs, fcntl.LOCK_EX)
            job = poll.start("user-login", str(file), timeout=60)
            assert until(lambda: [p for p in seen.lines if "user-login" in p and str(file) in p] or poll.told.get(job), 20, 0.05)
            assert not poll.told.get(job, {}).get("last"), f"the job never started: {poll.told[job]}"
            time.sleep(1.5)
            assert not poll.told.get(job, {}).get("out"), "AGS-13: the file is given while another holds its directory's lock"
            replaced(file, json.dumps({"claudeAiOauth": {"accessToken": new}}, indent=2))
        finally:
            os.close(theirs)
        assert poll.said(job, new.encode(), 20), f"AGS-13: the file is not given once the lock is free: {poll.told.get(job)}"
        assert old.encode() not in poll.told[job]["out"], "AGS-13: the file is not as it was read under the lock"
        assert not free(file.parent), "AGS-13: the job does not hold the lock"
        time.sleep(1)
        assert not free(file.parent), "AGS-13: the lock went before the job ended"
        poll.send({"end": job})
        assert until(lambda: free(file.parent), 10, 0.05), "AGS-13: the job ended, its lock is still held"
        job = poll.start("user-login", str(file), timeout=60)
        assert poll.said(job, new.encode(), 20)
        poll.__exit__()
        assert until(lambda: free(file.parent), 10, 0.05), "AGS-13, JOB-08: the service gone, the lock is still held"
    everywhere = "\n".join([*seen.lines, *seen.environs, executor.said()])
    assert not holds(everywhere, old) and not holds(everywhere, new), "AGS-13: the login is on a command line, in an environment or in a log"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600 and alive(executor.proc.pid)


def test_AGS_13_the_lock_goes_with_an_executor_that_is_killed(executor, poll, home):
    """AGS-13, "however it ended": the executor killed (SIGKILL) while the job holds the lock: it is free within seconds, for the user's own CLI."""
    file = written(home / ".claude/.credentials.json", '{"claudeAiOauth": {"accessToken": "a-login"}}')
    job = poll.start("user-login", str(file), timeout=60)
    assert poll.said(job, b"a-login", 20), f"AGS-13: the file is not given: {poll.told.get(job)}"
    assert not free(file.parent)
    executor.kill()
    assert until(lambda: free(file.parent), 10, 0.05), "AGS-13: the executor killed, its job holds the lock on"
