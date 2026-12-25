"""Acceptance tests of REQUIREMENTS.md › Installation and running › Host prerequisites, through run.sh
(a chat session, --chat: INST-111) against a stand-in docker."""
import json
import os
import shutil
import subprocess

import pytest

from support.harness import REPO, FakeDocker
from acceptance.services import STATE, settings_of

BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"homeMount": False, "auth": "tok"}}}
# INST-08: what the host may need, the options that need more being off; docker is the stand-in.
ALLOWED = ("git", "jq", "curl", "python3", "uv", "node", "bash", "sh",
           "sed", "grep", "find", "tar", "getent", "gpasswd", "hostname", "systemctl", "systemd-run", "loginctl")
# GNU coreutils: all of them may be on the PATH (INST-08 names readlink, dirname, id, uname, mktemp,
# sha256sum, cut, tr, wc, tail among them).
COREUTILS = ("arch", "base64", "basename", "cat", "chgrp", "chmod", "chown", "cp", "cut", "date", "dd", "df", "dirname",
             "du", "echo", "env", "expr", "false", "head", "id", "install", "ln", "ls", "md5sum", "mkdir", "mktemp", "mv",
             "nproc", "printf", "pwd", "readlink", "realpath", "rm", "rmdir", "sha256sum", "sleep", "sort", "stat", "stty",
             "tail", "tee", "test", "timeout", "touch", "tr", "true", "uname", "uniq", "wc", "whoami", "yes")


def setup(sb, config, runtimes="runc"):
    sb.docker(on_start="echo agent up; exit 5", runtimes=runtimes)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    settings_of(sb)  # auth.json, and where sb.config writes the sandbox's files (SET-31)
    sb.config(config)


def chat(sb, path=None):
    """run.sh --chat to its end: `.said`, what the session, whose id it printed, printed itself."""
    env = sb._env({"PATH": path} if path else {})
    done = subprocess.run([REPO / "run.sh", "--run-id", "0a1b2c", "--chat"], env=env, cwd=sb.cwd, input="",
                          capture_output=True, text=True, timeout=120)
    assert done.stdout.split(), f"INST-111: no session's id printed: {done.stderr}"
    done.said = (sb.home / STATE / "sessions" / done.stdout.split()[0] / "out").read_text(errors="replace")
    return done


# What needs more, until part 4.3b2 of stage 4 (its hooks run on the host): a plugin, and the program it needs. gcp-vm's `ssh` and vpn's `openconnect`
# need a cloud and a gateway to be seen at work: their own tests'.
MORE = {None: (), "ca-certs": ("openssl",)}


@pytest.mark.parametrize("plugin", MORE, ids=lambda p: p or "none")
def test_INST_08_a_run_needs_no_program_on_the_host_but_docker_and_the_listed_ones(sb, plugin):
    """INST-08: run.sh starts and runs a run with nothing on PATH but docker, git, jq, curl, python3,
    bash, sh, uv, node, GNU coreutils, sed, grep, find, tar, getent, gpasswd, hostname and systemd's
    tools (systemctl, loginctl and, until part 4.3b2, systemd-run), the credentials service's daemon answering as it does on a
    user's machine (acceptance/services.py): no openssl, ssh or openconnect, which only a plugin needs; with ca-certs on, openssl besides, and it hands
    the image's build the certificates."""
    config = BASE
    if plugin == "ca-certs":
        certs = sb.tmp / "certs"
        certs.mkdir()
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=of the host", "-days", "1", "-keyout", sb.tmp / "key", "-out", certs / "one.crt"],
                       check=True, capture_output=True)
        config = {**BASE, "plugins": {"ca-certs": {"enabled": True, "dir": str(certs)}}}
    setup(sb, config)
    only = sb.tmp / "only-bin"
    only.mkdir()
    for name in ALLOWED + COREUTILS + MORE[plugin]:
        found = shutil.which(name)
        if found:
            os.symlink(found, only / name)
    os.symlink(sb.bin / "docker", only / "docker")
    done = chat(sb, path=str(only))
    assert done.returncode == 5, done.said + done.stderr  # the run went through, to its agent's own status
    assert "agent up" in done.said
    built = [c for c in FakeDocker(sb.tmp / "fake-docker").calls("build") if any(a.startswith("EXTRA_CA_CERTS=-----BEGIN") for a in c)]
    assert bool(built) is (plugin == "ca-certs"), "INST-08: the certificates openssl reads did not reach the image's build"


def test_INST_09_the_virtualization_docker_option_needs_sysbox_listed_among_dockers_runtimes(sb):
    """INST-09: with the option on, a host whose Docker lists no sysbox-runc is refused (VIRT-03)."""
    config = {**BASE, "plugins": {"virtualization": {"docker": True}}}
    setup(sb, config, runtimes="io.containerd.runc.v2 runc")
    refused = chat(sb)
    assert refused.returncode != 0 and "agent up" not in refused.said
    assert "Sysbox" in refused.said + refused.stderr
    setup(sb, config, runtimes="io.containerd.runc.v2 runc sysbox-runc")
    ran = chat(sb)
    assert ran.returncode == 5, ran.said + ran.stderr


def test_INST_09_off_by_default_needs_no_sysbox(sb):
    """INST-09: off by default, a Docker without Sysbox runs the run."""
    setup(sb, {**BASE, "plugins": {"virtualization": {"kvm": False}}}, runtimes="runc")
    done = chat(sb)
    assert done.returncode == 5, done.said + done.stderr
