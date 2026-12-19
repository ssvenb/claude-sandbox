"""Acceptance tests of REQUIREMENTS.md › Logging › Shell scripts' container helper (LOG-40):
`src/common/container/output.sh`, sourced by `sh` (the boot's shell) and by `bash`, its `warn` writing
`⚠️  COMPONENT: MESSAGE` to standard error and going on, its `die` writing `❌ COMPONENT: MESSAGE` to
standard error and exiting with status 1 (LOG-39).

The message is given as a caller that names its component would give it (`myplug: …`), with
PLUGIN_NAME set as a stage has it: a helper that puts the component in itself passes as well as one
that takes it from the caller."""
import re
import subprocess
from pathlib import Path

import pytest
from support.harness import REPO

HELPER = REPO / "src/common/container/output.sh"
WARNED = re.compile(r"^⚠️  [a-z][a-z0-9._-]*(?: [a-z][a-z0-9._-]*)*: .*could not start$")
DIED = re.compile(r"^❌ [a-z][a-z0-9._-]*(?: [a-z][a-z0-9._-]*)*: .*no token here$")
SHELLS = ["sh", "bash"]


def run(shell: str, body: str):
    script = f'. "{HELPER}"\n{body}'
    return subprocess.run([shell, "-c", script], capture_output=True, text=True, timeout=30,
                          env={"PATH": "/usr/bin:/bin", "PLUGIN_NAME": "myplug", "LANG": "C.UTF-8"})


def test_LOG_40_the_container_helper_is_in_src_common_container():
    """LOG-40: the container side's warn and die are defined in src/common/container/output.sh."""
    assert HELPER.is_file(), f"LOG-40: {HELPER.relative_to(REPO)} is missing"
    text = HELPER.read_text()
    for name in ("warn", "die"):
        assert re.search(rf"^\s*(?:function\s+)?{name}\s*\(\s*\)", text, re.M), f"LOG-40: the helper defines no {name}"


@pytest.mark.parametrize("shell", SHELLS)
def test_LOG_40_warn_writes_the_warning_to_standard_error_and_goes_on(shell):
    """LOG-40, LOG-39: warn writes one `⚠️  COMPONENT: MESSAGE` line to standard error, nothing to
    standard output, returns 0, and the script goes on."""
    done = run(shell, 'warn "myplug: could not start"\necho WENT-ON')
    assert done.returncode == 0, f"exit {done.returncode}\n{done.stderr}"
    assert done.stdout == "WENT-ON\n", f"LOG-40: warn wrote to standard output or the script stopped: {done.stdout!r}"
    lines = done.stderr.splitlines()
    assert len(lines) == 1 and WARNED.match(lines[0]), f"LOG-40: not `⚠️  COMPONENT: MESSAGE`: {done.stderr!r}"


@pytest.mark.parametrize("shell", SHELLS)
def test_LOG_40_die_writes_the_refusal_to_standard_error_and_exits_with_status_1(shell):
    """LOG-40, LOG-39: die writes one `❌ COMPONENT: MESSAGE` line to standard error, nothing to
    standard output, and exits with status 1: nothing after it runs."""
    done = run(shell, 'die "myplug: no token here"\necho WENT-ON')
    assert done.returncode == 1, f"LOG-40: die exited with {done.returncode}\n{done.stderr}"
    assert "WENT-ON" not in done.stdout and done.stdout == "", f"LOG-40: {done.stdout!r}"
    lines = done.stderr.splitlines()
    assert len(lines) == 1 and DIED.match(lines[0]), f"LOG-40: not `❌ COMPONENT: MESSAGE`: {done.stderr!r}"


@pytest.mark.parametrize("shell", SHELLS)
def test_LOG_40_die_in_a_function_ends_the_script_not_only_the_function(shell):
    """LOG-40: die exits (status 1), not returns: called within a function, the script ends there."""
    done = run(shell, 'f() { die "myplug: no token here"; echo IN-F; }\nf\necho WENT-ON')
    assert done.returncode == 1 and "IN-F" not in done.stdout and "WENT-ON" not in done.stdout, \
        f"LOG-40: exit {done.returncode}, {done.stdout!r}"


def test_LOG_40_the_helper_is_a_posix_shell_file_and_has_no_line_of_its_own_that_runs_anything(tmp_path: Path):
    """LOG-40: sourcing the helper writes nothing and changes no shell option (`set -e` stays as it was)."""
    done = subprocess.run(["sh", "-c", f'. "{HELPER}"; case $- in *e*) echo E;; *) echo NO-E;; esac'],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0 and done.stdout == "NO-E\n" and done.stderr == "", (done.returncode, done.stdout, done.stderr)
