#!/usr/bin/env python3
"""The host's part of the sandbox as an archive on the repository's GitHub release `main`, whose tag is `archive`: a tag of the branch's name would stand in for the branch wherever git is
asked for it (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49, CI-50, CI-56; .github/spec/SECURITY.md: CI-51). Run by tests.yml after the job `images`, in a checkout of the default branch's commit.

    archive.py publish              makes the archive of this commit with the digests that the images' tags `main` name now, and puts it on the release in place of the one there, unless that one holds the same,
                                    or an image is not of this commit's inputs, whose build or push failed: what the archive names is to fit its host's part (CI-56)
    archive.py make FILE DIGESTS    makes it alone, as FILE; DIGESTS, a JSON object, is what its images.json says: {image: "sha256:…"}
    archive.py list                 the files of the host's part, one a line

    GH_TOKEN     the run's own GITHUB_TOKEN, for the release; no docker is handed it, so that what docker is told is what whoever has no login is told (CI-50)

`claude-sandbox.tar.gz` has one folder, `claude-sandbox-<commit>`, with the host's part at its places in the repository and images.json. The host's part is worked out from the code: what the two installers,
run.sh and the Docker broker run, import or name by its path, and the manifests they read. It is read here and nothing of it is run; what an image is built from images.py beside this says, by the core's own code. The standard library alone."""
import ast
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY, OF_THE_SANDBOX = "ghcr.io", ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers")  # STK-38
NAME, TAG, TITLE = "claude-sandbox.tar.gz", "archive", "main"
NEXT, LAST = f"next-{NAME}", f"last-{NAME}"  # what an archive is called on the release until it is whole, and the one of before until the new one has its name
IMAGES = "images.json"
STARTS = ("install-host.sh", "install.sh", "run.sh", "src/broker/*.py", "src/broker/*.yml", "pyproject.toml", "uv.lock", "drivers/*/setup.sh")
MANIFESTS = ("drivers/*/driver.json", "plugins/*/plugin.json", "src/services/*/service.json")
CODE = (".py", ".sh", ".yml")
PATH = re.compile(r"(?:[\w.-]+/)*[\w.-]+")


class Failed(Exception):
    pass


def run(*command, env=None, text=True):
    done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=text, env=env)
    if done.returncode:
        said = done.stderr if text else done.stderr.decode(errors="replace")
        raise Failed(f"{' '.join(command[:4])} failed (exit status {done.returncode}): {said.strip()[-2000:]}")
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

def make(commit: str, digests: dict) -> bytes:
    """The same bytes for the same commit and digests."""
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as packed, tarfile.open(fileobj=packed, mode="w") as tar:
        def add(name, data=b"", mode=0o644, link=None):
            entry = tarfile.TarInfo(f"claude-sandbox-{commit}/{name}")
            entry.size, entry.mode = len(data), mode
            if link is not None:
                entry.type, entry.linkname, entry.mode = tarfile.SYMTYPE, link, 0o777
            tar.addfile(entry, io.BytesIO(data))
        for path, mode in hosts_part().items():
            if mode == "120000":
                add(path, link=os.readlink(ROOT / path))
            else:
                add(path, (ROOT / path).read_bytes(), 0o755 if mode == "100755" else 0o644)
        add(IMAGES, (json.dumps(digests, indent=2) + "\n").encode())
    return out.getvalue()


def held(archive: bytes) -> dict | None:
    """{path below its folder: (kind, mode, what it holds)}; None for one that cannot be read."""
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            return {m.name.partition("/")[2]: (m.type, m.mode, m.linkname if m.issym() else tar.extractfile(m).read() if m.isfile() else b"") for m in tar}
    except (tarfile.TarError, OSError, EOFError, ValueError, zlib.error):
        return None


def images() -> list[str]:
    """Each image of CI-32 and CI-46: the sandbox's, and those of the drivers' own with a recipe (CI-58)."""
    containers = [c for file in sorted(ROOT.glob("drivers/*/driver.json")) for c in json.loads(file.read_text()).get("containers", {}).values()]
    return list(dict.fromkeys([*OF_THE_SANDBOX, *(c["image"] for c in containers if "recipe" in c)]))


