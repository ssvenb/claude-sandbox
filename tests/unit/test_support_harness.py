"""tests/support/harness.py: the stand-ins it puts on PATH."""
import shutil
import subprocess


def test_a_stand_in_that_somebody_runs_just_then_is_replaced_all_the_same(sb):
    """Regression: a service of the run before still asked `docker` as the next one's was put in its place, and the kernel lets nobody write to a program that is being started: `Text file busy`."""
    program = sb.bin / "docker"
    # A program is busy for as long as it runs, a script for a moment. bash does what it is told under any name; the `sleep` of some machines is
    # one program with many others, which goes by its name and refuses another.
    shutil.copy(shutil.which("bash"), program)
    running = subprocess.Popen([program, "-c", "read -r _"], stdin=subprocess.PIPE)
    try:
        assert sb.stub("docker", "echo another\n") == program
        assert subprocess.run([program], capture_output=True, text=True, check=True).stdout == "another\n" and running.poll() is None
    finally:
        running.kill()
        running.communicate()
    assert sorted(p.name for p in sb.bin.iterdir() if p.name.startswith("docker")) == ["docker"]
