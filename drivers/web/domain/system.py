"""What the server says of itself (WEB-335): the commit it runs, and the commands that update it."""
import subprocess
from pathlib import Path

from infra import paths

UPDATE = ["git pull", "./install.sh"]  # run in the checkout, in a terminal: the server updates nothing itself


def commit(root: Path) -> str:
    """The commit of the code in `root`: as the host image has it, the one it was built from, which lies beside it (STK-05);
    else the checkout's. "unknown" where neither says."""
    try:
        if built := Path(f"{root}.commit").read_text().strip():
            return built[:12]
    except (OSError, ValueError):
        pass
    try:
        done = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True,
                              timeout=10, stdin=subprocess.DEVNULL)
        return done.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


RUNS = commit(paths.ROOT)  # read as the server starts: a `git pull` changes the checkout, not what runs