def digests(owner: str) -> dict:
    """{image: the digest that its tag `main` names}, each asked for by that digest too, by a docker that has no login (CI-50)."""
    found = {}
    with tempfile.TemporaryDirectory() as config:
        env = {**os.environ, "DOCKER_CONFIG": config}

        def digest(ref):
            said = json.loads(run("docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", ref, env=env))
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", its := said.get("digest", "")):
                raise Failed(f"the registry gives no digest of {ref}: {said}")
            return its
        for image in images():
            at = f"{REGISTRY}/{owner.lower()}/{image}"
            try:
                found[image] = digest(f"{at}:main")
                digest(f"{at}@{found[image]}")
            except (Failed, ValueError) as e:
                raise Failed(f"{image} cannot be fetched without a login, so no archive names it; its package is made public by the repository's owner, once, on GitHub: {e}") from None
    return found


# --- the release ------------------------------------------------------------------------------------------------

def publish() -> None:
    repository, owner = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_REPOSITORY_OWNER"]
    commit, branch = os.environ["GITHUB_SHA"], os.environ["GITHUB_REF_NAME"]
    token = {**os.environ, "GH_TOKEN": os.environ.pop("GH_TOKEN")}

    def gh(*args, text=True):
        return run("gh", *args, env=token, text=text)

    def api(path, *args, text=True):
        return gh("api", f"repos/{repository}/{path}", *args, text=text)

    def renamed(asset, name):
        api(f"releases/assets/{asset['id']}", "--method", "PATCH", "-f", f"name={name}")

    def deleted(asset):
        api(f"releases/assets/{asset['id']}", "--method", "DELETE")

    def assets(release) -> dict:
        return {a["name"]: a for a in json.loads(api(f"releases/{release['id']}/assets?per_page=100"))}

    if (there := run("git", "-C", str(ROOT), "rev-parse", "HEAD").strip()) != commit:
        raise Failed(f"the checkout is of {there}, not of the branch's commit {commit}")
    new = make(commit, digests(owner))
    if unpushed := json.loads(run(sys.executable, "-I", str(ROOT / ".github/images.py"), "unpushed")):
        print(f"  the archive is left as it is: what {', '.join(unpushed)} is built from has changed, and the registry's is not of it")
        return
    if (head := api(f"git/ref/heads/{branch}", "--jq", ".object.sha").strip()) != commit:  # CI-56: that commit's own run has a newer host's part
        print(f"  the archive is left as it is: {branch} is at {head} by now")
        return
    releases = [r for r in json.loads(api("releases?per_page=100")) if r["tag_name"] == TAG]
    for draft in (r for r in releases if r["draft"]):  # a run was cut short as it made the release: nobody can download from it
        api(f"releases/{draft['id']}", "--method", "DELETE")
    release = next((r for r in releases if not r["draft"]), None)
    with tempfile.TemporaryDirectory() as folder:
        if release is None:
            file = Path(folder) / NAME
            file.write_bytes(new)
            gh("release", "create", TAG, "--repo", repository, "--title", TITLE, "--notes", "The host's part of claude-sandbox, with the digests of the images that belong to it.", str(file))
            print(f"  {NAME} of {commit} (on a new release)")
            return
        on = assets(release)
        if NAME not in on and LAST in on:  # a run was cut short between two names
            renamed(on[LAST], NAME)
            on = assets(release)
        if NAME in on and (was := held(api(f"releases/assets/{on[NAME]['id']}", "-H", "Accept: application/octet-stream", text=False))) is not None and was == held(new):
            print("  the archive is left as it is: neither the host's part nor an image of it has changed")
            return
        for name in (NEXT, LAST):
            if name in on:
                deleted(on[name])
        file = Path(folder) / NEXT
        file.write_bytes(new)
        gh("release", "upload", TAG, str(file), "--repo", repository)
    uploaded = assets(release)[NEXT]
    if uploaded.get("size") != len(new):
        raise Failed(f"of the archive's {len(new)} bytes the release has {uploaded.get('size')}")
    if NAME in on:
        renamed(on[NAME], LAST)
    try:
        renamed(uploaded, NAME)
    except Failed:
        if NAME in on:
            renamed(on[NAME], NAME)
        raise
    if NAME in on:
        deleted(on[NAME])
    print(f"  {NAME} of {commit} (in place of the one of before)")


def main(argv: list[str]) -> int:
    try:
        if argv == ["publish"]:
            publish()
        elif argv == ["list"]:
            print("\n".join(hosts_part()))
        elif len(argv) == 3 and argv[0] == "make":
            Path(argv[1]).write_bytes(make(run("git", "-C", str(ROOT), "rev-parse", "HEAD").strip(), json.loads(argv[2])))
        else:
            print(__doc__, file=sys.stderr)
            return 2
    except (Failed, OSError, ValueError, KeyError) as e:
        print(f"❌ archive.py: {e if isinstance(e, Failed) else repr(e)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
