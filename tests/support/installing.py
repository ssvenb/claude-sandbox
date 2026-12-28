"""install.sh and install-host.sh on a host of stand-ins, for the integration tests of the installers and of what a driver has them do: the fixture `host`, for whoever imports it."""
import pytest
from support.harness import REPO
from support.standins import pages_driver

from acceptance import installers
from acceptance.services import BLOCKS, drop_block, new_block
from acceptance.stack_stub import Stack

PAGES = pages_driver().name  # the driver whose containers' image takes the pages built: left out where they are not what is tested


class Host(installers.Host):
    """The acceptance tests' host of stand-ins, with what install.sh finds of the services' stack on one that root has set up (stack_stub.py): a Docker
    broker, and services that answer."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        self.stack = Stack(self.home, BLOCKS[-1].value)

    def run(self, *args, missing=(), env=None):
        self.without(*missing)
        done = super().run(*args, env=env)
        try:
            done.keep = self.keep()
        except AttributeError:  # daemon.json is no JSON object
            done.keep = None
        return done

    def install(self, *args, missing=()):
        return self.run(REPO / "install.sh", "--yes", "--skip", PAGES, "--no-launchers", *args, missing=missing)

    def install_host(self, *args, root=REPO):
        return self.run(root / "install-host.sh", "--user", "svc", *args)


@pytest.fixture
def host(tmp_path):
    block = new_block()
    found = Host(tmp_path)
    yield found
    found.close()
    drop_block(block)


def calls(done, *prefixes):
    return [c for c in done.log if c.startswith(prefixes)]
