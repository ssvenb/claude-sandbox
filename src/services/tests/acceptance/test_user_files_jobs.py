"""Acceptance tests of the jobs by which the user's executor reads the user's own files for the services (REQUIREMENTS.md › Services › A run's
plan and the user's own files: USR-04, USR-05, USR-09, USR-11; › Jobs: SVC-41; SECURITY.md: SVC-43; the jobs' kinds, arguments and lines are ARCHITECTURE.md's, Jobs and
their executors), for part 4.2 of stage 4: `user-files` (files watched, an entry of the authentication file), `user-tree` (a directory as
a tar) and `user-login` (an agent's login file, locked).

The user's executor is the real one, a process of its own; the service that hands it the jobs is the test's (test_job_executor.py's Service). What
the services do with these jobs is in test_user_files.py."""
import base64
import contextlib
import fcntl
import io
import json
import os
import stat
import tarfile
import time
from pathlib import Path

import pytest

from acceptance import google_stub

from support.harness import load

from acceptance.services import ENVIRONMENT, Processes, UsersExecutor, alive, has_executor, holds, until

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
def agents(home):
    """The agent service's stand-in: the one service that may have a `user-tree` or a `user-login` of the user's executor (JOB-09)."""
    with Service(home, "agent") as service:
        yield service


@contextlib.contextmanager
def executing(home, service, **env):
    """The user's executor of this checkout, with `env` besides, connected to the stand-in."""
    assert has_executor()
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home), **env})
    try:
        ex.start()
        assert service.connected(), f"JOB-05: the executor did not connect:\n{ex.said()}"
        yield ex
    finally:
        ex.stop()


@pytest.fixture
def executor(home, settings, poll):
    with executing(home, poll) as ex:
        yield ex


@pytest.fixture
def agents_executor(home, settings, poll, agents):
    """The user's executor, connected to the agent service's stand-in and the polling service's."""
    with executing(home, agents) as ex:
        assert poll.connected(), f"JOB-05: the executor did not connect:\n{ex.said()}"
        yield ex


def files_worker(service) -> str:
    """A worker `user-files`, ready."""
    job = service.start("user-files")
    service.line(job, lambda said: said == {"ready": True})
    return job


def asked(service, job: str, line: dict, within: float = 10) -> dict:
    """What the worker answers to a `look` or a `get`: its next line of that kind."""
    [kind] = {"look", "get"} & set(line)
    after = len(service.lines(job))
    service.say(job, line)
    said = service.line(job, lambda said: kind in said, within, after)
    assert said.get(kind) == line[kind], f"USR-04: asked {line}, the worker answers {said}"
    return said


def version(service, job: str, path) -> object:
    """The file's version, as `{"look": path}` is answered."""
    said = asked(service, job, {"look": str(path)})
    assert set(said) == {"look", "version"}, f"USR-04: a look is answered with the path and its version alone: {said}"
    return said["version"]


def told(service, job: str, path) -> list:
    """The version of each `{"changed": path, "version": …}` that came of the file."""
    found = [said for said in service.lines(job) if said.get("changed") == str(path)]
    assert all(set(said) == {"changed", "version"} for said in found), f"USR-05: told with {found}"
    return [said["version"] for said in found]


def written(path: Path, text: str, times: tuple | None = None) -> Path:
    """The file made or replaced in one step, as an editor or a CLI writes it (another inode), of mode 0600: whoever looks at `path` meanwhile sees one change.
    `times`: its (atime, mtime) in ns. Written in place it would change more than once: emptied, written, its mode set."""
    path.parent.mkdir(parents=True, exist_ok=True)
    beside = path.with_name(path.name + ".new")
    beside.write_text(text)
    beside.chmod(0o600)
    if times:
        os.utime(beside, ns=times)
    os.replace(beside, path)
    return path


# --- user-files (USR-05, UPX-29) ---------------------------------------------------------------------------------------

