"""Acceptance test of the image's build by hand from the checkout with `docker build` (REQUIREMENTS.md: INST-37). CI's image job runs it: it has built SANDBOX_E2E_IMAGE for SANDBOX_E2E_AGENT; in the job of the
sandbox's default agent alone, once."""
import os
import subprocess

import pytest
from support.harness import REPO
from support.standins import default_agent

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT") or default_agent()
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
builds_here = pytest.mark.skipif(AGENT != default_agent(), reason="the build by hand runs in one agent's job alone")
TAG = f"claude-agent:{AGENT}"


def docker(*args, timeout=3600):
    return subprocess.run(["docker", *args], cwd=REPO, capture_output=True, text=True, timeout=timeout)


@pytest.fixture(scope="module")
def by_hand():
    """INST-37's command, word for word. It names TAG, which may be the job's own
    image (SANDBOX_E2E_IMAGE): kept under a spare tag meanwhile, that tag goes back to it afterwards."""
    spare = "claude-agent:acceptance-job-image"
    before = docker("image", "inspect", "--format", "{{.Id}}", TAG).stdout.strip()
    if before:
        docker("tag", TAG, spare)
    done = subprocess.run(f"docker build -t {TAG} --build-arg AGENT={AGENT} .", shell=True, cwd=REPO,
                          capture_output=True, text=True, timeout=3600)
    built = docker("image", "inspect", "--format", "{{.Id}}", TAG).stdout.strip()
    yield done, TAG
    if before:
        docker("tag", spare, TAG)
        docker("rmi", spare)
    if built and built != before:
        docker("rmi", built)


@builds_here
def test_inst37_the_image_builds_by_hand_from_the_checkout(by_hand):
    """INST-37: `docker build -t claude-agent:<agent> --build-arg AGENT=<agent> .` in the checkout,
    without the sandbox's run, every other build arg at its default: it builds."""
    done, tag = by_hand
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-4000:]
    assert docker("image", "inspect", tag).returncode == 0
