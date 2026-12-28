"""The driver interface's job command (views.py job KIND ARG…) for a unit test, in whose HOME no service answers: `entered_job.py VIEWS job KIND ARG…`, VIEWS the views.py of a
checkout, whose jobs run here with a directory in the place of the services that keep what the user has entered (support/entered.py)."""
import sys
from pathlib import Path

VIEWS = Path(sys.argv.pop(1))
sys.path[:0] = [str(VIEWS.parents[3]), str(Path(__file__).resolve().parents[1])]
from interfaces.driver.host import entered, jobs  # noqa: E402
from support.entered import standing_in  # noqa: E402
entered.of = standing_in
sys.exit(jobs.main(sys.argv[1:]))
