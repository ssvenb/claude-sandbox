"""src/interfaces/driver/host/versions.py and user_jobs.py: a file's version, and the jobs by which the user's executor reads the user's files
(USR-04, USR-05, USR-09), run as the executor runs them: the job command, its input, its output."""
import base64
import fcntl
import hashlib
import io
import json
import os
import stat
import subprocess
import tarfile
import time

import pytest

from interfaces.driver.host import scopes, user_jobs, versions, views

ENTRY = {"k": {"type": "api-key", "key": "K0"}, "sa": {"type": "gcp-service-account"}}


# --- a file's version ---------------------------------------------------------------------------------------

def test_a_file_has_one_version_as_long_as_it_is_the_same_and_another_once_it_is_not(tmp_path):
    """USR-09: the same whenever it is asked for (a regression: one asked for a moment later had another)."""
    file = tmp_path / "f"
    assert versions.version(file) is None
    file.write_text("one")
    first = versions.version(file)
    os.utime(file, ns=(1, 1))  # long ago
    old = versions.version(file)
    assert first != old and versions.version(file) == old == json.loads(json.dumps(old))
    times = file.stat()
    with open(file, "r+") as f:  # the same size, its times as they were
        f.write("two")
    os.utime(file, ns=(times.st_atime_ns, times.st_mtime_ns))
    assert versions.version(file) != old


@pytest.mark.parametrize("make", [lambda p: p.mkdir(), lambda p: os.mkfifo(p), lambda p: p.symlink_to("/dev/zero")])
def test_what_is_no_regular_file_is_not_read_for_its_version(tmp_path, make):
    make(tmp_path / "x")
    assert versions.version(tmp_path / "x")[-1] is None


def test_a_watched_file_is_read_again_only_where_it_may_have_changed(tmp_path, monkeypatch):
    file, read = tmp_path / "f", []
    file.write_text("one")
    digest = versions._digest
    monkeypatch.setattr(versions, "_digest", lambda path: read.append(path) or digest(path))
    monkeypatch.setattr(versions, "LATELY", 0)
    watched = versions.Watched(file)
    assert not watched.look() and len(read) == 1
    monkeypatch.setattr(versions, "LATELY", 10**18)  # so lately that its times may not say so
    assert not watched.look() and len(read) == 2
    file.write_text("other")
    assert watched.look() and watched.version == versions.version(file) and not watched.look()
    file.unlink()
    assert watched.look() and watched.version is None and not watched.look()


@pytest.fixture
def between(monkeypatch):
    """between(change, times=1): `change()` made as a file's times were taken and its content is about to be read, so many times over; the list of the readings so far."""
    real, read = versions.hashlib.file_digest, []

    def set_(change, times=1):
        def digest(file, name):
            read.append(file.fileno())
            if len(read) <= times:
                change()
            return real(file, name)
        monkeypatch.setattr(versions.hashlib, "file_digest", digest)
        return read
    return set_


def replace(file, text):
    beside = file.with_name("beside")
    beside.write_text(text)
    os.replace(beside, file)


@pytest.mark.parametrize("change", [replace, lambda file, text: file.write_text(text)], ids=["replaced", "written in place"])
def test_USR_05_a_version_is_one_reading_though_the_file_changes_within_it(tmp_path, between, change):
    """Regression: the times were the file's of before and the digest the new one's: a version no file ever had, told as a change, and the right one after it as another."""
    file = tmp_path / "f"
    file.write_text("as it was")
    watched = versions.Watched(file)
    file.write_text("another")
    between(lambda: (time.sleep(0.02), change(file, "changed within")))
    assert watched.look()
    told = watched.version
    assert told == versions.version(file) and told[-1] == hashlib.sha256(b"changed within").hexdigest()
    assert not watched.look()  # told once


def test_a_file_that_changes_at_each_reading_is_read_a_few_times_and_no_more(tmp_path, between):
    """What its last reading gave is told; the next look finds it changed again."""
    file, n = tmp_path / "f", iter(range(1000))
    file.write_text("x")
    read = between(lambda: replace(file, f"{next(n)}"), times=1000)
    assert versions.version(file) is not None and 1 < len(read) <= 10