def test_USR_05_the_executor_tells_of_each_change_of_a_watched_file_within_2_s_and_of_no_other(executor, poll, tmp_path):
    """USR-05: a worker `user-files`, `ready`, is told to watch files (`{"watch": [path, …]}`), one of which is not there yet, nor its directory: each time
    one is written in place, replaced, removed or made, `{"changed": path, "version": …}` comes, naming that file, within 2 s, its version that of the
    file as it is then, null where it is gone; one written or replaced again with what it held before counts as changed too; of a file that is not watched, or that nobody touches, nothing is said."""
    job = files_worker(poll)
    kept, still, late, other = tmp_path / "p.json", written(tmp_path / "still.json", "{}"), tmp_path / "made/later.json", tmp_path / "other.json"
    written(kept, "0")
    poll.say(job, {"watch": [str(kept), str(still), str(late)]})

    def times(path) -> int:
        return len(told(poll, job, path))
    # Whether it watches yet is not said: the file is changed until a change is told, and only then is anything measured.
    assert until(lambda: written(kept, str(time.monotonic())) and times(kept), 20, 0.3), f"USR-05: no change was told: {poll.lines(job)}"
    time.sleep(WITHIN + 0.5)  # what is still to come of those has
    steps = {"written in place": lambda: kept.write_text("in place"), "replaced": lambda: written(kept, "replaced"), "removed": kept.unlink,
             "made again": lambda: written(kept, "again"), "of the same size and time": lambda: same_size(kept),
             "written again with what it held": lambda: kept.write_text(kept.read_text()), "replaced by one that holds the same": lambda: written(kept, kept.read_text()),
             "made, and its directory": lambda: written(late, "x")}

    def same_size(path):
        before = path.stat()
        written(path, "niaga", (before.st_atime_ns, before.st_mtime_ns))
    took = {}
    for what, step in steps.items():
        path = late if path_is_late(what) else kept
        before = times(path)
        step()
        began = time.monotonic()  # the change is there from here on: how long the test took to make it is not the worker's
        written(other, what)
        assert until(lambda: times(path) > before, 20, 0.02), f"USR-05: {path.name} {what}: not told: {poll.lines(job)}"
        took[what] = time.monotonic() - began
        last = told(poll, job, path)[-1]
        assert (last is None) == (what == "removed"), f"USR-05: {path.name} {what}: told with the version {last}"
        assert until(lambda: told(poll, job, path)[-1] == version(poll, job, path), 10, 0.1), f"USR-05: {path.name} {what}: the version told is not the file's"
        time.sleep(0.3)
    quick = [t for t in took.values() if t <= WITHIN + 0.3]
    assert len(quick) >= len(took) - 1, f"USR-05: told after {took} s"  # one may have met a slow machine's stall
    said = {s["changed"] for s in poll.lines(job) if "changed" in s}
    assert said == {str(kept), str(late)}, f"USR-05: told of {said}"


def path_is_late(what: str) -> bool:
    return what == "made, and its directory"


def test_USR_04_a_look_answers_a_version_that_is_another_once_the_file_is_and_null_where_there_is_none(executor, poll, tmp_path):
    """USR-04: `{"look": path}` is answered at once with the file's version as it is now: the same each time while nobody touches it; null where there is no
    file; another once the file is, also where it is written in place with as many bytes just after the look, which its times may not show."""
    job = files_worker(poll)
    file = tmp_path / "p.json"
    assert version(poll, job, file) is None, "USR-04: a file that is not there has a version"
    written(file, "0" * 8)
    before = version(poll, job, file)
    assert before is not None and version(poll, job, file) == before, "USR-04: a file nobody touches has another version"
    time.sleep(0.2)  # its last change is no more a moment ago
    assert version(poll, job, file) == version(poll, job, file)
    for n in range(1, 30):
        before = version(poll, job, file)
        with open(file, "r+") as f:
            f.write(f"{n:08d}")
        assert version(poll, job, file) != before, f"USR-04: written in place (the {n}. time), its version is the one before"
    file.unlink()
    assert version(poll, job, file) is None


