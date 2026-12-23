#!/usr/bin/env python3
"""The files a run's checkout changed since it branched off its base, committed or not, as a JSON
array on stdout: each {path, status (A, M or D), added, removed}, the lines added and removed being
null for a binary file. Asked for by the web server (its command, api.command in ../plugin.py), which names the
run in WEB_RUN_ID: then this script runs itself inside that run's container, never on this machine.
The checkout is the agent's, .git/config included, and git runs what that config says (core.fsmonitor,
a diff or filter driver): run here, as you, that would be anything the agent wrote there.

With --diff, one of those files' diff since the same base instead, as a JSON string (git's unified
diff, 3 lines of context): refused for a path that is not among them, before git sees it.

    changes.py [BASE_BRANCH]    (default: the run's own, its container's $BASE_BRANCH, the branch
                                 its host stage said it left when it started; else origin's default
                                 branch, else main or master)
    changes.py --diff BASE_BRANCH PATH    (BASE_BRANCH "": the default)

The base is the run's, recorded with it when it started (its container's environment), not the
view's configuration's, which has no role and so not the targetBranch a run was cut from
(WEB-126, WEB-196).
"""
import json
import os
import subprocess
import sys
from pathlib import Path


def git(*args, check=True):
    """git's output; with `check`, its failure (not a repository, dubious ownership) an error, never
    an empty answer that would read as "no changes"."""
    done = subprocess.run(["git", *args], capture_output=True, text=True, errors="replace")
    if check and done.returncode:
        sys.exit(f"changes.py: git {args[0]}: {(done.stderr.strip().splitlines() or ['failed'])[0]}")
    return done.stdout


def since(base_branch=""):
    """The commit the checkout left its base branch at: `base_branch`'s, else the run's own."""
    base_branch = base_branch or os.environ.get("BASE_BRANCH", "")
    tips = [f"origin/{base_branch}", base_branch] if base_branch else ["origin/HEAD", "origin/main", "main", "origin/master", "master"]
    main = next((b for b in tips if git("rev-parse", "-q", "--verify", b + "^{commit}", check=False)), None)
    # No branch to have left (a repo of the run's own, git-workspace's for a project with no repo,
    # with no remote and only the run's branch), or none in common with it: all it has is changed,
    # committed or not, even before its first commit.
    return (main and git("merge-base", "HEAD", main, check=False).strip()) \
        or git("hash-object", "-t", "tree", "/dev/null").strip()  # the empty tree


def changes(base_branch=""):
    base = since(base_branch)
    found = {}
    status = git("diff", "--no-renames", "--name-status", "-z", base).split("\0")
    for kind, path in zip(status[::2], status[1::2]):
        found[path] = {"path": path, "status": kind[:1], "added": None, "removed": None}
    for line in git("diff", "--no-renames", "--numstat", "-z", base).split("\0"):
        added, removed, path = (line.split("\t", 2) + ["", ""])[:3]
        if path in found and added != "-":
            found[path] |= {"added": int(added), "removed": int(removed)}
    for path in filter(None, git("ls-files", "-z", "--others", "--exclude-standard").split("\0")):
        try:
            data = Path(path).read_bytes()
        except OSError:  # gone again, or a directory (a nested repo)
            continue
        found[path] = {"path": path, "status": "A", "removed": 0,
                       "added": None if b"\0" in data else data.count(b"\n") + (not data.endswith(b"\n") and bool(data))}
    return sorted(found.values(), key=lambda f: f["path"])


def diff(base_branch, path):
    """The file's unified diff since the base: refused unless it is one of changes()."""
    if path not in {f["path"] for f in changes(base_branch)}:
        sys.exit("changes.py: not a changed file")
    options = ["--no-color", "--no-ext-diff", "--no-textconv", "--no-renames", "-U3"]
    return git("diff", *options, since(base_branch), "--", f":(literal){path}") \
        or git("diff", *options, "--no-index", "--", "/dev/null", path, check=False)  # untracked


def in_container(run_id, args):
    """This script, fed on stdin to python3 in the run's container, as its agent user, in /workspace,
    through the sandbox service's runtime as the plugin of the run (SVC-67). That user by number, asked
    of the container: its entrypoint gives `node` the uid of whoever started the run, in /etc/passwd,
    but a command started there as `node` still gets the image's (1000), to whom git refuses the
    checkout (dubious ownership) and finds no repository there."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))
    from common.host import say
    from interfaces.service.host.client import Error
    from interfaces.service.host.sandbox import RunSandbox
    container = f"sandbox-{run_id}"
    try:
        sandbox = RunSandbox.own()
        said = sandbox.runtime("workload.exec", {"name": container, "command": ["sh", "-c", 'echo "$(id -u node):$(id -g node)"'],
                                                 "user": "0"})
        user = said["stdout"].strip()
        if said["exit"] or not user:
            sys.exit(f"changes.py: no agent user in {container}: {(said['stderr'].strip().splitlines() or ['failed'])[0]}")
        said = sandbox.runtime("workload.exec", {"name": container, "command": ["python3", "-", *args], "user": user,
                                                 "workdir": "/workspace", "input": Path(__file__).read_text()})
    except Error as e:
        sys.exit(f"changes.py: {container}: {e.message}")
    sys.stdout.write(said["stdout"])
    if said["stderr"].strip():
        say(said["stderr"].rstrip("\n"), file=sys.stderr)
    return said["exit"]


if __name__ == "__main__":
    args = sys.argv[1:]
    if run_id := os.environ.get("WEB_RUN_ID"):
        sys.exit(in_container(run_id, args))
    if args[:1] == ["--diff"]:
        if len(args) != 3:
            sys.exit("changes.py: --diff BASE_BRANCH PATH")
        json.dump(diff(*args[1:]), sys.stdout)
    else:
        json.dump(changes(*args[:1]), sys.stdout)