def test_a_file_that_goes_or_comes_within_the_reading_has_the_version_it_has_then(tmp_path, between, monkeypatch):
    file = tmp_path / "f"
    file.write_text("x")
    between(file.unlink)
    assert versions.version(file) is None
    monkeypatch.undo()
    real, came = os.open, []

    def opened(path, *how, **more):
        if not came and str(path) == str(file):
            came.append(file.write_text("made"))
            raise FileNotFoundError(str(path))
        return real(path, *how, **more)
    monkeypatch.setattr(versions.os, "open", opened)
    assert versions.version(file)[-1] == hashlib.sha256(b"made").hexdigest()


def test_what_cannot_be_read_or_is_no_file_has_a_version_without_a_digest_and_leaves_nothing_open(tmp_path):
    fifo, private, before = tmp_path / "fifo", tmp_path / "private", len(os.listdir("/proc/self/fd"))
    os.mkfifo(fifo)
    private.write_text("x")
    private.chmod(0)
    for path in (tmp_path, fifo, *([private] if os.getuid() else [])):
        found = versions.version(path)
        assert found[-1] is None and found[:-1] == versions._marks(os.stat(path)), path
    assert len(os.listdir("/proc/self/fd")) == before


# --- user-files ---------------------------------------------------------------------------------------------

@pytest.fixture
def home(tmp_path):
    """A HOME with the default settings directory and its authentication file."""
    settings = tmp_path / "home/.config/claude-sandbox"
    settings.mkdir(parents=True)
    (settings / "auth.json").write_text(json.dumps(ENTRY))
    (settings / "auth.json").chmod(0o600)
    return tmp_path / "home"