@pytest.mark.parametrize("failing", [False, True], ids=["a-catalog", "one-that-fails"])
def test_USR_09_a_catalogs_files_come_with_the_versions_the_worker_compares_with(executor, poll, settings, failing):
    """USR-09: the job `catalog` answers the files it read, each with its version as it was before it was read, also where it fails, and what comes of it
    is what the worker makes of the same file: handed on as `seen`, nothing is told of it; and the file of a project that is gone has null."""
    written(settings / "settings.json", json.dumps({"groups": ["g"]}))
    written(settings / "groups/g.json", "{}")
    written(settings / "auth.json", "{}")
    project = written(settings / "projects/p.json", "no JSON" if failing else json.dumps({"group": "g"}))

    def catalog(name) -> dict:
        said = poll.over(poll.start("catalog", name))
        answer = json.loads(said["out"])
        assert ("error" in answer) == (failing or name == "gone"), f"{answer}: {said['err'][-500:]}"
        files = (answer if "error" in answer else answer["ok"]).get("files")
        assert isinstance(files, dict), f"USR-09: a catalog that fails does not say which files it read: {answer}"
        return files
    files, job = catalog("p"), files_worker(poll)
    assert str(project) in files and (failing or str(settings / "groups/g.json") in files and str(settings / "settings.json") in files), files
    assert files == {path: version(poll, job, path) for path in files}, "USR-09: the catalog's versions are not the worker's"
    poll.say(job, {"watch": list(files), "seen": files})
    time.sleep(1.5)
    assert not [said for said in poll.lines(job) if "changed" in said], f"USR-09: told of files that are as they were: {poll.lines(job)}"
    assert catalog("gone").get(str(settings / "projects/gone.json"), "missing") is None, "USR-09: a project's file that is gone is not null"


def test_USR_09_a_watch_begins_with_what_is_not_as_it_was_seen(executor, poll, tmp_path):
    """USR-09: `{"watch": […], "seen": {path: version}}`: told at once of each path whose version is not the one given (changed since, gone since, or made since)
    and of one `seen` lacks, each with the version it has now; of one that is as it was, and of one that is still not there, nothing. A change after that is told as
    ever; a watch without `seen` tells of later changes alone."""
    job = files_worker(poll)
    names = ("same", "old", "gone", "made", "lacking", "still-none", "plain")
    same, old, gone, made, lacking, none, plain = files = [tmp_path / n for n in names]
    for file in (same, old, gone, lacking, plain):
        written(file, "as read")
    seen = {str(f): version(poll, job, f) for f in (same, old, gone, made, none)}
    written(old, "as it is")
    gone.unlink()
    written(made, "made")
    now = {f.name: version(poll, job, f) for f in files}
    poll.say(job, {"watch": [str(f) for f in files if f != plain], "seen": seen})
    poll.say(job, {"watch": [str(plain)]})
    began = time.monotonic()
    changed = {"old", "gone", "made", "lacking"}
    assert until(lambda: all(told(poll, job, tmp_path / n) for n in changed), 20, 0.02), f"USR-09: a file that is not as it was seen is not told: {poll.lines(job)}"
    took = time.monotonic() - began
    time.sleep(WITHIN + 0.5)  # what is still to come has; and `same` and `plain` are old enough that the worker goes by their times alone
    assert {f.name: told(poll, job, f) for f in files} == {n: [now[n]] if n in changed else [] for n in names}, f"USR-09: {poll.lines(job)}"
    assert took < WITHIN + 1, f"USR-09: told only after {took:.1f} s"
    for file in (same, none, plain):
        written(file, "changed later")
        assert until(lambda: told(poll, job, file) == [version(poll, job, file)], 20, 0.05), f"USR-05: {file.name}: told {told(poll, job, file)}"


