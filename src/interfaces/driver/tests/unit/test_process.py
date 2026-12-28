"""src/interfaces/driver/host/process.py: the first program of a plugin's process's container (SBX-38). How that is started: the sandbox service's tests/unit/test_processes.py."""
import json
import os
import subprocess
import sys

from interfaces.driver.host import process
from services.interface import wire


def test_process_py_lays_out_what_it_was_handed_and_becomes_the_program(tmp_path):
    handed, place = tmp_path / "handed", tmp_path / "plan"
    handed.mkdir()
    for name, text in (("plan", json.dumps({"paths": {}, "files": [{"path": "settings/a", "key": "own-0"}]})), ("own-0", "it")):
        (handed / name).write_text(text)
        (handed / name).chmod(0o600)
    says = "import os, sys; print(os.getpid(), open(sys.argv[1]).read(), os.environ['X'])"
    proc = subprocess.Popen([sys.executable, "-I", process.__file__, sys.executable, "-c", says, str(place / "settings/a")], stdout=subprocess.PIPE, text=True,
                            env={"PATH": os.environ["PATH"], wire.HANDED: str(handed), "CLAUDE_SANDBOX_PLAN_PLACE": str(place), "X": "x"})
    assert proc.communicate(timeout=30)[0].split() == [str(proc.pid), "it", "x"] and proc.returncode == 0


def test_process_py_says_which_program_there_is_not(tmp_path):
    done = subprocess.run([sys.executable, "-I", process.__file__, "/nowhere/x"], capture_output=True, text=True, timeout=30, env={"PATH": os.environ["PATH"]})
    assert done.returncode == 1 and "/nowhere/x: No such file or directory" in done.stderr and "Traceback" not in done.stderr
