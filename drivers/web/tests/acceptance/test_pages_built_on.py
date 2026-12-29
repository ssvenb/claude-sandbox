"""Acceptance test: REQUIREMENTS.md › Components, CMP-22: the web driver's manifest says that it hands out the pages (`pages`), so a ready pull request that
changes the driver runs the tests of `web` too, and one that changes `web` none of the driver's. Asked of .github/ci.py, as the workflow asks it."""
import json
import subprocess
import sys

from support.harness import REPO

DRIVER, PAGES = "drivers/web", "web"


def runs(path) -> str:
    done = subprocess.run([sys.executable, "-I", ".github/ci.py", "pull"], cwd=REPO, input=path, capture_output=True, text=True, check=True)
    said = dict(line.split("=", 1) for line in done.stdout.splitlines())
    return " ".join(["", said["unit"], said["vitest"], *(part["tests"] for part in json.loads(said["pages"]))])


def test_cmp_22_the_pages_are_built_on_the_driver_that_hands_them_out():
    assert json.loads((REPO / DRIVER / "driver.json").read_text()).get("pages") is True, "CMP-22: the manifest does not say it"
    after = runs(f"{DRIVER}/main.py")
    assert f" {DRIVER}/tests/unit" in after and f" {PAGES}/tests/unit" in after and f" {PAGES}/tests/e2e/integration" in after, after


def test_cmp_22_the_driver_is_not_built_on_the_pages():
    after = runs(f"{PAGES}/src/App.tsx")
    assert f" {PAGES}/tests/unit" in after and DRIVER not in after, after