def test_USR_09_a_change_while_no_executor_was_connected_is_told_once_one_is_back(home, settings, poll, tmp_path):
    """USR-09: a file is watched; the executor goes, and the file changes with nobody looking; another executor's worker, handed the version the service had last,
    tells of it at once."""
    file, still = written(tmp_path / "p.json", "before"), written(tmp_path / "still.json", "still")
    with executing(home, poll):
        job = files_worker(poll)
        poll.say(job, {"watch": [str(file), str(still)]})
        seen = {str(f): version(poll, job, f) for f in (file, still)}
    written(file, "meanwhile")
    assert len(poll.asked("jobs")) == 1
    ex = UsersExecutor(home, {"PATH": os.environ["PATH"], "HOME": str(home)}).start()
    try:
        assert poll.connected(2), ex.said()
        job = files_worker(poll)
        poll.say(job, {"watch": [str(file), str(still)], "seen": seen})
        assert until(lambda: told(poll, job, file), 20, 0.02), "USR-09: a change made with no executor connected goes untold"
        assert told(poll, job, file) == [version(poll, job, file)] and not told(poll, job, still)
    finally:
        ex.stop()


def b64(text: str) -> str:
    return base64.b64encode(text.encode()).decode()


def test_USR_04_UPX_29_the_worker_gives_an_entry_of_the_authentication_file_as_it_is_with_its_files_and_nothing_else(executor, poll, settings):
    """USR-04, UPX-29: asked `{"get": <name>}`, the worker answers that entry of the authentication file as it is then, with what each of its files (AUTH-03)
    that is in place holds, in base64 by its field's name without `File`, and no other entry; asked again once the file has changed, the new one. An entry that is
    not there, or a file that others may read (AUTH-05), it says so (`error`), giving none. UPX-07: none of it is on a command line, in an environment
    or in what the executor says."""
    key, pem, new, other = (f"secret-{os.urandom(12).hex()}" for _ in range(4))
    entry = {"type": "api-key", "key": key, "credentialFile": "nowhere"}
    file = written(settings / "auth.json", json.dumps({"k": entry, "o": {"type": "api-key", "key": other}}))
    written(settings / "auth-files/k/credential", pem)
    job = files_worker(poll)
    with Processes() as seen:
        assert asked(poll, job, {"get": "k"}) == {"get": "k", "entry": entry, "files": {"credential": b64(pem)}, "host_files": {}}
        written(file, json.dumps({"k": {"type": "api-key", "key": new}, "o": {"type": "api-key", "key": other}}))
        assert asked(poll, job, {"get": "k"})["entry"] == {"type": "api-key", "key": new}, "UPX-29: not the entry as it is now"
        for wrong in ("nobody", "mode"):
            if wrong == "mode":
                file.chmod(0o644)
            said = asked(poll, job, {"get": "nobody" if wrong == "nobody" else "k"})
            assert set(said) == {"get", "error"} and said["error"].strip() and not holds(json.dumps(said), new), f"AUTH-05, UPX-34: {wrong}: {said}"
        written(file, f"no JSON {new}")
        said = asked(poll, job, {"get": "k"})
        assert set(said) == {"get", "error"} and not holds(json.dumps(said), new), "USR-04: an authentication file that is no JSON"
    everywhere = "\n".join([*seen.lines, *seen.environs, executor.said()])
    for secret in (key, pem, new, other):
        assert not holds(everywhere, secret), "UPX-07: a secret of the authentication file is on a command line, in an environment or in a log"


ADC = "GOOGLE_APPLICATION_CREDENTIALS"


