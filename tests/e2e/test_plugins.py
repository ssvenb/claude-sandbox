"""What each plugin, and the agent that the image is of, has to show in the real image: the `test_*` functions of its tests/image/cases.py, collected here, since the
image is built once for all (tests/support/image.py)."""
import pytest
from support.image import BASE, cases

pytestmark = pytest.mark.skipif(not BASE, reason="SANDBOX_E2E_IMAGE is not set")

for component, its in cases().items():
    for name, case in vars(its).items():
        if name.startswith("test_"):
            globals()[f"test_{component.replace('-', '_')}__{name.removeprefix('test_')}"] = case
