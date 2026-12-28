"""Acceptance test of the Python in the real image (REQUIREMENTS.md: SVC-86). CI's image job runs it: it has built SANDBOX_E2E_IMAGE."""
import os

import pytest

from acceptance.real_docker import docker

BASE = os.environ.get("SANDBOX_E2E_IMAGE")
pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set (CI's image job sets it)")


def test_SVC_86_the_image_holds_a_python_that_speaks_the_services_wire():
    """SVC-86: the image's python3 is 3.13 or later, and its ssl has TLS 1.3 with external pre-shared keys."""
    said = docker("run", "--rm", "--entrypoint", "python3", BASE, "-I", "-c",
                  "import ssl, sys; print(sys.version_info[:2] >= (3, 13), ssl.HAS_PSK, ssl.HAS_TLSv1_3)")
    assert said.split() == ["True", "True", "True"], f"SVC-86: {said}"