@pytest.mark.parametrize("where", ["its-default-place", "its-variable"])
def test_USR_11_USR_04_an_entry_of_google_comes_with_the_users_application_default_credentials_unless_it_has_its_own(home, settings, poll, tmp_path, where):
    """USR-11, USR-04: a `gcp-service-account` entry without its `credentialFile` in place comes with what the user's application default credentials hold (`host_files`,
    by their variable), found at the variable in the executor's environment, else at their place under HOME; with a `credentialFile` in place it comes with
    that alone, and an entry of another type never with them; where there are none, `host_files` is empty. What they hold is on no command line, in no
    environment, and in nothing the executor says."""
    adc, mine = (json.dumps({"type": "authorized_user", "refresh_token": f"secret-{os.urandom(12).hex()}"}) for _ in range(2))
    env = {}
    default = home / ".config/gcloud/application_default_credentials.json"
    file = written(default, adc)
    if where == "its-variable":
        written(default, "not this one")
        file = written(tmp_path / "elsewhere/adc.json", adc)
        env[ADC] = str(file)
    google = {"type": "gcp-service-account", "serviceAccount": "sa@p.iam.gserviceaccount.com"}
    written(settings / "auth.json", json.dumps({"login": google, "own": {**google, "credentialFile": "x"}, "k": {"type": "api-key", "key": "k"}}))
    written(settings / "auth-files/own/credential", mine)
    with executing(home, poll, **env) as ex, Processes() as seen:
        job = files_worker(poll)
        assert asked(poll, job, {"get": "login"}) == {"get": "login", "entry": google, "files": {}, "host_files": {ADC: b64(adc)}}, "USR-11"
        said = asked(poll, job, {"get": "own"})
        assert (said["files"], said["host_files"]) == ({"credential": b64(mine)}, {}), "USR-11: an entry with its credentialFile comes with the user's login too"
        assert asked(poll, job, {"get": "k"})["host_files"] == {}, "USR-11: an entry of another type comes with the user's Google login"
        file.unlink()
        said = asked(poll, job, {"get": "login"})
        assert said.get("host_files") == {} and "error" not in said, f"USR-11, USR-07: with no such file: {sorted(said)}"
        everywhere = "\n".join([*seen.lines, *seen.environs, ex.said()])
    for text in (adc, mine):
        assert not holds(everywhere, json.loads(text)["refresh_token"]), "USR-11: the user's Google login is on a command line, in an environment or in a log"


def test_USR_04_USR_11_a_get_looks_where_the_service_says_the_runs_driver_had_its_files(executor, poll, home, settings, tmp_path):
    """USR-04, UPX-29, USR-11: `settings_dir` and `host_files` in a `get`: the entry and its files are those of that settings directory, and the user's Google login the file
    named there; without them, the next one again, the executor's own."""
    google = {"type": "gcp-service-account"}
    other = tmp_path / "other"
    for folder, account in ((settings, "own"), (other, "other")):
        written(folder / "auth.json", json.dumps({"g": {**google, "serviceAccount": account}, "f": {**google, "serviceAccount": account}}))
        written(folder / "auth-files/f/credential", f"file of {account}")
    written(home / ".config/gcloud/application_default_credentials.json", "own login")
    named = written(tmp_path / "adc.json", "other login")
    job = files_worker(poll)
    more = {"settings_dir": str(other), "host_files": {ADC: str(named)}}
    for account, given in (("own", {}), ("other", more), ("own", {})):
        said = asked(poll, job, {"get": "g", **given})
        assert (said["entry"]["serviceAccount"], said["host_files"]) == (account, {ADC: b64(f"{account} login")}), said
        said = asked(poll, job, {"get": "f", **given})
        assert (said["entry"]["serviceAccount"], said["files"]) == (account, {"credential": b64(f"file of {account}")}), said


