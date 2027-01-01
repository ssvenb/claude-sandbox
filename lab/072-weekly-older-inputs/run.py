"""ASM-98: test_lab.py in a copy of the repository at 3fe72bbc, with today's images.py and with the condition that the research proposes; and CI's own tests of the weekly build and of the images with it."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "level2"))
import lab
from versions import Held, edit, run, say, tree

lab.log_to(HERE / "results/run.log")
held = Held()
OLD, NEW = "    if weekly and nothing_newer(registry):\n", "    if weekly and nothing_newer(registry) and not changed(name):\n"
copies = {}
for which in ("without", "with"):
    copies[which] = tree(f"t072-{which}", decided=False)
    (copies[which] / ".github/tests/acceptance/test_lab.py").write_text((HERE / "test_lab.py").read_text())
    edit(copies[which], {".github/images.py": [(OLD, NEW)]} if which == "with" else {})


def pytest(which, *what):
    at = copies[which]
    return subprocess.Popen([lab.ROOT / ".venv/bin/python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", *what], cwd=at, env={**os.environ, "LAB_CONDITION": which, "PYTHONPATH": str(at / "src")},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)


ours = {which: pytest(which, "-s", ".github/tests/acceptance/test_lab.py") for which in copies}
theirs = pytest("with", ".github/tests/acceptance/test_ci_weekly.py", ".github/tests/acceptance/test_ci_images.py", ".github/tests/acceptance/test_ci_web_image.py")
for which, p in ours.items():
    said = p.communicate()[0]
    say(f"=== {'the condition: ' + NEW.strip() if which == 'with' else 'the control, images.py of today: ' + OLD.strip()}")
    say("\n".join("    " + x[x.index("LAB ") + 4:] for x in said.splitlines() if "LAB " in x) + "\n    " + said.strip().splitlines()[-1])
    held("with the condition" if which == "with" else "the control", p.returncode == 0, "the weekly run repairs the image, and all four are of the commit's inputs" if which == "with" else "today's early end leaves the older image under `main`, and the job is green")
    if p.returncode:
        say(said[-4000:])
said = theirs.communicate()[0]
say("=== CI's own tests of the weekly build and of the images, with the condition\n" + "\n".join("    " + x[:400] for x in said.strip().splitlines()[-12:]))
held("CI's own tests", theirs.returncode == 0, "they pass with the condition")
held.end()
