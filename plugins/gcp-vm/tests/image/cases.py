"""The plugin in the real image, booted (tests/support/image.py): tests/e2e/test_plugins.py runs these with the image's own."""
from support.image import boot

TOOLS = ["ssh", "gcp"]  # on the agent's PATH, or there


def test_ssh_and_its_tool_run(image):
    """Its `ssh gcp`; and `gcp` without arguments: its usage, on the image's python3."""
    assert boot(image, probe="ssh -V 2>/dev/null || echo broken ssh\ngcp >/dev/null 2>&1; [ $? = 1 ] || echo broken gcp").out == ""
