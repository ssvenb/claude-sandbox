"""src/orchestrator/image.py: the image's build on the host."""
import subprocess
import sys

import pytest

from conftest import REPO
from orchestrator import image

GB = 1024 ** 3


@pytest.mark.parametrize("value, size", [
    ("40GB", 40 * GB), ("2gb", 2 * GB), ("512MB", 512 * 1024 ** 2), ("2 GiB", 2 * GB), ("1.5G", int(1.5 * GB)),
    ("1T", 1024 * GB), (1000, 1000), ("1000", 1000), ("lots", None), ("", None), (True, None), ("4XB", None),
])
def test_sizes_read_as_docker_reads_them(value, size):
    assert image.parse_size(value) == size


@pytest.mark.parametrize("content, says", [
    (None, "default limit"),                                                    # no daemon.json
    ("{}", "sets no build cache limit"),
    ('{"builder": {"gc": {"enabled": true}}}', "sets no build cache size"),
    ('{"builder": {"gc": {"enabled": true, "defaultKeepStorage": "2GB"}}}', "keeps only 2GB"),
    ('{"builder": {"gc": {"defaultMaxUsedSpace": "10GB"}}}', "keeps only 10GB"),
    ("{not json", "could not be read"),
])
def test_a_build_cache_too_small_for_the_image_is_said_with_the_fix(tmp_path, content, says):
    path = tmp_path / "daemon.json"
    if content is not None:
        path.write_text(content)
    warning = image.cache_warning(path)
    assert says in warning
    assert '"defaultKeepStorage": "40GB"' in warning and str(path) in warning and "restart Docker" in warning


@pytest.mark.parametrize("content", [
    '{"builder": {"gc": {"enabled": true, "defaultKeepStorage": "40GB"}}}',
    '{"builder": {"gc": {"defaultKeepStorage": "20GB"}}}',
    '{"builder": {"gc": {"defaultMaxUsedSpace": "100GB", "defaultKeepStorage": "1GB"}}}',  # the newer name wins
    '{"builder": {"gc": {"enabled": false}}}',                                             # never evicts
])
def test_a_big_enough_cache_says_nothing(tmp_path, content):
    path = tmp_path / "daemon.json"
    path.write_text(content)
    assert image.cache_warning(path) is None


def test_install_sh_runs_the_check_as_a_script(tmp_path):
    path = tmp_path / "daemon.json"
    path.write_text('{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}')
    script = REPO / "src/orchestrator/image.py"
    done = subprocess.run([sys.executable, "-I", script, "check-cache", path], capture_output=True, text=True)
    assert done.returncode == 0 and "keeps only 2GB" in done.stdout
    path.write_text('{"builder": {"gc": {"defaultKeepStorage": "40GB"}}}')
    done = subprocess.run([sys.executable, "-I", script, "check-cache", path], capture_output=True, text=True)
    assert (done.returncode, done.stdout) == (0, "")
    assert 'image.py" check-cache' in (REPO / "install.sh").read_text()
