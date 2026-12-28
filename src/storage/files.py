"""Layer 1, the storage port's file backend (REQUIREMENTS.md › Storage port, STO-12; SECURITY.md, SEC-93..SEC-95):
each item a file of its own under $HOME/.local/state/claude-sandbox, where the services kept it before
there was a port (PLACES: ARCHITECTURE.md › What each service keeps), so nothing is migrated.

  - A file is the user's alone (0600), in directories only they can reach (0700), tightened by the next write.
  - Every directory is entered from the one above it by its descriptor, and none that is a symbolic link or
    another user's: nothing is read or written through one.
  - An item is replaced in one step: written beside it (`.<name>.put`, which no key can name), then renamed
    into its place. A log grows at its end; an append that fails is cut off again.
  - Who changes an item holds the lock (flock) of the directory it lies in, which the kernel lets go of with
    the process. A reader takes none: it finds the file before the rename or the one after.
  - A record's version is the digest of its file.
  - With its last item goes a directory named after a key; those of a fixed name stay.
"""
from __future__ import annotations

import errno
import fcntl
import hashlib
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from . import Broken, Conflict, TooLarge

STATE = ".local/state/claude-sandbox"  # under $HOME, whatever XDG_STATE_HOME says
DIRECTORIES = {"sandbox": "sessions"}  # a service's directory, where it is not its name
# Where a service's collections lie, {n} the key's part n; one not listed here: <directory>/<collection>/<parts>.
RUNS = "{directory}/runs/{0}/run.json"  # each service's own
PLACES = {
    ("sandbox", "sessions"): "sessions/{0}/meta.json",
    ("sandbox", "conversations"): "sessions/{0}/state.json",
    ("sandbox", "output"): "sessions/{0}/out",
    ("sandbox", "exits"): "sessions/{0}/exit",
    ("sandbox", "containers"): "sessions/{0}/{1}.log",
    ("sandbox", "tied"): "sessions/runs/{0}/tied.json",
    ("sandbox", "run-records"): "runs/{0}.json",
    ("sandbox", "offers"): "sessions/{0}.json",
    ("agent", "homes"): "agent/runs/{0}/home.json",
    ("plugin-data", "run-entries"): "plugin-data/runs/{1}/entries/{0}/{2}",
    ("plugin-data", "entries"): "plugin-data/plugins/{0}/{1}",
}
DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE = os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC  # not blocked by a pipe that lies in an item's place
TRIES = 100  # times a change starts over because another's removal took the directory it was entering


class _Gone(Exception):
    """A directory on the way went (its last item was removed) as it was entered: start over."""


class Segment:
    """One name on the way to an item: fixed, or a key's part (`part`, its number) and what follows it."""

    def __init__(self, text: str):
        found = re.fullmatch(r"\{(\d)\}(.*)", text)
        self.part, self.rest = (int(found[1]), found[2]) if found else (None, text)

    def name(self, key: dict) -> str:
        return self.rest if self.part is None else key[self.part].replace("/", "+") + self.rest

    def named(self, name: str) -> str | None:
        """The key's part a file of this name stands for; None where it is no item's."""
        if name.startswith(".") or not name.endswith(self.rest) or len(name) == len(self.rest):
            return None
        return name[:len(name) - len(self.rest)].replace("+", "/")


