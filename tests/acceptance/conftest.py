"""The installers' acceptance tests: `host`, a host of stand-ins (installers.py) for one test, and `user`, one on which install.sh finds root's part and the services' stack (stack_stub.py)."""
import shutil

import pytest

from support.harness import REPO

from acceptance.ci_tree import PAGES
from acceptance.installers import A, Host, drivers
from acceptance.stack_stub import template_version


@pytest.fixture
def host(tmp_path):
    made = Host(tmp_path)
    yield made
    made.close()


@pytest.fixture
def user(host):
    """The host with a user session of systemd, a broker and a stack; `.root` a checkout whose src/, agents/ and plugins/ are its own, and whose driver `a` has a container (CMP-14), its program `drivers/a/main.py`, and so its code in an image (STK-38); `.go(*args, **env)` install.sh run there, the requests of before forgotten."""
    host.session()
    host.root_ = drivers(host, a={**A, "containers": {"a": {"command": ["main.py"]}}})
    (host.root_ / "drivers/a/main.py").write_text("")
    for name in ("src", "agents", "plugins", "Dockerfile", ".dockerignore"):
        (host.root_ / name).unlink()
    ignore = shutil.ignore_patterns("tests", "__pycache__", "node_modules", PAGES)
    for name in ("src", "agents", "plugins"):
        shutil.copytree(REPO / name, host.root_ / name, ignore=ignore)
    for name in ("Dockerfile", ".dockerignore"):
        shutil.copy2(REPO / name, host.root_ / name)
    host.stack.template = template_version(host.root_) or 1

    def go(*args, **env):
        host.stack.asked.clear()
        host.stack.built.clear()
        return host.install(*args, root=host.root_, env=env)
    host.go = go
    return host

from acceptance.services import credentials_service, pytest_runtest_call  # noqa: E402,F401  the credentials service's daemon in a test's HOME
