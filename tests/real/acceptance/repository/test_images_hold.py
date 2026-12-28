"""STK-41 (REQUIREMENTS.md › The services' containers): the unit tests across components hold each image of STK-38 to the code and the Python packages that it needs, for step 6.3 of stage 6: they do so (which of tests/unit/'s files it is, is told by the ID in it), they pass on this checkout, and fail on a copy of it whose images have a package that
none of their code imports, naming the image and the package. What the real images have: ../stack/test_stack.py."""
import re
import subprocess
import sys

import pytest

from support.harness import REPO

from acceptance import architecture as arch
from acceptance.stack_stub import OF_THE_SANDBOX

UNNEEDED = "pyyaml"  # a package that uv.lock has for the tests alone


@pytest.fixture(scope="module")
def copy(tmp_path_factory):
    return arch.copy_checkout(tmp_path_factory.mktemp("stk41") / "checkout")


def check(root) -> arch.Verdict:
    """The unit tests across components that are about STK-41, in the checkout `root`."""
    files = [f.relative_to(REPO).as_posix() for f in sorted((REPO / "tests/unit").glob("test_*.py")) if "STK-41" in f.read_text() or "STK_41" in f.read_text()]
    assert files, "STK-41: no unit test across components (tests/unit/) names STK-41"
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider", "-k", "STK_41", *files], cwd=root, capture_output=True, text=True, timeout=600)
    return arch.Verdict(done.returncode, done.stdout + done.stderr)


def test_STK_41_the_check_passes_on_this_checkout(copy):
    """STK-41: each image has what its commands use and nothing beside it."""
    verdict = check(copy)
    assert verdict.code == 0, f"STK-41: {verdict.out[-3000:]}"


def test_STK_41_a_package_that_an_image_does_not_need_fails_the_check_naming_both(copy):
    """STK-41: the package is among the dependencies, and in each of the groups that an image is made of (all but the tests' and the model check's): the check fails, naming one of the images and the package."""
    check(copy)
    file = copy / "pyproject.toml"
    head, mark, tail = file.read_text().partition("[dependency-groups]")
    end = tail.index("\n[tool.uv]")
    groups = re.sub(r"(?m)^(?!dev\b|spec\b)([\w-]+)\s*=\s*\[", rf'\1 = ["{UNNEEDED}>=6", ', tail[:end])
    file.write_text(re.sub(r"(?m)^dependencies = \[", f'dependencies = [\n    "{UNNEEDED}>=6",', head, count=1) + mark + groups + tail[end:])
    locked = subprocess.run(["uv", "lock"], cwd=copy, capture_output=True, text=True)
    assert locked.returncode == 0, f"the check itself: {locked.stderr}"
    verdict = check(copy)
    named = [image for image in OF_THE_SANDBOX if image in verdict.out]
    assert verdict.code != 0 and named and re.search(UNNEEDED, verdict.out, re.I), f"STK-41: the check passes with {UNNEEDED} in the images, or does not name it: {verdict.out[-2500:]}"
