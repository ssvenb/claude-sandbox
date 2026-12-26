"""tests/support/harness.py: the stand-ins it puts on PATH."""
import shutil
import subprocess


def test_a_stand_in_that_somebody_runs_just_then_is_replaced_all_the_same(sb):
    """Regression: a service of the run before still asked `docker` as the next one's was put in its place, and the kernel lets nobody write to a program that is being started: `Text file busy`."""
    program = sb.bin / "docker"
    shutil.copy(shutil.which("sleep"), program)  # a program is busy for as long as it runs, a script for a moment
    running = subprocess.Popen([program, "60"])
    try:
        assert sb.stub("docker", "echo another\n") == program
        assert subprocess.run([program], capture_output=True, text=True, check=True).stdout == "another\n" and running.poll() is None
    finally:
        running.kill()
        running.wait()
    assert sorted(p.name for p in sb.bin.iterdir() if p.name.startswith("docker")) == ["docker"]
