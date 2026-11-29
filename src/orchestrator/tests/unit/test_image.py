"""src/orchestrator/image.py: the image's build on the host."""
import subprocess
import sys

import pytest
from support.harness import REPO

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


def test_a_variants_tag_is_its_build_args_but_the_cli_version():
    one = image.tag("claude", ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION=1", "--build-arg", "BUILD_NODE=22"])
    assert one.startswith("claude-agent:claude-") and len(one) == len("claude-agent:claude-") + 12
    assert image.tag("claude", ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION=2", "--build-arg", "BUILD_NODE=22"]) == one
    assert image.tag("claude", ["--build-arg", "AGENT=claude", "--build-arg", "AGENT_VERSION=1", "--build-arg", "BUILD_NODE=24"]) != one
    assert image.tag("claude", ["--build-arg", "BUILD_NODE=22", "--build-arg", "AGENT=claude"]) == one  # order aside


def test_the_build_lock_lives_in_the_state_dir(tmp_path):
    assert image.lock_file({"HOME": str(tmp_path)}) == tmp_path / ".local/state/claude-sandbox/build.lock"
    assert image.lock_file({"HOME": "/x", "XDG_STATE_HOME": str(tmp_path)}) == tmp_path / "claude-sandbox/build.lock"


def test_the_build_lock_waits_for_the_build_holding_it(tmp_path):
    import threading
    path, said, order = tmp_path / "state/build.lock", [], []
    with image.build_lock(path, say=said.append):
        assert said == []  # free: taken at once, nothing said
        second = threading.Thread(target=lambda: image.build_lock(path, say=said.append).__enter__() or order.append("second"))
        second.start()
        second.join(0.5)
        assert second.is_alive() and said == ["⏳ Waiting for another session's image build to finish"]
        order.append("first")
    second.join(5)
    assert order == ["first", "second"]


def _final_stage_runs():
    """The Dockerfile's last stage, as (RUN instruction, the ARGs declared before it) pairs."""
    text = (REPO / "Dockerfile").read_text().replace("\\\n", " ")
    lines = [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]
    stage = lines[max(i for i, line in enumerate(lines) if line.startswith("FROM ")) + 1:]
    args, runs = [], []
    for line in stage:
        if line.startswith("ARG "):
            args.append(line.split()[1].split("=")[0])
        elif line.startswith("RUN "):
            runs.append((line, list(args)))
    return runs


def test_the_heavy_recipes_layer_is_keyed_on_its_own_build_args_alone():
    """Regression (#146): every plugin installed in one RUN with every project's build args in
    scope, so another Node or one extra pip package rebuilt Chromium and Playwright too."""
    runs = _final_stage_runs()
    [(tools, before)] = [r for r in runs if "project-setup/install.sh tools" in r[0]]
    assert before == ["EXTRA_CA_CERTS", "BUILD_TOOLS"]
    assert "source=/i/plugins/project-setup," in tools  # its install.sh alone, not every plugin's
    order = [i for i, (run, _) in enumerate(runs)
             if "install.sh tools" in run or "/tmp/plugins/*/install.sh" in run or "install.sh extras" in run]
    assert len(order) == 3 and order == sorted(order)
    plugins_args = next(a for run, a in runs if "/tmp/plugins/*/install.sh" in run)
    assert not {"BUILD_NODE", "BUILD_TOOLS_APT", "BUILD_TOOLS_NPM", "BUILD_TOOLS_PIP"} & set(plugins_args)
    assert "[ \"$name\" != project-setup ] || continue" in next(run for run, _ in runs if "/tmp/plugins/*/install.sh" in run)


def _sandbox(tmp_path):
    (tmp_path / "plugins/p/bin").mkdir(parents=True)
    (tmp_path / "plugins/p/install.sh").write_text("echo hi")
    (tmp_path / "plugins/p/__pycache__").mkdir()
    (tmp_path / "plugins/p/__pycache__/x.pyc").write_text("1")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/boot.sh").write_text("boot")
    (tmp_path / "src/other.py").write_text("not copied")
    (tmp_path / "Dockerfile").write_text("FROM x AS a\nCOPY --from=a /bin /bin\nCOPY plugins /opt/plugins\n"
                                         "COPY --chown=0:0 src/boot.sh \\\n    /usr/local/bin/\n")
    return tmp_path


def test_the_files_the_dockerfile_copies_are_its_inputs():
    assert image.copied(REPO / "Dockerfile")[:3] == ["agents", "plugins", "src/contract/container/sandbox-node-bins.sh"]


def test_a_builds_inputs_are_the_dockerfile_the_files_it_copies_and_the_build_args(tmp_path):
    sandbox = _sandbox(tmp_path)
    assert image.copied(sandbox / "Dockerfile") == ["plugins", "src/boot.sh"]
    args = ["--build-arg", "AGENT_VERSION=1"]
    first = image.inputs(sandbox, args)
    assert image.inputs(sandbox, args) == first
    (sandbox / "src/other.py").write_text("changed")                     # not in the image
    (sandbox / "plugins/p/__pycache__/x.pyc").write_text("2")            # .dockerignore'd
    (sandbox / "plugins/p/k.private-key.pem").write_text("secret")
    assert image.inputs(sandbox, args) == first
    assert image.inputs(sandbox, ["--build-arg", "AGENT_VERSION=2"]) != first  # a new CLI
    for change in (lambda: (sandbox / "plugins/p/install.sh").write_text("echo ho"),
                   lambda: (sandbox / "plugins/p/install.sh").chmod(0o755),
                   lambda: (sandbox / "plugins/p/bin/new").write_text(""),
                   lambda: (sandbox / "src/boot.sh").write_text("boot2"),
                   lambda: (sandbox / "Dockerfile").write_text((sandbox / "Dockerfile").read_text() + "RUN true\n")):
        before = image.inputs(sandbox, args)
        change()
        assert image.inputs(sandbox, args) != before
