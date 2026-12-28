"""An image a plugin had built that comes out under one of the sandbox's own names (SBX-53): a recipe that takes an image as it is makes the very same one, whose other names it then has. On a real Docker, as the acceptance tests of the
images a plugin has built (their Port)."""
import pytest
from support.harness import load
from orchestration.host.image import REPOSITORY

theirs = load("src/services/sandbox/tests/acceptance/test_built_images.py")
pytestmark = theirs.pytestmark
port = theirs.port


@pytest.mark.parametrize("who", theirs.WHO)
def test_SBX_53_an_image_that_came_out_under_a_name_of_the_sandboxs_is_removed_and_the_build_refused(port, who):
    """Somebody has given an image without any label of the sandbox's a name of its own (`REPOSITORY:<tag>`); `FROM` that name and nothing else: `refused`, naming the operation and that name, and no image of the plugin's is left."""
    assert port.build(f"FROM scratch\nLABEL of={port.mark}\n").get("ok", {}).get("exit") == 0
    own = f"{REPOSITORY}:t{port.mark}"
    theirs.docker("tag", port.name, own)
    said = port.build(f"FROM {own}\n", tag=":second", who=who)
    assert theirs.refused(said, "image.build", own), said
    assert port.name + ":second" not in sum(port.images().values(), [])
    assert "error" in port.start(f"{port.name}:second", who=who, command="/none")
