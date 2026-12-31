#!/usr/bin/env python3
"""The host's part of the sandbox as an archive, which a release has on GitHub (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49; the release itself: release.py beside this).

    archive.py make FILE VERSION    makes the archive of this commit as FILE; VERSION: the release's, `<major>.<minor>.<bugfix>`
    archive.py list                 the files of the host's part, one a line

It has one folder, `claude-sandbox-VERSION`, with the host's part at its places in the repository and the file `release`, one line with the version, by which the installers know an archive's folder from a clone (STK-05). The host's part is worked out from the code: what the
two installers, run.sh, the Docker broker and a migration script run, import or name by its path, and the manifests they read. It is read here and nothing of it is run. The standard library alone."""
import ast
import gzip
import io
import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "release"  # the file with the version
STARTS = ("install-host.sh", "install.sh", "run.sh", "src/broker/*.py", "src/broker/*.yml", "pyproject.toml", "uv.lock", "drivers/*/setup.sh", "migrate-to-*.py")
MANIFESTS = ("drivers/*/driver.json", "plugins/*/plugin.json", "src/services/*/service.json")
CODE = (".py", ".sh", ".yml")
PATH = re.compile(r"(?:[\w.-]+/)*[\w.-]+")


class Failed(Exception):
    pass


def run(*command):
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if done.returncode:
        raise Failed(f"{' '.join(command[:4])} failed (exit status {done.returncode}): {done.stderr.strip()[-2000:]}")
    return done.stdout


# --- the host's part --------------------------------------------------------------------------------------------

def tracked() -> dict:
    """{path: its mode} of each file of the commit; what is written about the code and tests it is in no archive (CMP-13)."""
    listed = (line.split("\t", 1) for line in run("git", "-C", str(ROOT), "ls-files", "-sz").split("\0") if line)
    return {path: its.split()[0] for its, path in listed if not {"tests", "spec"} & set(path.split("/")[:-1]) and not path.endswith("README.md")}


def modules(name: str, near: str, files) -> set:
    """The files of the module `name`, with those of the packages it is in, as whoever has `src` and the folder `near` on its path imports it."""
    for top in ("src/", f"{near}/" if near else ""):
        parts = name.split(".")
        at = top + "/".join(parts)
        if there := {f for f in (f"{at}.py", f"{at}/__init__.py") if f in files}:
            return there | {f for n in range(1, len(parts)) if (f := top + "/".join([*parts[:n], "__init__.py"])) in files}
    return set()


def python(path: str, text: str, files) -> set:
    """What a Python file imports, wherever in it, and the code of the core's whose path from the root is one of its strings that is no docstring: what it starts."""
    near, found, tree = path.rpartition("/")[0], set(), ast.parse(text)
    said = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            found |= {f for a in n.names for f in modules(a.name, near, files)}
        elif isinstance(n, ast.ImportFrom):
            package = near.split("/")[:len(near.split("/")) - n.level + 1] if n.level else []
            of = ".".join([*package, *([n.module] if n.module else [])]).removeprefix("src.")
            found |= {f for name in (of, *(f"{of}.{a.name}" for a in n.names)) for f in modules(name, near, files)}
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in said and n.value.startswith("src/") and n.value.endswith(CODE) and n.value in files:
            found.add(n.value)
    return found


def shell(path: str, text: str, files) -> set:
    """The code that a script names by its path, from the root or beside itself."""
    near, found = path.rpartition("/")[0], set()
    for line in text.splitlines():
        for word in PATH.findall(line if not line.lstrip().startswith("#") else ""):
            word = word.lstrip("/")  # "$here/src/…"
            found |= {f for f in (word, word.partition("/")[2], f"{near}/{word}") if f in files and f.endswith(CODE)}
    return found


def hosts_part() -> dict:
    """{path: mode} of the host's part of this commit."""
    files = tracked()
    fits = lambda patterns: {p for p in files for pattern in patterns if p.count("/") == pattern.count("/") and Path(p).match(pattern)}  # noqa: E731
    wanted, found = fits(STARTS), fits(MANIFESTS)
    while wanted:
        path = wanted.pop()
        found.add(path)
        if files[path] == "120000":  # a link, run.sh's: to what it leads
            more = {os.path.normpath(os.path.join(os.path.dirname(path), os.readlink(ROOT / path)))} & files.keys()
        else:
            text = (ROOT / path).read_text() if path.endswith(CODE) else ""
            more = python(path, text, files) if path.endswith(".py") else shell(path, text, files) if path.endswith(".sh") else set()
        wanted |= more - found
    return {path: files[path] for path in sorted(found)}


# --- the archive ------------------------------------------------------------------------------------------------

def make(version: str) -> bytes:
    """The same bytes for the same commit and version."""
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as packed, tarfile.open(fileobj=packed, mode="w") as tar:
        def add(name, data=b"", mode=0o644, link=None):
            entry = tarfile.TarInfo(f"claude-sandbox-{version}/{name}")
            entry.size, entry.mode = len(data), mode
            if link is not None:
                entry.type, entry.linkname, entry.mode = tarfile.SYMTYPE, link, 0o777
            tar.addfile(entry, io.BytesIO(data))
        for path, mode in hosts_part().items():
            if mode == "120000":
                add(path, link=os.readlink(ROOT / path))
            else:
                add(path, (ROOT / path).read_bytes(), 0o755 if mode == "100755" else 0o644)
        add(RELEASE, f"{version}\n".encode())
    return out.getvalue()


def main(argv: list[str]) -> int:
    try:
        if argv == ["list"]:
            print("\n".join(hosts_part()))
        elif len(argv) == 3 and argv[0] == "make" and re.fullmatch(r"\d+\.\d+\.\d+", argv[2]):
            Path(argv[1]).write_bytes(make(argv[2]))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (Failed, OSError, ValueError) as e:
        print(f"❌ archive.py: {e if isinstance(e, Failed) else repr(e)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