def version(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _foreign(st: os.stat_result, what: str) -> None:
    if st.st_uid != os.geteuid():
        raise Broken(f"{what} is not yours (owner uid {st.st_uid})")


def _look(folder: int, name: str) -> os.stat_result | None:
    """The item's file as it is, None where there is none; Broken where what is in its place is not a file
    of the user's."""
    try:
        st = os.stat(name, dir_fd=folder, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if stat.S_ISLNK(st.st_mode):
        raise Broken("its file is a symbolic link")
    if not stat.S_ISREG(st.st_mode):
        raise Broken("what lies in its file's place is no file")
    _foreign(st, "its file")
    return st


def _opened(folder: int, name: str) -> int | None:
    """The item's file open to read, None where there is none."""
    if _look(folder, name) is None:
        return None
    try:
        fd = os.open(name, os.O_RDONLY | FILE, dir_fd=folder)
    except FileNotFoundError:
        return None
    try:
        st = os.fstat(fd)  # the one opened: the one looked at may have been replaced
        if not stat.S_ISREG(st.st_mode):
            raise Broken("what lies in its file's place is no file")
        _foreign(st, "its file")
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read(folder: int, name: str) -> bytes | None:
    fd = _opened(folder, name)
    if fd is None:
        return None
    with os.fdopen(fd, "rb") as f:
        return f.read()


def _write(fd: int, data: bytes) -> None:
    left = memoryview(data)
    while left:
        left = left[os.write(fd, left):]


def _unlink(folder: int, name: str) -> bool:
    try:
        os.unlink(name, dir_fd=folder)
        return True
    except FileNotFoundError:
        return False


def _beside(name: str) -> str:
    """The file an item is written to before it takes its place: one a killed process left is overwritten."""
    return f".{name}.put"


def _replace(folder: int, name: str, data: bytes) -> None:
    """The item's file one that holds `data`, in one step. Its directory is locked."""
    _look(folder, name)
    beside = _beside(name)
    _unlink(folder, beside)
    fd = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_EXCL | FILE, 0o600, dir_fd=folder)
    try:
        with os.fdopen(fd, "wb", buffering=0):
            os.fchmod(fd, 0o600)  # whatever the umask
            _write(fd, data)
        os.replace(beside, name, src_dir_fd=folder, dst_dir_fd=folder)
    except BaseException:
        _unlink(folder, beside)
        raise


class Backend:
    def __init__(self, service: str, collections: dict, env):
        self.home = Path(env.get("HOME") or Path.home())
        self.root = self.home / STATE
        directory = DIRECTORIES.get(service, service)
        self.places = {}
        for name, (_, parts) in collections.items():
            place = PLACES.get((service, name)) or (RUNS if name == "runs" else "/".join(
                ["{directory}", name, *(f"{{{n}}}" for n in range(parts))]))
            segments = [Segment(s) for s in place.replace("{directory}", directory).split("/")]
            if sorted(s.part for s in segments if s.part is not None) != list(range(parts)):
                raise Broken(f"the collection {name} of the {service} service has not keys of {parts} parts")
            self.places[name] = segments

    # --- the way to an item --------------------------------------------------------------------------

    def _directory(self, name, within: int | None, shown: str, make: bool) -> int:
        """The directory `name` (in the one `within`) open, the user's own and no link; with `make`, made where
        missing and closed to others. FileNotFoundError where there is none."""
        try:
            fd = os.open(name, DIRECTORY, dir_fd=within)
        except FileNotFoundError:
            if not make:
                raise
            try:
                os.mkdir(name, 0o700, dir_fd=within)
            except FileExistsError:
                pass
            except FileNotFoundError:
                raise _Gone from None
            try:
                fd = os.open(name, DIRECTORY, dir_fd=within)
            except FileNotFoundError:
                raise _Gone from None
        except OSError as e:
            if e.errno not in (errno.ENOTDIR, errno.ELOOP):
                raise Broken(f"{shown}: {e.strerror}") from None
            link = stat.S_ISLNK(os.stat(name, dir_fd=within, follow_symlinks=False).st_mode)
            raise Broken(f"{shown} is {'a symbolic link' if link else 'no directory'}") from None
        try:
            st = os.fstat(fd)
            _foreign(st, shown)
            if make and st.st_mode & 0o077:  # tightened alone (SEC-93): one that is not even the user's to write to stays so
                os.fchmod(fd, 0o700)
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _top(self, make: bool) -> int:
        if make and not self.root.exists():
            for parent in (".local", ".local/state"):
                (self.home / parent).mkdir(mode=0o700, exist_ok=True)
        return self._directory(self.root, None, str(self.root), make)

    @contextmanager
    def _way(self, collection: str, key: list, make: bool):
        """The directories to the item, open, from the state directory down to its own, and its file's name;
        no directories where one is missing (and not to be made)."""
        *folders, last = self.places[collection]
        known, fds, shown = dict(enumerate(key)), [], self.root
        try:
            try:
                fds.append(self._top(make))
                for segment in folders:
                    shown = shown / segment.name(known)
                    fds.append(self._directory(segment.name(known), fds[-1], str(shown), make))
            except FileNotFoundError:
                if make:  # HOME itself is not there
                    raise
                yield None, last.name(known)
                return
            yield fds, last.name(known)
        finally:
            for fd in fds:
                os.close(fd)

    def _change(self, collection: str, key: list, act, make: bool = True):
        """`act(folder, name)` with the item's directory locked: its answer. `folder` None where there is none
        and it is not to be made."""
        folders = self.places[collection][:-1]
        for _ in range(TRIES):
            try:
                with self._way(collection, key, make) as (fds, name):
                    if fds is None:
                        return act(None, name)
                    fcntl.flock(fds[-1], fcntl.LOCK_EX)
                    if folders and not self._still(fds, folders[-1].name(dict(enumerate(key)))):
                        continue
                    answer = act(fds[-1], name)
                    if not make:
                        self._tidy(fds, collection, key)
                    return answer
            except _Gone:
                continue
        raise Broken("its directory is removed over and over as it is made")

    @staticmethod
    def _still(fds: list, name: str) -> bool:
        """Whether the locked directory is still the one of its name: it may have gone as its lock was waited for."""
        mine = os.fstat(fds[-1])
        try:
            there = os.stat(name, dir_fd=fds[-2], follow_symlinks=False)
        except FileNotFoundError:
            return False
        return (there.st_dev, there.st_ino) == (mine.st_dev, mine.st_ino)

    def _tidy(self, fds: list, collection: str, key: list) -> None:
        """After a removal, the item's directories that are empty gone, from its own up to the first that is
        named after a key; one another is changing something in is left to them."""
        segments, known = self.places[collection][:-1], dict(enumerate(key))
        first = next((i for i, s in enumerate(segments) if s.part is not None), len(segments))
        for i in range(len(segments) - 1, first - 1, -1):
            folder = fds[i + 1]
            try:
                if folder != fds[-1]:
                    fcntl.flock(folder, fcntl.LOCK_EX | fcntl.LOCK_NB)
                names = os.listdir(folder)
                if not all(n.startswith(".") for n in names):
                    return
                for n in names:  # what a killed process was writing
                    os.unlink(n, dir_fd=folder)
                os.rmdir(segments[i].name(known), dir_fd=fds[i])
            except OSError:  # in use, or not to be removed: it stays, and the item is gone all the same
                return

    def _each(self, collection: str, under: list, leaf) -> list:
        """[(key, leaf(folder, name)), …] of the collection's items below `under`, those left out whose leaf()
        is None; an item that cannot be reached with why (Broken, OSError) in its place."""
        place, parts, found = self.places[collection], 1 + max(s.part or 0 for s in self.places[collection]), []

        def at(folder: int, i: int, known: dict, shown: Path) -> None:
            segment = place[i]
            if segment.part is None or segment.part in known:
                names = [(segment.name(known), known)]
            else:
                names = [(n, {**known, segment.part: part}) for n in os.listdir(folder) if (part := segment.named(n)) is not None]
            for name, now in names:
                key = [now[n] for n in range(parts)] if len(now) == parts else None
                try:
                    if i == len(place) - 1:
                        said = leaf(folder, name)
                        if said is not None:
                            found.append((key, said))
                        continue
                    if now is not known and not self._leads_on(folder, name):
                        continue
                    inner = self._directory(name, folder, str(shown / name), False)
                except FileNotFoundError:
                    continue
                except (Broken, OSError) as e:
                    if key is None:  # whose it is cannot be said: nor then what else there is
                        raise
                    found.append((key, e))
                    continue
                try:
                    at(inner, i + 1, now, shown / name)
                finally:
                    os.close(inner)
        try:
            top = self._top(False)
        except FileNotFoundError:
            return []
        try:
            at(top, 0, dict(enumerate(under)), self.root)
        finally:
            os.close(top)
        return found

    @staticmethod
    def _leads_on(folder: int, name: str) -> bool:
        """Whether `name`, met in a listing, may lead to an item: no file or socket does (a service's own)."""
        mode = os.stat(name, dir_fd=folder, follow_symlinks=False).st_mode
        return stat.S_ISDIR(mode) or stat.S_ISLNK(mode)

    # --- records --------------------------------------------------------------------------------------

    def record_get(self, collection, key):
        data = self.blob_get(collection, key)
        return None if data is None else (data, version(data))

    @staticmethod
    def _expected(folder, name, expect) -> None:
        """Conflict unless the record is the one `expect` (none, or a version) says. Its directory is locked."""
        if expect:
            data = None if folder is None else _read(folder, name)
            if (None if data is None else version(data)) != expect[0]:
                raise Conflict

    def record_put(self, collection, key, data, *expect):
        def put(folder, name):
            self._expected(folder, name, expect)
            _replace(folder, name, data)
        self._change(collection, key, put)
        return version(data)

    def record_remove(self, collection, key, *expect):
        def remove(folder, name):
            self._expected(folder, name, expect)
            if folder is None or _look(folder, name) is None:
                return False
            _unlink(folder, _beside(name))
            return _unlink(folder, name)
        return self._change(collection, key, remove, make=False)

    def record_list(self, collection, under):
        def read(folder, name):
            data = _read(folder, name)
            return None if data is None else (data, version(data))
        return self._each(collection, under, read)

    # --- logs -----------------------------------------------------------------------------------------

    def log_append(self, collection, key, data, limit):
        def append(folder, name):
            st = _look(folder, name)
            size = st.st_size if st else 0
            if limit is not None and size + len(data) > limit:
                raise TooLarge
            fd = os.open(name, os.O_WRONLY | os.O_APPEND | os.O_CREAT | FILE, 0o600, dir_fd=folder)
            with os.fdopen(fd, "ab", buffering=0):
                try:
                    os.fchmod(fd, 0o600)
                    _write(fd, data)
                except BaseException:
                    if st is None:
                        _unlink(folder, name)
                    else:
                        os.ftruncate(fd, size)
                    raise
            return size + len(data)
        return self._change(collection, key, append)

    def log_read(self, collection, key, start, most):
        with self._way(collection, key, False) as (fds, name):
            fd = None if fds is None else _opened(fds[-1], name)
        if fd is None:
            return None
        with os.fdopen(fd, "rb") as f:
            end = os.fstat(fd).st_size
            start = max(0, end + start) if start < 0 else min(start, end)
            f.seek(start)
            data = f.read(end - start if most is None else min(most, end - start))
        # Shorter than it was: what an append that failed had written was cut off meanwhile.
        return start, data, end if most is not None and len(data) == most else start + len(data)

    def log_put(self, collection, key, data):
        self._change(collection, key, lambda folder, name: _replace(folder, name, data))
        return len(data)

    def log_list(self, collection, under):
        def there(folder, name):
            os.stat(name, dir_fd=folder, follow_symlinks=False)  # FileNotFoundError: left out
            return True
        return [key for key, _ in self._each(collection, under, there)]

    def log_remove(self, collection, key):
        return self.record_remove(collection, key)

    # --- blobs ----------------------------------------------------------------------------------------

    def blob_put(self, collection, key, data):
        self._change(collection, key, lambda folder, name: _replace(folder, name, data))

    def blob_get(self, collection, key):
        with self._way(collection, key, False) as (fds, name):
            return None if fds is None else _read(fds[-1], name)

    def blob_remove(self, collection, key):
        return self.record_remove(collection, key)