@pytest.mark.parametrize("held", ["its-credential-file", "the-users-google-login"])
@pytest.mark.parametrize("kind", google_stub.KINDS)
def test_USR_12_USR_04_a_federated_google_credential_comes_with_the_further_files_it_names(home, settings, poll, tmp_path, kind, held):
    """USR-12, USR-04: a `gcp-service-account` entry whose credential (its credentialFile, or the user's application default credentials) is a federated one: with the entry, `more` has what each further file holds, in base64 by the path it is
    named by: the subject token's; the certificate configuration, the named one or the one in gcloud's directory, with the certificate and the key it names and the trust chain; the same for one that goes on to a service account.
    Asked again once they are renewed, the new ones. None of it is on a command line, in an environment or in what the executor says."""
    google = google_stub.Google()
    fed = google_stub.Federated(kind, tmp_path / "gcloud", google)
    entry = {"type": "gcp-service-account"}
    written(settings / "auth.json", json.dumps({"g": entry, "k": {"type": "api-key", "key": "k"}}))
    if held == "its-credential-file":
        written(settings / "auth-files/g/credential", fed.credential)
    else:
        written(tmp_path / "gcloud/application_default_credentials.json", fed.credential)
    try:
        with executing(home, poll, CLOUDSDK_CONFIG=str(tmp_path / "gcloud")) as ex, Processes() as seen:
            job = files_worker(poll)
            secrets = []
            for _ in range(2):
                said = asked(poll, job, {"get": "g"})
                assert (said.get("files"), said.get("host_files")) == (({"credential": b64(fed.credential)}, {}) if held == "its-credential-file" else ({}, {ADC: b64(fed.credential)})), said
                assert said.get("more") == {path: b64(text) for path, text in fed.files.items()}, f"USR-12: `more` has {sorted(said.get('more') or {})}, not {sorted(fed.files)}"
                secrets.append(fed.secret)
                fed.renew()
            assert not asked(poll, job, {"get": "k"}).get("more"), "USR-12: an entry of another type comes with further files"
            everywhere = "\n".join([*seen.lines, *seen.environs, ex.said()])
        assert not [x for x in secrets if holds(everywhere, x)], "USR-12: a further file's secret is on a command line, in an environment or in a log"
    finally:
        google.close()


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


def test_AGS_03_USR_04_user_tree_gives_a_directory_as_cp_a_sees_it_less_the_names(agents_executor, agents, tmp_path):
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
    said = agents.over(agents.start("user-tree", str(src), ".credentials.json", "projects", timeout=600))
    assert said.get("exit") == 0, f"AGS-03: {said.get('exit', said.get('error'))}: {said['err'][-500:]}"
    found = members(said["out"], src)
    assert sorted(found) == sorted(["file.txt", "sub", "sub/deep", "sub/deep/run.sh", "empty", "-rf ü\n'x'", "link", "nowhere", "to-sub"]), sorted(found)
    assert (found["file.txt"].pax_headers["text"], found["file.txt"].mode & 0o777, int(found["file.txt"].mtime)) == (b"the file", 0o640, 1_600_000_000)
    assert found["sub"].isdir() and found["sub"].mode & 0o777 == 0o750 and found["sub/deep/run.sh"].mode & 0o777 == 0o755
    assert found["empty"].isdir() and found["-rf ü\n'x'"].pax_headers["text"] == b"odd"
    assert {n: found[n].linkname for n in ("link", "nowhere", "to-sub") if found[n].issym()} == \
        {"link": "file.txt", "nowhere": "/no/such/place", "to-sub": "sub"}, "AGS-03: a link is not given as a link"
    assert b"left-out" not in said["out"], "AGS-03: a name that is to be left out is in it"


def test_USR_04_user_tree_of_what_is_not_there_fails_naming_it(agents_executor, agents, tmp_path):
    """USR-04, SVC-46: no such directory: the job ends with another status than 0, saying which on its standard error."""
    said = agents.over(agents.start("user-tree", str(tmp_path / "gone"), timeout=600))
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
    with Counting(home, "agent") as service:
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


