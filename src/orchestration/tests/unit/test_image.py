"""src/orchestration/host/image.py: the image's build on the host; configure-build-cache.sh."""
import json
import os
import subprocess
import sys

import pytest
from support.harness import REPO

from orchestration.host import image

GB = 1024 ** 3


@pytest.mark.parametrize("value, size", [
    ("40GB", 40 * GB), ("2gb", 2 * GB), ("512MB", 512 * 1024 ** 2), ("2 GiB", 2 * GB), ("1.5G", int(1.5 * GB)),
    ("1T", 1024 * GB), (1000, 1000), ("1000", 1000), ("lots", None), ("", None), (True, None), ("4XB", None),
])
def test_sizes_read_as_docker_reads_them(value, size):
    assert image.parse_size(value) == size


@pytest.mark.parametrize("content, says", [
    (None, "sets no build cache limit"),                                        # no daemon.json
    ("", "sets no build cache limit"),
    ("{}", "sets no build cache limit"),
    ('{"builder": {"gc": {"enabled": true}}}', "sets no build cache size"),
    ('{"builder": {"gc": {"enabled": true, "defaultKeepStorage": "2GB"}}}', "keeps only 2GB"),
    ('{"builder": {"gc": {"defaultKeepStorage": "20GB"}}}', "keeps only 20GB"),
    ('{"builder": {"gc": {"defaultMaxUsedSpace": "10GB", "defaultKeepStorage": "100GB"}}}', "keeps only 10GB"),  # the newer name wins
])
def test_a_build_cache_under_40gb_is_a_problem(tmp_path, content, says):
    path = tmp_path / "daemon.json"
    if content is not None:
        path.write_text(content)
    assert says in image.cache_problem(path) and str(path) in image.cache_problem(path)


@pytest.mark.parametrize("content", [
    '{"builder": {"gc": {"enabled": true, "defaultKeepStorage": "40GB"}}}',
    '{"builder": {"gc": {"defaultKeepStorage": "1TB"}}}',
    '{"builder": {"gc": {"defaultMaxUsedSpace": "100GB", "defaultKeepStorage": "1GB"}}}',  # the newer name wins
    '{"builder": {"gc": {"enabled": false}}}',                                             # never evicts
])
def test_a_build_cache_of_40gb_or_more_is_none(tmp_path, content):
    path = tmp_path / "daemon.json"
    path.write_text(content)
    assert image.cache_problem(path) is None


@pytest.mark.parametrize("content", ["{not json", "[1]"])
def test_a_daemon_json_that_is_no_object_is_not_overwritten(tmp_path, content):
    path = tmp_path / "daemon.json"
    path.write_text(content)
    with pytest.raises(ValueError):
        image.cache_problem(path)
    with pytest.raises(ValueError):
        image.configured(path)


@pytest.mark.parametrize("gc, configured", [
    (None, {"enabled": True, "defaultKeepStorage": "40GB"}),
    ({"enabled": False, "defaultKeepStorage": "2GB", "policy": []}, {"enabled": True, "defaultKeepStorage": "40GB", "policy": []}),
    ({"defaultMaxUsedSpace": "10GB"}, {"enabled": True, "defaultMaxUsedSpace": "40GB", "defaultKeepStorage": "40GB"}),
])
def test_the_configured_file_keeps_what_else_it_says(tmp_path, gc, configured):
    path = tmp_path / "daemon.json"
    other = {"features": {"containerd-snapshotter": False}, "log-driver": "local"}
    path.write_text(json.dumps({**other, **({"builder": {"gc": gc}} if gc is not None else {})}))
    assert json.loads(image.configured(path)) == {**other, "builder": {"gc": configured}}
    path.unlink()
    if gc is None:  # no file at all
        assert json.loads(image.configured(path)) == {"builder": {"gc": configured}}


# --- configure-build-cache.sh, as install-host.sh runs it------------------------------------

SCRIPT = REPO / "src/orchestration/host/configure-build-cache.sh"


