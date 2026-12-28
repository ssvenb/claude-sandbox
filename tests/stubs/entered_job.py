"""The driver interface's job command (views.py job KIND ARG…) for a unit test, in whose HOME no service answers: `entered_job.py VIEWS job KIND ARG…`, VIEWS the views.py of a
checkout, whose jobs run here with a directory in the place of the services that keep what the user has entered (support/entered.py). In an empty directory
of its own in that HOME, as the executor starts one (AUTH-24)."""
import os
import sys
import tempfile
from pathlib import Path

VIEWS = Path(sys.argv.pop(1))
sys.path[:0] = [str(VIEWS.parents[3]), str(Path(__file__).resolve().parents[1])]
from interfaces.driver.host import entered, jobs  # noqa: E402
from support.entered import standing_in  # noqa: E402
entered.of = standing_in
with tempfile.TemporaryDirectory(prefix="job-", dir=os.environ.get("HOME")) as own:
    os.chdir(own)
    sys.exit(jobs.main(sys.argv[1:]))
