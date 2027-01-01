#!/usr/bin/env python3
"""The sandbox's releases, one for each version `<major>.<minor>.<bugfix>` (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49, CI-50, CI-56, CI-62, CI-63; .github/spec/SECURITY.md: CI-38, CI-51). Run by deploy.yml once the job
`images` has succeeded for every image, in a checkout of the default branch's commit with its whole history and its tags.

    release.py make    the next release of this commit, where there is something new to release: the images' tags X.Y.Z, the GitHub release X.Y.Z with the archive (archive.py), the images' tags X.Y
    release.py next    says which version that would be, or `none`, and changes nothing

    GH_TOKEN     the run's own GITHUB_TOKEN: for GitHub, and to sign in to the registry (images.py)

The order is what makes it safe to cut short: before the GitHub release nothing counts, and the next run takes the number again; after it the images differ from X.Y, and the next run makes a bugfix. The standard library alone."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".github")]
import images  # noqa: E402
from common.host import Die, ok, refuse  # noqa: E402

REPOSITORY, COMMIT, BRANCH = os.environ["GITHUB_REPOSITORY"], images.COMMIT, images.BRANCH
ARCHIVE = "claude-sandbox.tar.gz"
# CI-63: what the host and the containers share: a change of one of these makes a minor. `**`: at any depth.
SHARED = ("install-host.sh", "src/broker/**", "src/common/__init__.py", "src/common/host/__init__.py", "src/orchestration/host/configure-build-cache.sh", "src/orchestration/host/image.py", "drivers/*/driver.json",
          "src/services/*/service.json", "src/services/*/host/contract.py", "src/services/interface/**", "src/interfaces/driver/host/kinds.py")
IS_SHARED = re.compile("|".join(re.escape(p).replace(r"\*\*", ".+").replace(r"\*", "[^/]+") for p in SHARED))


# --- which version (CI-62) ------------------------------------------------------------------------------------------------

def shared(path: str) -> bool:
    """CI-63: whether a change of this file makes a minor."""
    *folders, name = path.split("/")
    return bool(IS_SHARED.fullmatch(path)) and not {"tests", "spec"} & set(folders) and name != "README.md"


def least(text: str) -> tuple:
    """What the file VERSION says, `<major>.<minor>` in one line."""
    if not (its := re.fullmatch(r"(\d+)\.(\d+)\n?", text)):
        raise Die(f"VERSION says {text.strip()[:80]!r}, not <major>.<minor> in one line")
    return int(its[1]), int(its[2])


def decide(last, said, changed, differs):
    """The next version, or None. `last`: the last release's, None where there is none; `said`: VERSION's; `changed`: the files that are others since; `differs()`: whether an image or the host's part is another."""
    if last is None or said > last[:2]:
        return (*said, 0)
    if any(map(shared, changed)):
        return last[0], last[1] + 1, 0
    return (*last[:2], last[2] + 1) if differs() else None


# --- GitHub, the registry and the repository ------------------------------------------------------------------------------

def gh(*args) -> str:
    return images.run("gh", *args, env={**os.environ, "GH_TOKEN": images.TOKEN})


def git(*args) -> str:
    return images.run("git", "-C", str(ROOT), "-c", "core.quotePath=false", *args)


def last_release():
    """The version of the release that is GitHub's latest; None where there is none, or it is named by no version, as the one called `archive` that there was before."""
    try:
        name = gh("api", f"repos/{REPOSITORY}/releases/latest", "--jq", ".tag_name").strip()
    except Die as e:
        if "HTTP 404" not in str(e):
            raise
        return None
    return tuple(map(int, name.split("."))) if re.fullmatch(r"\d+\.\d+\.\d+", name) else None


def digest(ref: str, by=images.signed_in) -> str:
    """The digest that this tag names in the registry; empty where there is no such tag."""
    try:
        said = json.loads(by(("buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", ref), timeout=60)).get("digest", "")
    except Die as e:
        if not str(e).rstrip().endswith("not found"):
            raise
        return ""
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", said):
        raise Die(f"the registry gives no digest of {ref}")
    return said


