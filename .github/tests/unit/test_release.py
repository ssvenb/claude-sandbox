"""The releases' versions (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-62, CI-63): the rules of .github/release.py by themselves. With git: ../integration/test_release.py; the job as a whole: ../acceptance/test_ci_release.py."""
import pytest
from common.host import Die

from support.harness import REPO


@pytest.fixture(scope="module")
def release():
    import importlib.util
    import os
    import sys
    given = {"GITHUB_REPOSITORY": "o/r", "GITHUB_REPOSITORY_OWNER": "o", "GITHUB_SHA": "0" * 40, "GITHUB_REF_NAME": "main"}
    with pytest.MonkeyPatch.context() as patch:
        for name, value in given.items():
            patch.setenv(name, value)
        patch.setattr(sys, "path", [*sys.path])
        spec = importlib.util.spec_from_file_location("release", REPO / ".github/release.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module
    assert "GH_TOKEN" not in os.environ


@pytest.mark.parametrize("path", ["install-host.sh", "src/broker/broker.py", "src/broker/compose.yml", "src/broker/deep/er.py", "src/common/__init__.py", "src/common/host/__init__.py", "src/orchestration/host/configure-build-cache.sh",
                                  "src/orchestration/host/image.py", "drivers/any/driver.json", "src/services/any/service.json", "src/services/any/host/contract.py", "src/services/interface/connection.py",
                                  "src/services/interface/server/ready.py", "src/interfaces/driver/host/kinds.py"])
def test_what_the_host_and_the_containers_share(release, path):
    """CI-63: each row of its table."""
    assert release.shared(path)


@pytest.mark.parametrize("path", ["install.sh", "src/broker/README.md", "src/broker/spec/SECURITY.md", "src/broker/tests/unit/test_stack.py", "src/services/interface/tests/unit/test_a.py", "src/services/interface/spec/REQUIREMENTS.md", "src/common/container/__init__.py", "src/common/host/logs.py",
                                  "src/orchestration/host/stack.py", "drivers/any/main.py", "drivers/any/deep/driver.json", "drivers/driver.json", "src/services/any/host/daemon.py", "src/services/any/tests/contract.py", "src/interfaces/driver/host/executor.py", "plugins/any/plugin.json",
                                  "examples/install-host.sh", "install-hostXsh", "VERSION", "README.md"])
def test_what_they_do_not_share(release, path):
    """CI-63: nothing in a tests/ or spec/ folder, no README.md, and no other file."""
    assert not release.shared(path)


@pytest.mark.parametrize("last, said, changed, differs, version", [
    (None, (0, 1), [], False, (0, 1, 0)), (None, (2, 3), ["install-host.sh"], True, (2, 3, 0)),
    ((0, 1, 4), (0, 1), [], False, None), ((0, 1, 4), (0, 1), ["README.md"], False, None), ((0, 1, 9), (0, 1), ["install.sh"], True, (0, 1, 10)),
    ((0, 1, 4), (0, 1), ["README.md", "install-host.sh"], True, (0, 2, 0)), ((0, 9, 4), (0, 1), ["install-host.sh"], False, (0, 10, 0)),
    ((0, 1, 4), (0, 2), [], False, (0, 2, 0)), ((0, 9, 4), (0, 10), [], True, (0, 10, 0)), ((0, 9, 4), (1, 0), ["install-host.sh"], True, (1, 0, 0)), ((1, 0, 0), (0, 9), [], True, (1, 0, 1)),
])
def test_the_next_version(release, last, said, changed, differs, version):
    """CI-62: by the first rule that applies; numbers, not words, are compared."""
    assert release.decide(last, said, changed, lambda: differs) == version


@pytest.mark.parametrize("text, said", [("0.1\n", (0, 1)), ("12.34", (12, 34))])
def test_what_VERSION_says(release, text, said):
    assert release.least(text) == said


@pytest.mark.parametrize("text", ["", "1", "0.1.0\n", "v0.1\n", " 0.1\n", "0.1\n\n", "0.1\n0.2\n"])
def test_a_VERSION_that_says_none_is_refused(release, text):
    with pytest.raises(Die, match="VERSION"):
        release.least(text)