def job(home, *argv, **more):
    return subprocess.Popen([*views.JOB, *map(str, argv)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env={"PATH": os.environ["PATH"], "HOME": str(home), **more})


@pytest.fixture
def worker(home):
    """The worker: worker(line) says it one, worker.next() its next line."""
    proc = job(home, "user-files")

    def say(line):
        proc.stdin.write(json.dumps(line).encode() + b"\n")
        proc.stdin.flush()
    say.next = lambda: json.loads(proc.stdout.readline())
    say.proc = proc
    assert say.next() == {"ready": True}
    yield say
    proc.stdin.close()
    assert proc.wait(10) == 0
    proc.stdout.close()
    proc.stderr.close()


def test_USR_05_USR_09_the_worker_tells_of_each_change_and_at_once_of_what_is_not_as_it_was_seen(worker, tmp_path):
    same, old, new = (tmp_path / n for n in ("same", "old", "new"))
    same.write_text("s")
    old.write_text("o")
    seen = {str(same): versions.version(same), str(old): [1]}
    worker({"watch": [str(same), str(old), str(new)], "seen": seen})
    assert worker.next() == {"changed": str(old), "version": versions.version(old)}
    assert worker.next() == {"changed": str(new), "version": None}  # `seen` lacks it
    worker({"look": str(same)})
    assert worker.next() == {"look": str(same), "version": seen[str(same)]}
    new.write_text("made")
    began = time.monotonic()
    told = worker.next()
    assert told["changed"] == str(new) and told["version"] and time.monotonic() - began < 2
    new.unlink()
    while (told := worker.next())["version"] is not None:  # it may have been told of as it was written too
        pass
    assert told == {"changed": str(new), "version": None}


def test_UPX_29_USR_11_an_entry_comes_with_its_files_and_the_host_file_its_type_needs(worker, home, tmp_path):
    files = home / ".config/claude-sandbox/auth-files/sa"
    worker({"get": "k"})
    assert worker.next() == {"get": "k", "entry": ENTRY["k"], "files": {}, "host_files": {}}
    adc = home / ".config/gcloud/application_default_credentials.json"
    adc.parent.mkdir(parents=True)
    adc.write_text("default")
    worker({"get": "sa"})
    assert worker.next()["host_files"] == {"GOOGLE_APPLICATION_CREDENTIALS": base64.b64encode(b"default").decode()}
    theirs = tmp_path / "theirs.json"
    theirs.write_text("theirs")
    worker({"get": "sa", "host_files": {"GOOGLE_APPLICATION_CREDENTIALS": str(theirs)}})
    assert worker.next()["host_files"] == {"GOOGLE_APPLICATION_CREDENTIALS": base64.b64encode(b"theirs").decode()}
    files.mkdir(parents=True)
    (files / "credential").write_text("own")  # it needs none of the host's then
    worker({"get": "sa"})
    said = worker.next()
    assert said["files"] == {"credential": base64.b64encode(b"own").decode()} and said["host_files"] == {}
    worker({"get": "none"})
    assert "No authentication 'none'" in worker.next()["error"]
    (tmp_path / "plan").mkdir()
    worker({"get": "k", "settings_dir": str(tmp_path / "plan")})  # a run's own (UPX-29)
    assert "error" in worker.next()


# --- user-tree ---------------------------------------------------------------------------------------------

def tree(home, *argv):
    done = job(home, "user-tree", *argv)
    out, err = done.communicate(timeout=30)
    return done.returncode, out, err.decode()


def test_AGS_03_a_tree_comes_as_it_is_less_the_names_left_out(home, tmp_path):
    src = tmp_path / "src"
    (src / "sub/deep").mkdir(parents=True)
    (src / "sub/deep/f").write_bytes(b"\x00deep")
    (src / "f").write_text("f")
    (src / "f").chmod(0o640)
    os.link(src / "f", src / "hard")
    os.utime(src / "f", (1_600_000_000,) * 2)
    (src / "link").symlink_to("f")
    (src / "out").mkdir()
    (src / "sub/out").write_text("not at the top")
    os.mkfifo(src / "fifo")
    code, out, err = tree(home, src, "out")
    assert code == 0, err
    with tarfile.open(fileobj=io.BytesIO(out)) as tar:
        found = {m.name: m for m in tar}
        assert set(found) == {".", "./f", "./hard", "./link", "./fifo", "./sub", "./sub/deep", "./sub/deep/f", "./sub/out"}
        assert (found["./f"].mode, found["./f"].mtime) == (0o640, 1_600_000_000) and found["./link"].linkname == "f"
        assert tar.extractfile("./hard").read() == b"f" and tar.extractfile("./sub/deep/f").read() == b"\x00deep"
    code, out, _ = tree(home, src / "f")
    with tarfile.open(fileobj=io.BytesIO(out)) as tar:
        assert code == 0 and tar.getnames() == ["."] and tar.extractfile(".").read() == b"f"
    assert tree(home, tmp_path / "none") == (user_jobs.MISSING, b"", f"there is no {tmp_path / 'none'}: {scopes.SEEN}\n")


def test_a_file_that_shrinks_or_grows_as_it_is_read_has_the_size_that_was_said():
    for held in (b"abc", b"abcdefgh"):
        read = user_jobs._Exactly(io.BytesIO(held), 5)
        assert read.read(4) + read.read(4) + read.read(4) == held[:5].ljust(5, b"\0")


@pytest.mark.parametrize("kind", ["user-tree", "user-login"])
@pytest.mark.parametrize("path", ["{settings}", "{settings}/auth.json", "{settings}/mine/f", "{state}/agent", "{link}/f", "{settings}/../claude-sandbox/f", "relative/f"])
def test_USR_04_the_sandboxs_own_places_are_read_for_nobody(home, tmp_path, kind, path):
    settings, state = home / ".config/claude-sandbox", home / ".local/state/claude-sandbox"
    (state / "agent").mkdir(parents=True)
    (settings / "mine").mkdir()
    for file in (settings / "mine/f", settings / "f"):
        file.write_text("K0")
    (tmp_path / "link").symlink_to(settings)
    done = job(home, kind, path.format(settings=settings, state=state, link=tmp_path / "link"))
    out, err = done.communicate(timeout=30)
    assert done.returncode not in (0, user_jobs.MISSING) and out == b"" and b"K0" not in err


def test_a_tree_that_holds_the_sandboxs_own_places_is_given_without_them(home):
    (home / "mine").write_text("mine")
    (home / ".local/state/claude-sandbox").mkdir(parents=True)
    (home / ".local/state/claude-sandbox/service.key").write_text("key")
    code, out, err = tree(home, home)
    assert code == 0, err
    with tarfile.open(fileobj=io.BytesIO(out)) as tar:
        assert set(tar.getnames()) == {".", "./mine", "./.config", "./.local", "./.local/state"}


@pytest.mark.parametrize("path", ["{home}/.config/foo/..", "{home}/.config/foo/../", "{home}/.config/.", "{home}/.config/foo/bar/../.."])
def test_USR_04_a_tree_named_by_a_path_that_ends_in_dots_is_given_without_the_sandboxs_own_places_too(home, path):
    """Regression: walked as ~/.config/foo/../claude-sandbox, the settings directory was not known again."""
    (home / ".config/foo/bar").mkdir(parents=True)
    code, out, err = tree(home, path.format(home=home))
    assert code == 0, err
    with tarfile.open(fileobj=io.BytesIO(out)) as tar:
        assert set(tar.getnames()) == {".", "./foo", "./foo/bar"}


def test_a_link_to_a_directory_is_given_as_a_link_and_with_a_dot_after_it_as_what_it_leads_to(home, tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "real/f").write_text("f")
    (tmp_path / "link").symlink_to("real")
    for path, names in ((tmp_path / "link", ["."]), (f"{tmp_path}/link/.", [".", "./f"])):
        code, out, err = tree(home, path)
        with tarfile.open(fileobj=io.BytesIO(out)) as tar:
            assert code == 0 and tar.getnames() == names and tar.getmember(".").issym() == (len(names) == 1), err
    assert tree(home, f"{tmp_path}/none/.")[0] == user_jobs.MISSING


# --- user-login --------------------------------------------------------------------------------------------

def test_AGS_08_AGS_13_the_login_is_given_and_written_under_the_lock(home):
    login = home / ".claude/.credentials.json"
    login.parent.mkdir()
    login.write_text('{"a": {"x": 1}, "b": 2}')
    held = os.open(login.parent, os.O_RDONLY)
    fcntl.flock(held, fcntl.LOCK_EX)
    waits = job(home, "user-login", login)
    os.set_blocking(waits.stdout.fileno(), False)
    time.sleep(1)
    assert waits.stdout.read() is None  # while another has the lock
    os.set_blocking(waits.stdout.fileno(), True)
    os.close(held)

    def said(line=None):
        if line is not None:
            waits.stdin.write(json.dumps(line).encode() + b"\n")
            waits.stdin.flush()
        return json.loads(waits.stdout.readline())
    assert said() == {"file": '{"a": {"x": 1}, "b": 2}', "version": versions.version(login)}
    assert said({"write": {"key": "a", "value": {"y": 2}, "entry": "z"}}) == {"ok": True, "version": versions.version(login)}
    assert said({"write": {"key": "b", "value": {"n": 3}}})["ok"] is True
    assert json.loads(login.read_text()) == {"a": {"x": 1, "z": {"y": 2}}, "b": {"n": 3}}
    assert stat.S_IMODE(login.stat().st_mode) == 0o600 and os.listdir(login.parent) == [login.name]
    login.write_text("[1]")
    assert said({"write": {"key": "a", "value": {}}}) == {"error": f"{login.name} holds no JSON object: it is left as it is"}
    assert login.read_text() == "[1]"
    waits.communicate(timeout=10)
    assert waits.returncode == 0


def test_a_login_that_is_a_link_is_given_and_not_to_be_written(home, tmp_path):
    (tmp_path / "real.json").write_text("{}")
    (home / ".claude").mkdir()
    (home / ".claude/l.json").symlink_to(tmp_path / "real.json")
    done = job(home, "user-login", home / ".claude/l.json")
    out, _ = done.communicate(json.dumps({"write": {"key": "a", "value": {}}}).encode() + b"\n", timeout=30)
    first, second = map(json.loads, out.splitlines())
    assert first["file"] == "{}" and first["fixed"] == "l.json is a link" and second == {"error": "l.json is a link: it is left as it is"}
    assert (tmp_path / "real.json").read_text() == "{}"
    for path in (home / ".claude/none.json", home / ".other/none.json"):
        out, _ = job(home, "user-login", path).communicate(timeout=30)
        assert json.loads(out)["file"] is None
