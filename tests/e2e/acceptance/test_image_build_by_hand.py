"""Acceptance tests: REQUIREMENTS.md › Installation and running › Image build, what only a real image
build shows (INST-37, INST-38, INST-47, INST-131), by hand from the checkout with `docker build`.

CI's image job runs them: it has built SANDBOX_E2E_IMAGE with every recipe of project-setup
(`--build-arg "BUILD_TOOLS=python-pip terraform ruff chromium playwright"`) for SANDBOX_E2E_AGENT.
The builds of their own run for the claude agent alone (INST-37 names it), once.
"""
import os
import subprocess

import pytest
from support.harness import REPO

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
AGENT = os.environ.get("SANDBOX_E2E_AGENT", "claude")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")
builds_here = pytest.mark.skipif(AGENT != "claude", reason="the builds by hand run in the claude agent's job alone")

# project-setup's recipes, and how an image shows each is installed.
RECIPES = {
    "python-pip": "command -v pip3 && python3 -m venv /tmp/venv-probe",
    "terraform": "command -v terraform",
    "ruff": "command -v ruff",
    "chromium": "command -v chromium",
    "playwright": "ls -d /ms-playwright/chromium*",
}


def docker(*args, timeout=3600):
    return subprocess.run(["docker", *args], cwd=REPO, capture_output=True, text=True, timeout=timeout)


PROBES = []  # what each probe said, for a failure's message


def has(image: str, recipe: str) -> bool:
    done = docker("run", "--rm", "--entrypoint", "sh", image, "-c", RECIPES[recipe], timeout=300)
    PROBES.append(f"{image} {recipe}: exit {done.returncode} {done.stdout[-300:]} {done.stderr[-300:]}")
    return done.returncode == 0


@pytest.fixture(scope="module")
def job_image():
    """The job's image (SANDBOX_E2E_IMAGE) by its id, taken before a build by hand moves its tag."""
    image_id = docker("image", "inspect", "--format", "{{.Id}}", BASE).stdout.strip()
    assert image_id, f"no image {BASE}"
    return image_id


def test_inst47_every_recipe_named_is_installed(job_image):
    """INST-47: BUILD_TOOLS naming every recipe (the job's image; before the build by hand below moves its tag): each one's tools are in it."""
    missing = [r for r in RECIPES if not has(job_image, r)]
    assert missing == [], f"named in BUILD_TOOLS but not installed: {missing}\n" + "\n".join(PROBES)


@pytest.fixture(scope="module")
def by_hand(job_image):
    """INST-37's command, word for word. It names claude-agent:claude, which may be the job's own
    image (SANDBOX_E2E_IMAGE): kept under a spare tag meanwhile, that tag goes back to it afterwards."""
    spare = "claude-agent:acceptance-job-image"
    before = docker("image", "inspect", "--format", "{{.Id}}", "claude-agent:claude").stdout.strip()
    if before:
        docker("tag", "claude-agent:claude", spare)
    done = subprocess.run("docker build -t claude-agent:claude --build-arg AGENT=claude .", shell=True, cwd=REPO,
                          capture_output=True, text=True, timeout=3600)
    built = docker("image", "inspect", "--format", "{{.Id}}", "claude-agent:claude").stdout.strip()
    yield done, "claude-agent:claude"
    if before:
        docker("tag", spare, "claude-agent:claude")
        docker("rmi", spare)
    if built and built != before:
        docker("rmi", built)


@builds_here
def test_inst37_the_image_builds_by_hand_from_the_checkout(by_hand):
    """INST-37: `docker build -t claude-agent:claude --build-arg AGENT=claude .` in the checkout,
    without the sandbox's run, every other build arg at its default: it builds."""
    done, tag = by_hand
    assert done.returncode == 0, done.stdout[-4000:] + done.stderr[-4000:]
    assert docker("image", "inspect", tag).returncode == 0


@builds_here
def test_inst38_without_build_tools_no_recipe_tool_is_installed(by_hand):
    """INST-38: built without a BUILD_TOOLS build arg: none of project-setup's recipe tools."""
    done, tag = by_hand
    assert done.returncode == 0, done.stderr[-4000:]
    installed = [r for r in RECIPES if has(tag, r)]
    assert installed == [], f"recipe tools in an image built without BUILD_TOOLS: {installed}"


@builds_here
def test_inst38_an_empty_build_tools_installs_no_recipe_tool():
    """INST-38: built with an empty BUILD_TOOLS: none of project-setup's recipe tools."""
    tag = "claude-agent:acceptance-empty-tools"
    done = docker("build", "-t", tag, "--build-arg", "AGENT=claude", "--build-arg", "BUILD_TOOLS=",
                  "--build-arg", "ENABLED_PLUGINS=project-setup", ".")
    try:
        assert done.returncode == 0, done.stderr[-4000:]
        installed = [r for r in RECIPES if has(tag, r)]
        assert installed == [], f"recipe tools in an image built with BUILD_TOOLS empty: {installed}"
    finally:
        docker("rmi", tag)


@builds_here
def test_inst47_the_recipes_named_and_no_other_recipes():
    """INST-47: BUILD_TOOLS naming some recipes: their tools, and no other recipe's."""
    tag = "claude-agent:acceptance-some-tools"
    done = docker("build", "-t", tag, "--build-arg", "AGENT=claude", "--build-arg", "BUILD_TOOLS=python-pip terraform",
                  "--build-arg", "ENABLED_PLUGINS=project-setup", ".")
    try:
        assert done.returncode == 0, done.stderr[-4000:]
        found = {r: has(tag, r) for r in RECIPES}
        assert found == {"python-pip": True, "terraform": True, "ruff": False, "chromium": False, "playwright": False}, found
    finally:
        docker("rmi", tag)


@builds_here
def test_inst131_a_tool_no_recipe_has_fails_the_build_naming_it():
    """INST-131: BUILD_TOOLS naming a tool that is no recipe of project-setup's: the build fails,
    naming it."""
    tag = "claude-agent:acceptance-unknown-tool"
    done = docker("build", "-t", tag, "--progress=plain", "--build-arg", "AGENT=claude",
                  "--build-arg", "BUILD_TOOLS=python-pip no-such-recipe-xyz", "--build-arg", "ENABLED_PLUGINS=project-setup", ".")
    docker("rmi", tag)
    assert done.returncode != 0, "the build succeeded"
    assert "no-such-recipe-xyz" in done.stdout + done.stderr
