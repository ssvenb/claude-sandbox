"""`run.sh --export FILE` and `run.sh --import FILE` (CFG-30 to CFG-33): all that the user has entered, into a file of theirs and out of one. The Docker broker gives and takes it, asked by the
runtime's program (`asked(op, input)`: what it printed); no service has an op for either (SEC-136). An export holds secrets: it is in this process and in FILE, and nowhere else (SEC-137)."""
import contextlib
import json
import os
import stat
from pathlib import Path

from interfaces.driver.host import Die, say

OPTIONS = ("--export", "--import")
MOST = 16 << 20  # bytes of a FILE that is imported (CFG-32)
WARNING = ("it holds the secrets of your authentications: keep it like a key, and give it to no LLM, nor put it where one reads (an agent's workspace, a repository, a chat)")
HELP = ("       {0} --export FILE    write all that is entered (settings, projects, authentications) into FILE, a new one;\n"
        f"                                {WARNING}\n"
        "       {0} --import FILE    enter what such a FILE holds, in the place of what is there under the same names")


def run(argv, asked):
    """The one or the other: its exit status."""
    if len(argv) != 2 or argv[1] in OPTIONS:
        raise Die(f"{argv[0]} takes one FILE and nothing beside it")
    if argv[0] == "--import":
        put = json.loads(asked("import", json.dumps(taken(argv[1])).encode()))
        for one in put:
            say(f"✓ {one}")
        return 0
    with place(argv[1]) as (folder, name):
        say(f"⚠  {argv[1]}: {WARNING}")
        written(folder, name, argv[1], asked("export", b""))
    say(f"✓ {argv[1]}")
    return 0


# --- the export ----------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def place(file):
    """SEC-137: (the directory that FILE is to be made in, opened, its name there), before anybody is asked for what it is to hold; Die where it is not to be made."""
    folder, name = os.path.split(file)
    if file == "-" or name in ("", ".", ".."):
        raise Die(f"{file}: an export goes into a new file alone")
    try:
        fd = os.open(folder or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as e:
        raise Die(f"{file}: its directory cannot be opened ({e.strerror})") from None
    try:
        with contextlib.suppress(FileNotFoundError):
            os.lstat(name, dir_fd=fd)
            raise Die(f"{file} is there already: an export goes into a new file alone")
        its = os.fstat(fd)
        if its.st_uid != os.getuid() or its.st_mode & 0o022:
            raise Die(f"{file}: {'its directory is not yours' if its.st_uid != os.getuid() else 'others can write to its directory'}: name a file in a directory of yours that neither "
                      "its group nor others can write to")
        yield fd, name
    finally:
        os.close(fd)


def written(folder, name, file, text):
    """FILE made with that in it, whole or not at all; it is this one's to make, whatever is there by now."""
    try:
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=folder)
    except OSError as e:
        raise Die(f"{file} cannot be made: {e.strerror}") from None
    try:
        with open(fd, "wb") as f:
            os.fchmod(fd, 0o600)
            f.write(text)
            f.flush()
            os.fsync(fd)
    except BaseException as e:
        os.unlink(name, dir_fd=folder)
        if isinstance(e, OSError):
            raise Die(f"{file} cannot be written: {e.strerror}") from None
        raise


# --- the import ----------------------------------------------------------------------------------------------------

def taken(file):
    """CFG-32: the one object that FILE holds; Die, naming FILE, for another one."""
    try:
        with open(os.open(Path(file), os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC), "rb") as f:
            its = os.fstat(f.fileno())
            if not stat.S_ISREG(its.st_mode):
                raise Die(f"{file} is no regular file")
            if its.st_mode & 0o077:
                raise Die(f"{file} is open to others (mode {stat.S_IMODE(its.st_mode):04o}), and an export holds secrets: chmod 600 it, and change those secrets if somebody may have read them")
            held = f.read(MOST + 1)
    except OSError as e:
        raise Die(f"{file} cannot be read: {e.strerror}") from None
    if len(held) > MOST:
        raise Die(f"{file} holds more than the {MOST >> 20} MiB that an import takes")
    try:
        found = json.loads(held.decode())
    except (ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        raise Die(f"{file} is not one JSON object, as an export writes it")
    return found