def _configure(tmp_path, content, systemd=True, running="", service=True, stubs=True):
    """The script over a daemon.json in tmp_path, with Docker (`running`: the id of a container that runs, none of the services')
    and its restart stood in for (`service`: whether there is one); `stubs` off: by the stand-ins that are there."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    log = tmp_path / "restarts"
    if stubs:
        (bin_dir / "systemctl").write_text(f'#!/bin/sh\n[ "$1" = cat ] && exit {0 if systemd else 1}\necho "systemctl $*" >>"{log}"\n')
        (bin_dir / "service").write_text(f'#!/bin/sh\necho "service $*" >>"{log}"\n')
        (bin_dir / "docker").write_text(f'#!/bin/sh\ncase "$1" in ps) printf "%s" "{running}" ;; inspect) echo \'[{{"Id": "{running}", "Name": "/x", "Config": {{"Labels": {{}}}}}}]\' ;; esac\n')
        for stub in ("systemctl", "service", "docker"):
            (bin_dir / stub).chmod(0o755)
        if not service:
            (bin_dir / "service").unlink()
    path = tmp_path / "etc/docker/daemon.json"
    if content is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    env = {**os.environ, "PATH": f"{bin_dir}:/usr/bin:/bin"}
    done = subprocess.run([SCRIPT, sys.executable, path], env=env, capture_output=True, text=True)
    done.path, done.restarts = path, [c for c in log.read_text().splitlines() if "restart" in c] if log.exists() else []
    return done


def test_a_small_build_cache_is_set_to_40gb_and_docker_restarted(tmp_path):
    old = '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}, "log-driver": "local"}'
    done = _configure(tmp_path, old)
    assert done.returncode == 0, done.stderr
    assert "keeps only 2GB" in done.stderr and "set to 40GB" in done.stdout
    assert json.loads(done.path.read_text()) == {
        "builder": {"gc": {"enabled": True, "defaultKeepStorage": "40GB"}}, "log-driver": "local"}
    assert (done.path.parent / "daemon.json.bak").read_text() == old
    assert done.restarts == ["systemctl restart docker"]
    again = _configure(tmp_path, None)  # once: the next install finds it set
    assert again.returncode == 0 and "keeps 40GB or more" in again.stdout and again.restarts == done.restarts


def test_no_daemon_json_is_created_and_docker_restarted_without_systemd(tmp_path):
    done = _configure(tmp_path, None, systemd=False)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.path.read_text()) == {"builder": {"gc": {"enabled": True, "defaultKeepStorage": "40GB"}}}
    assert not (done.path.parent / "daemon.json.bak").exists() and done.restarts == ["service docker restart"]


@pytest.mark.parametrize("content", ["{not json", "[1]"])
def test_a_daemon_json_it_cannot_read_is_left_alone_with_a_status_of_its_own(tmp_path, content):
    """INST-104: status 2, which install-host.sh stops on, naming the file."""
    done = _configure(tmp_path, content)
    assert done.returncode == 2 and "could not be read" in done.stderr and str(done.path) in done.stderr
    assert done.path.read_text() == content and done.restarts == []
    assert not (done.path.parent / "daemon.json.bak").exists()


def _systemd(tmp_path, *, starts=True):
    """A systemd whose docker.service was started too often: it refuses to start it, leaving it failed, until
    `reset-failed`; with `starts` off it never starts."""
    state = tmp_path / "docker.state"
    stub = tmp_path / "bin/systemctl"
    stub.write_text(f"""#!/bin/sh
echo "systemctl $*" >>"{tmp_path}/restarts"
case "$1" in
  reset-failed) echo reset >"{state}" ;;
  show) sed s/reset/inactive/ "{state}" ;;
  restart) if [ {int(starts)} = 1 ] && grep -q reset "{state}"; then echo active >"{state}"
           else echo failed >"{state}"; echo "start of the service was attempted too often" >&2; exit 1; fi ;;
esac
""")
    return state


def test_docker_is_restarted_though_systemd_has_seen_it_start_too_often(tmp_path):
    """INST-49 regression: Sysbox's package had just restarted Docker, systemd refused one more start, and Docker stayed down."""
    _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "40GB"}}}')  # makes the stand-ins
    state = _systemd(tmp_path)
    state.write_text("active\n")
    done = _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}', stubs=False)
    assert done.returncode == 0, done.stderr
    assert state.read_text() == "active\n" and "and Docker restarted" in done.stdout


def test_a_docker_that_does_not_start_again_is_said_and_the_next_run_starts_it(tmp_path):
    """INST-49 regression: the failed restart was said as a build cache that is not set, and the next run, finding it set,
    left Docker down."""
    _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "40GB"}}}')
    state = _systemd(tmp_path, starts=False)
    state.write_text("active\n")
    done = _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}', stubs=False)
    assert done.returncode == 3 and "Docker did not start and is down" in done.stderr
    assert json.loads(done.path.read_text())["builder"]["gc"]["defaultKeepStorage"] == "40GB"
    still = _configure(tmp_path, None, stubs=False)
    assert still.returncode == 3 and "Docker did not start and is down" in still.stderr
    _systemd(tmp_path)
    again = _configure(tmp_path, None, stubs=False)
    assert again.returncode == 0, again.stderr
    assert state.read_text() == "active\n" and "keeps 40GB or more" in again.stdout
    assert _configure(tmp_path, None, stubs=False).restarts == again.restarts  # a running one is left alone


