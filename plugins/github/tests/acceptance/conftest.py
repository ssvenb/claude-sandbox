"""Fixtures of the github plugin's acceptance tests: a run end to end (the driver interface's run, as a
session starts it: runs.command()) against the stand-in docker, with support.plugins' `github` (a
stand-in GitHub API, and token-auth's github-app minter stood in for: its token "tok", the
authentication "coder"), and gh and git in the container (support.plugins' `relocated`)."""
import json
import os
import stat
import subprocess
import sys

import pytest
from support.harness import FakeDocker

from interfaces.driver.host import runs

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}

# The sandbox's container, stood in for: what the run mounted at /run/credentials (each file's text),
# copied to $SEEN before the "container" ends.
SEEN = r"""
import json, os, stat
[c] = json.load(open(os.path.join(os.environ["FAKE_DOCKER"], "containers.json")))[-1:]
seen = {}
for b in c["create"]["HostConfig"]["Binds"]:
    source, target, *mode = b.split(":")
    if target == "/run/credentials":
        seen = {f: open(os.path.join(source, f)).read() for f in sorted(os.listdir(source))}
json.dump(seen, open(os.environ["SEEN"], "w"))
"""


@pytest.fixture
def run(sb, short_tmp, github):
    """run(config, *args, **env): a run of the project (group "test", role "test") with `config`: done,
    with .create (the sandbox's create body), .env, .binds, .build_args and .seen (its /run/credentials)."""
    (sb.tmp / "seen.py").write_text(SEEN)
    sb.docker(on_start=f'"{sys.executable}" -I "{sb.tmp / "seen.py"}"\n')
    auth = sb.tmp / "auth.json"
    auth.write_text(json.dumps({**json.loads(auth.read_text()), "tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    sb.env.update(TMPDIR=str(short_tmp), SEEN=str(sb.tmp / "seen.json"))

    def go(config, *args, **env):
        sb.config({**BASE, **config})
        (sb.tmp / "seen.json").unlink(missing_ok=True)
        done = subprocess.run([*runs.command(), *args], cwd=sb.cwd, env=sb._env(env), capture_output=True, text=True,
                              timeout=120, check=False)
        calls = FakeDocker(sb.tmp / "fake-docker").calls()
        creates = [c[2] for c in calls if c[0] == "create"]
        builds = [c for c in calls if c[0] == "build"]
        done.create = creates[-1] if creates else None
        done.env = dict(e.split("=", 1) for e in done.create["Env"]) if done.create else {}
        done.binds = done.create["HostConfig"]["Binds"] if done.create else []
        done.build_args = dict(b[i + 1].split("=", 1) for b in builds[-1:] for i, a in enumerate(b) if a == "--build-arg")
        seen = sb.tmp / "seen.json"
        done.seen = json.loads(seen.read_text()) if seen.exists() else None
        return done
    return go


@pytest.fixture
def creds(sb):
    """The container's /run/credentials (here the test's): the run's three GitHub tokens; and a gh
    that records its calls (with what it is handed on stdin for a login)."""
    path = sb.tmp / "creds"
    path.mkdir()
    (path / "github-token").write_text("ghs-repo\n")
    (path / "github-token-all").write_text("ghs-all\n")
    (path / "github-permissions").write_text('{"contents": "write", "metadata": "read", "pull_requests": "write"}')
    sb.stub("gh", 'echo "$*" >>"$HOME/gh-calls"; case "$*" in *--with-token*) cat >>"$HOME/gh-calls" ;; esac')
    sb.stub("sleep", "exit 1")  # no watcher for the next token here
    return path


def gh_calls(sb):
    path = sb.home / "gh-calls"
    return path.read_text().splitlines() if path.exists() else []


def helpers(sb, url):
    """git's credential helpers for `url`, as the container's git would find them."""
    done = subprocess.run(["git", "config", "--global", "--get-all", f"credential.{url}.helper"],
                          env=sb._env({}), capture_output=True, text=True)
    return done.stdout.splitlines()


@pytest.fixture
def container(sb, relocated, creds):
    """container(**env): the github plugin's container stage, as the boot sources it, its
    /run/credentials the test's; .calls() gh's calls, .helpers(url) git's credential helpers."""
    def stage(**env):
        return relocated("github", {"/run/credentials": creds}, **env)
    stage.calls = lambda: gh_calls(sb)
    stage.helpers = lambda url: helpers(sb, url)
    stage.creds = creds
    return stage


@pytest.fixture
def wrapper(sb, creds):
    """wrapper(*args, cwd=…, **env): the github plugin's gh (bin/gh) as the container runs it, its
    /usr/bin/gh a stand-in that says with which token it was called and its arguments."""
    from support.harness import REPO
    real = sb.tmp / "real-gh"
    real.write_text('#!/bin/sh\necho "token=${GH_TOKEN:-login} args=$*"\n')
    real.chmod(0o755)
    script = (REPO / "plugins/github/bin/gh").read_text().replace("/usr/bin/gh", str(real)) \
        .replace("/run/credentials", str(creds))
    gh = sb.tmp / "gh-wrapper"
    gh.write_text(script)
    gh.chmod(stat.S_IMODE(os.stat(REPO / "plugins/github/bin/gh").st_mode) | 0o700)

    def call(*args, cwd=None, **env):
        done = subprocess.run([str(gh), *args], env=sb._env(env), cwd=cwd or sb.tmp, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()
    return call

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