def hosts_part(commit: str) -> set:
    """What an archive has of that commit, each file with its mode and its content's hash, by that commit's own archive.py."""
    with tempfile.TemporaryDirectory() as folder:
        git("worktree", "add", "--quiet", "--detach", folder, commit)
        try:
            files = set(images.run(sys.executable, "-I", f"{folder}/.github/archive.py", "list").splitlines())
        finally:
            git("worktree", "remove", "--force", folder)
    return {line for line in git("ls-tree", "-r", commit).splitlines() if line.partition("\t")[2] in files}


# --- a release ------------------------------------------------------------------------------------------------------------

def due() -> tuple:
    """(the next version or None, {image: the digest that its tag `main` names})"""
    of_main = {f"{images.OWNERS}/{name}": digest(f"{images.OWNERS}/{name}:main") for name in images.names()}
    if missing := [at for at, its in of_main.items() if not its]:
        raise Die(f"there is no {', '.join(f'{at}:main' for at in missing)}")
    last = last_release()
    tag, minor = (".".join(map(str, last)), ".".join(map(str, last[:2]))) if last else ("", "")
    changed = git("diff", "--name-only", "--no-renames", f"refs/tags/{tag}", COMMIT).splitlines() if last else []  # --no-renames: a file that was moved counts at the place it had too
    new = decide(last, least((ROOT / "VERSION").read_text()), changed, lambda: any(digest(f"{at}:{minor}") != its for at, its in of_main.items()) or hosts_part(f"refs/tags/{tag}") != hosts_part(COMMIT))
    print(f"  the last release: {tag or 'none'}; of what the host and the containers share there changed since: {', '.join(filter(shared, changed)) or 'nothing'}", file=sys.stderr)
    return new, of_main


def make() -> None:
    if (there := git("rev-parse", "HEAD").strip()) != COMMIT:
        raise Die(f"the checkout is of {there}, not of the branch's commit {COMMIT}")
    if (head := gh("api", f"repos/{REPOSITORY}/git/ref/heads/{BRANCH}", "--jq", ".object.sha").strip()) != COMMIT:  # CI-56
        return ok(f"no release: {BRANCH} is at {head} by now")
    new, of_main = due()
    if new is None:
        return ok("no release: neither an image nor the host's part is another than the last one's")
    version, minor = "{}.{}.{}".format(*new), "{}.{}".format(*new)
    same = [r for r in json.loads(gh("api", f"repos/{REPOSITORY}/releases?per_page=100")) if r["tag_name"] == version]
    if any(not r["draft"] for r in same):  # its tags are never moved (CI-50)
        raise Die(f"{version} would be next, and there is a release of that name, which is not GitHub's latest")
    for draft in same:  # a run was cut short as it made that release: nobody has it
        gh("api", f"repos/{REPOSITORY}/releases/{draft['id']}", "--method", "DELETE")

    def tagged(name: str) -> None:
        images.signed_in(*(("buildx", "imagetools", "create", "--prefer-index=false", "--tag", f"{at}:{name}", f"{at}@{its}") for at, its in of_main.items()), timeout=300)
        ok(f"the {len(of_main)} images' tags {name}")
    tagged(version)
    for at, its in of_main.items():  # CI-50
        try:
            fits = digest(f"{at}:{version}", by=images.without_a_login) == its
        except Die as e:
            raise Die(f"{at}:{version} cannot be fetched without a login, so {version} is not released; its package is made public by the repository's owner, once, on GitHub: {e}") from None
        if not fits:
            raise Die(f"{at}:{version}, asked for without a login, is not the image {its}")
    with tempfile.TemporaryDirectory() as folder:
        images.run(sys.executable, "-I", str(ROOT / ".github/archive.py"), "make", f"{folder}/{ARCHIVE}", version)
        gh("release", "create", version, f"{folder}/{ARCHIVE}", "--repo", REPOSITORY, "--target", COMMIT, "--title", version, "--latest", "--notes", f"The host's part of claude-sandbox {version}; its images are in the registry under the same version.")
    ok(f"the release {version}, of {COMMIT}")
    tagged(minor)


def main(argv: list[str]) -> None:
    if argv == ["make"]:
        make()
    elif argv == ["next"]:
        print(".".join(map(str, due()[0] or ())) or "none")
    else:
        raise Die(f"{' '.join(argv) or 'nothing'} is not what it does: make or next")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (Die, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
        sys.exit(refuse(e if isinstance(e, Die) else Die(f"{type(e).__name__}: {e}"), "release.py"))
