"""src/orchestration/container: the image's entrypoint and the part of the boot that runs as 'node'.
Layer 2 knows no plugin, agent or service: it offers two places to run a script during the boot,
which the image fills. (What the entrypoint does as root, the image's boot tests cover: tests/e2e.)"""
import re
import subprocess

from support.harness import REPO

HERE = REPO / "src/orchestration/container"


def test_the_agent_stage_is_whatever_the_image_put_in_its_place(tmp_path):
    """agent-setup.sh: node's home, then $SANDBOX_LIB/boot/agent-stage.sh, sourced: a failure there fails the boot."""
    (tmp_path / "boot").mkdir()
    (tmp_path / "boot/agent-stage.sh").write_text('echo "staged with HOME=$HOME"\n[ -z "${FAIL:-}" ] || false\necho done\n')
    run = lambda **env: subprocess.run(["sh", HERE / "agent-setup.sh"], capture_output=True, text=True,  # noqa: E731
                                       env={"PATH": "/usr/bin:/bin", "HOME": "/root", "SANDBOX_LIB": str(tmp_path), **env})
    done = run()
    assert (done.returncode, done.stdout) == (0, "staged with HOME=/home/node\ndone\n")
    failed = run(FAIL="1")
    assert failed.returncode != 0 and "done" not in failed.stdout


def test_the_entrypoint_runs_the_root_stage_then_hands_off_to_node():
    """Read off the script (it needs root): the root stage where the image put it, before the drop
    to node, which carries on with agent-setup.sh."""
    script = (HERE / "entrypoint.sh").read_text()
    root, drop = script.index('. "$SANDBOX_LIB/boot/root-stage.sh"'), script.index("exec setpriv --reuid=node")
    assert script.index("chown node:node") < root < drop
    assert script.rstrip().endswith('"$SANDBOX_LIB/orchestration/container/agent-setup.sh"')


def test_layer_two_names_no_plugin_agent_or_service_in_the_boot():
    for name in ("entrypoint.sh", "agent-setup.sh"):
        code = re.sub(r"^\s*#.*$", "", (HERE / name).read_text(), flags=re.M)
        assert not re.search(r"plugin|agent_|credential|interfaces|services", code, re.I), name


def test_the_image_puts_the_driver_interfaces_stages_in_those_places():
    dockerfile = (REPO / "Dockerfile").read_text()
    assert "ln -s interfaces/driver/container /usr/local/lib/sandbox/boot" in dockerfile
    assert 'ENTRYPOINT ["/usr/local/lib/sandbox/orchestration/container/entrypoint.sh"]' in dockerfile
    assert {p.name for p in (REPO / "src/interfaces/driver/container").iterdir()} == {"root-stage.sh", "agent-stage.sh"}
