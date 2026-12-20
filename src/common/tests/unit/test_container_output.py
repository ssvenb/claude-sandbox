"""src/common/container/output.sh: the container side's warn and die (LOG-40)."""
import subprocess

from support.harness import REPO

HELPER = REPO / "src/common/container/output.sh"


def run(body: str, shell: str = "sh"):
    return subprocess.run([shell, "-c", f'set -eu\n. "{HELPER}"\n{body}'], capture_output=True, text=True, timeout=30)


def test_warn_keeps_its_message_as_given_and_goes_on_under_set_eu():
    done = run('warn "vpn: NetBird enrollment failed — see /var/log/netbird.log"\necho ON')
    assert (done.returncode, done.stdout, done.stderr) == (0, "ON\n", "⚠️  vpn: NetBird enrollment failed — see /var/log/netbird.log\n")


def test_die_in_a_sourced_stage_ends_the_shell_that_sourced_it(tmp_path):
    """LOG-44: a stage script is sourced, so its die ends the boot's shell, not the script alone."""
    stage = tmp_path / "root-init.sh"
    stage.write_text('die "p: no token"\necho SAME\n')
    done = run(f'. "{stage}"\necho BOOT')
    assert (done.returncode, done.stdout, done.stderr) == (1, "", "❌ p: no token\n")