def test_AGS_13_user_login_gives_the_file_once_it_has_its_directorys_lock_and_holds_it_until_the_job_ends(agents_executor, agents, home):
    """AGS-13: the job `user-login PATH`, while another holds the exclusive lock on the file's directory (flock: the user's own CLI), says nothing of
    the file; the lock let go, it takes it and prints the file as it is then; it holds the lock while it lives, and the lock goes with it: ended by its service, or
    its service gone. UPX-07: what the file holds is on no command line, in no environment and in no log."""
    old, new = (f"secret-{os.urandom(12).hex()}" for _ in range(2))
    file = written(home / ".claude/.credentials.json", json.dumps({"claudeAiOauth": {"accessToken": old}}, indent=2))
    theirs = os.open(file.parent, os.O_RDONLY)
    with Processes() as seen:
        try:
            fcntl.flock(theirs, fcntl.LOCK_EX)
            job = agents.start("user-login", str(file), timeout=60)
            assert until(lambda: [p for p in list(seen.lines) if "user-login" in p and str(file) in p] or agents.told.get(job), 20, 0.05)
            assert not agents.told.get(job, {}).get("last"), f"the job never started: {agents.told[job]}"
            time.sleep(1.5)
            assert not agents.told.get(job, {}).get("out"), "AGS-13: the file is given while another holds its directory's lock"
            written(file, json.dumps({"claudeAiOauth": {"accessToken": new}}, indent=2))
        finally:
            os.close(theirs)
        assert agents.said(job, new.encode(), 20), f"AGS-13: the file is not given once the lock is free: {agents.told.get(job)}"
        assert old.encode() not in agents.told[job]["out"], "AGS-13: the file is not as it was read under the lock"
        assert not free(file.parent), "AGS-13: the job does not hold the lock"
        time.sleep(1)
        assert not free(file.parent), "AGS-13: the lock went before the job ended"
        agents.send({"end": job})
        assert until(lambda: free(file.parent), 10, 0.05), "AGS-13: the job ended, its lock is still held"
        job = agents.start("user-login", str(file), timeout=60)
        assert agents.said(job, new.encode(), 20)
        agents.__exit__()
        assert until(lambda: free(file.parent), 10, 0.05), "AGS-13, JOB-08: the service gone, the lock is still held"
    everywhere = "\n".join([*seen.lines, *seen.environs, agents_executor.said()])
    assert not holds(everywhere, old) and not holds(everywhere, new), "AGS-13: the login is on a command line, in an environment or in a log"
    assert stat.S_IMODE(file.stat().st_mode) == 0o600 and alive(agents_executor.proc.pid)


def test_AGS_08_AGS_13_user_login_answers_the_file_with_its_version_and_each_write_with_the_new_one(agents_executor, agents, poll, home):
    """AGS-08, AGS-13, USR-09: `user-login` answers `{"file": <text>, "version": …}`, the version a watch compares with, and null for both where there is no file;
    told `{"write": {key, value, entry?}}` it answers `{"ok": true, "version": …}`, the new file's; a file that is a link, or no JSON object, it leaves as
    it is, answering `{"error": why}`, which says nothing of what it holds."""
    file, looking = written(home / ".claude/.credentials.json", '{"other": 1}'), files_worker(poll)
    for there in (True, False):
        if not there:
            file.unlink()
        job = agents.start("user-login", str(file), timeout=60)
        first = agents.line(job, lambda said: "file" in said)
        assert first == {"file": '{"other": 1}' if there else None, "version": version(poll, looking, file)}, f"AGS-13: {first}"
        for n, entry in enumerate((None, "docs|1")):
            agents.say(job, {"write": {"key": "login", "value": {"n": n}, **({"entry": entry} if entry else {})}})
            said = agents.line(job, lambda said: True, after=1 + n)
            assert said == {"ok": True, "version": version(poll, looking, file)}, f"AGS-08: a write is answered {said}"
        assert json.loads(file.read_text()) == {**({"other": 1} if there else {}), "login": {"n": 0, "docs|1": {"n": 1}}}
        agents.send({"end": job})
    secret = f"secret-{os.urandom(12).hex()}"
    for how in ("a-link", "no-object"):
        file.unlink()
        elsewhere = written(home / "elsewhere.json", json.dumps({"login": secret}))
        file.symlink_to(elsewhere) if how == "a-link" else written(file, f'["{secret}"]')
        before = file.read_text()
        job = agents.start("user-login", str(file), timeout=60)
        first = agents.line(job, lambda said: "file" in said)
        assert how != "a-link" or first.get("fixed", "").strip(), f"AGS-08: not said that a link is not written: {sorted(first)}"
        agents.say(job, {"write": {"key": "login", "value": {}}})
        said = agents.line(job, lambda said: "file" not in said)
        assert set(said) == {"error"} and not holds(said["error"], secret) and file.read_text() == before, f"AGS-08: {how}: {sorted(said)}"
        agents.send({"end": job})


