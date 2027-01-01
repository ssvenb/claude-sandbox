#!/usr/bin/env python3
"""CI's program that works out a release's version and makes it: a prototype. Run in a checkout with its whole history, once all images' jobs have succeeded and moved each image's tag `main`.

    release.py [--say]      --say: only which version, or none

A release X.Y.Z: the four images' tags X.Y.Z, the GitHub release with the archive on this very commit, then the tags X.Y. In this order: cut short before the release nothing counts, after it the images
differ from X.Y, and the next run makes a bugfix."""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AT, COMMIT, BRANCH = os.environ["REGISTRY"], os.environ["GITHUB_SHA"], os.environ["GITHUB_REF_NAME"]
IMAGES = ("claude-sandbox-services", "claude-sandbox-runs", "claude-sandbox-drivers", "claude-sandbox-web-server")
# What host and containers share: a change of one makes a minor.
SHARED = re.compile(r"install-host\.sh|src/broker/.*|src/common/(host/)?__init__\.py|src/orchestration/host/(configure-build-cache\.sh|image\.py)|drivers/[^/]+/driver\.json|src/services/[^/]+/service\.json"
                    r"|src/services/[^/]+/host/contract\.py|src/services/interface/.*|src/interfaces/driver/host/kinds\.py")
ABOUT = re.compile(r"(.*/)?((tests|spec)/.*|README\.md)")


def run(*command, **more):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True, **more).stdout.strip()


def last():
    """The last release's version, None where there is none: the release `archive` of before is none."""
    done = subprocess.run(["gh", "release", "view", "--json", "tagName", "--jq", ".tagName"], capture_output=True, text=True)
    if done.returncode and "release not found" not in done.stderr:
        sys.exit(done.stderr)
    return tuple(map(int, done.stdout.split("."))) if re.fullmatch(r"\d+\.\d+\.\d+", done.stdout.strip()) else None


def decide(was, least, changed, differs):
    """The next version, None for none. `was`: the last; `least`: VERSION's; `changed`: the files since; `differs()`: whether an image or the archive is another than the last release's."""
    if was is None or least > was[:2]:
        return (*least, 0)
    if any(SHARED.fullmatch(f) and not ABOUT.fullmatch(f) for f in changed):
        return (was[0], was[1] + 1, 0)
    return (*was[:2], was[2] + 1) if differs() else None


def digest(image, tag):
    done = subprocess.run(["docker", "buildx", "imagetools", "inspect", "--format", "{{.Manifest.Digest}}", f"{AT}/{image}:{tag}"], capture_output=True, text=True)
    if done.returncode and "not found" not in done.stderr:
        sys.exit(done.stderr)
    return done.stdout.strip()


def hosts_part(commit):
    """What the archive has of that commit: {path: blob}"""
    with tempfile.TemporaryDirectory() as folder:
        run("git", "-C", ROOT, "worktree", "add", "-q", "--detach", folder, commit)
        try:
            files = set(run(sys.executable, "-I", f"{folder}/.github/archive.py", "list").split("\n"))
        finally:
            run("git", "-C", ROOT, "worktree", "remove", "--force", folder)
    return {line for line in run("git", "-C", ROOT, "ls-tree", "-r", commit).split("\n") if line.split("\t")[1] in files}


def main():
    was, least = last(), tuple(map(int, (ROOT / "VERSION").read_text().strip().split(".")))
    tag = was and ".".join(map(str, was))
    changed = run("git", "-C", ROOT, "diff", "--name-only", "--no-renames", tag, COMMIT).split("\n") if was else []
    of = {i: digest(i, "main") for i in IMAGES}
    new = decide(was, least, changed, lambda: any(digest(i, f"{was[0]}.{was[1]}") != of[i] for i in IMAGES) or hosts_part(tag) != hosts_part(COMMIT))
    if new is None or "--say" in sys.argv:
        return print(".".join(map(str, new)) if new else "none")
    if run("gh", "api", f"repos/{os.environ['GITHUB_REPOSITORY']}/git/ref/heads/{BRANCH}", "--jq", ".object.sha") != COMMIT:
        return print("none: the branch has moved on")
    version, minor = "{}.{}.{}".format(*new), "{}.{}".format(*new)

    def tagged(name):
        for i in IMAGES:
            run("docker", "buildx", "imagetools", "create", "--prefer-index=false", "-t", f"{AT}/{i}:{name}", f"{AT}/{i}@{of[i]}")
    tagged(version)
    with tempfile.TemporaryDirectory() as folder:
        file = f"{folder}/claude-sandbox.tar.gz"
        run(sys.executable, "-I", ROOT / ".github/archive.py", "make", file, json.dumps({"version": version}))
        run("gh", "release", "create", version, file, "--target", COMMIT, "--title", version, "--latest", "--notes", "")
    tagged(minor)
    print(version)


if __name__ == "__main__":
    main()