def test_with_no_way_to_restart_docker_the_file_is_set_with_a_status_of_its_own(tmp_path):
    """INST-49 regression: status 3, set but not restarted, which install-host.sh says as such."""
    done = _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}', systemd=False, service=False)
    assert done.returncode == 3 and "found no way to restart Docker" in done.stderr
    assert json.loads(done.path.read_text())["builder"]["gc"]["defaultKeepStorage"] == "40GB"


def test_under_running_containers_it_changes_nothing(tmp_path):
    """INST-15, INST-41: its restart would stop them: it says so, and the next run (with none running) sets it."""
    old = '{"builder": {"gc": {"defaultKeepStorage": "2GB"}}}'
    done = _configure(tmp_path, old, running="abc123")
    assert done.returncode == 1 and "containers are running" in done.stderr
    assert done.path.read_text() == old and done.restarts == [] and not (done.path.parent / "daemon.json.bak").exists()
    done = _configure(tmp_path, '{"builder": {"gc": {"defaultKeepStorage": "40GB"}}}', running="abc123")
    assert done.returncode == 0 and "keeps 40GB or more" in done.stdout


def test_install_host_sh_configures_the_build_cache_with_the_systems_python():
    """Not the venv's: root runs install-host.sh from a copy of its own, with no venv (#151)."""
    assert 'src/orchestration/host/configure-build-cache.sh" python3' in (REPO / "install-host.sh").read_text()
    assert "configure-build-cache" not in (REPO / "install.sh").read_text()


def _hash(text):
    import hashlib
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def test_a_sessions_tag_is_its_agent_its_project_or_group_and_their_hash():
    """INST-33: claude-agent:<agent>-<project>-<hash>, claude-agent:<agent>-group-<group>-<hash>."""
    assert image.tag("claude", "project", "my-app") == f"claude-agent:claude-my-app-{_hash('claude:project:my-app')}"
    assert image.tag("claude", "group", "team") == f"claude-agent:claude-group-team-{_hash('claude:group:team')}"
    # What a tag may not hold is a -; the part before the hash cut to fit 128 characters.
    assert image.tag("claude", "project", "Mein Projekt/ü") == \
        f"claude-agent:claude-Mein-Projekt---{_hash('claude:project:Mein Projekt/ü')}"
    long = image.tag("claude", "project", "x" * 200)
    assert len(long) == len("claude-agent:") + 128 and long.endswith("x-" + _hash("claude:project:" + "x" * 200))


@pytest.mark.parametrize("first, second", [(("project", "a b"), ("project", "a-b")),
                                           (("project", "x" * 200 + "1"), ("project", "x" * 200 + "2")),
                                           (("project", "group-team"), ("group", "team")),
                                           (("project", "test"), ("group", "test"))])
def test_two_projects_or_groups_never_share_a_tag(first, second):
    """INST-132: whatever their names."""
    assert image.tag("claude", *first) != image.tag("claude", *second)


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
    (tmp_path / "plugins/p/tests").mkdir()
    (tmp_path / "plugins/p/tests/test_p.py").write_text("1")
    (tmp_path / ".dockerignore").write_text("**/__pycache__/\n**/*.private-key.pem\nplugins/*/tests/\n")
    (tmp_path / "src").mkdir()
    (tmp_path / "src/boot.sh").write_text("boot")
    (tmp_path / "src/other.py").write_text("not copied")
    (tmp_path / "Dockerfile").write_text("FROM x AS a\nCOPY --from=a /bin /bin\nCOPY plugins /opt/plugins\n"
                                         "COPY --chown=0:0 src/boot.sh \\\n    /usr/local/bin/\n")
    return tmp_path


def test_the_files_the_dockerfile_copies_are_its_inputs():
    assert image.copied(REPO / "Dockerfile")[:3] == ["agents", "plugins", "src/orchestration/container/sandbox-node-bins.sh"]


def test_a_builds_inputs_are_the_dockerfile_the_files_it_copies_and_the_build_args(tmp_path):
    sandbox = _sandbox(tmp_path)
    assert image.copied(sandbox / "Dockerfile") == ["plugins", "src/boot.sh"]
    args = ["--build-arg", "AGENT_VERSION=1"]
    first = image.inputs(sandbox, args)
    assert image.inputs(sandbox, args) == first
    (sandbox / "src/other.py").write_text("changed")                     # not in the image
    (sandbox / "plugins/p/__pycache__/x.pyc").write_text("2")            # .dockerignore'd
    (sandbox / "plugins/p/k.private-key.pem").write_text("secret")
    (sandbox / "plugins/p/tests/test_p.py").write_text("2")              # .dockerignore'd, a pattern of its own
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