@pytest.mark.parametrize("through", ["itself", "a-link"])
def test_USR_04_user_tree_and_user_login_give_nothing_of_the_sandboxs_own_places(agents_executor, agents, home, settings, tmp_path, through):
    """USR-04 (SVC-41): the paths are an agent's code's to say: one in the settings directory or among the services' keys and state, by itself or through a
    link, is refused by both jobs: they end with another status than 0, and what is there is in nothing they print."""
    secret = f"secret-{os.urandom(12).hex()}"
    state = home / ".local/state/claude-sandbox"
    for folder in (settings, state):
        file = written(folder / "one/kept.json", json.dumps({"k": secret})).parent
        if through == "a-link":
            link = tmp_path / f"to-{folder.name}-{folder.parent.name}"
            link.symlink_to(file)
            file = link
        for kind, path in (("user-tree", f"{file}/." if through == "a-link" else file), ("user-login", file / "kept.json")):
            job = agents.start(kind, str(path), timeout=30)
            assert until(lambda: agents.told.get(job, {}).get("last") or b"kept" in agents.told.get(job, {}).get("out", b""), 20, 0.05), f"{kind} {path} goes on"
            said = agents.told[job]
            assert said.get("exit") not in (0, None) and secret.encode() not in said["out"] + said["err"], f"USR-04: {kind} gives {path}: {said}"


def test_USR_04_a_home_that_lies_in_the_settings_directory_is_no_exception(home, agents):
    """USR-04 (SVC-41): the settings directory named by SANDBOX_SETTINGS_DIR holds the user's HOME, and so their agents' directories: both jobs refuse those like all else that is in
    it, saying which path, and nothing of what is there."""
    secret = f"secret-{os.urandom(12).hex()}"
    login = written(home / ".claude/.credentials.json", json.dumps({"k": secret}))
    with open(home / ENVIRONMENT, "a") as f:  # what the executor goes by (INST-90)
        f.write(f"SANDBOX_SETTINGS_DIR={home}\n")
    with executing(home, agents):
        for kind, path in (("user-tree", login.parent), ("user-login", login)):
            job = agents.start(kind, str(path), timeout=30)
            assert until(lambda: agents.told.get(job, {}).get("last") or agents.told.get(job, {}).get("out"), 20, 0.05), f"{kind} {path} goes on"
            said = agents.told[job]
            assert said.get("exit") not in (0, None) and str(path) in said["err"].decode(), f"USR-04: {kind} {path}: {said.get('exit')}: {said['err'][-300:]}"
            assert secret.encode() not in said["out"] + said["err"], f"USR-04: {kind} gives {path}"


def test_AGS_13_the_lock_goes_with_an_executor_that_is_killed(agents_executor, agents, home):
    """AGS-13, "however it ended": the executor killed (SIGKILL) while the job holds the lock: it is free within seconds, for the user's own CLI."""
    file = written(home / ".claude/.credentials.json", '{"claudeAiOauth": {"accessToken": "a-login"}}')
    job = agents.start("user-login", str(file), timeout=60)
    assert agents.said(job, b"a-login", 20), f"AGS-13: the file is not given: {agents.told.get(job)}"
    assert not free(file.parent)
    agents_executor.kill()
    assert until(lambda: free(file.parent), 10, 0.05), "AGS-13: the executor killed, its job holds the lock on"
