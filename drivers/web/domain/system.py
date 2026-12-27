"""What the server says of itself (WEB-335): the commit it runs, and the commands that update it."""
import shlex
import subprocess
from pathlib import Path

from infra import paths

UPDATE = ["git pull", "./install.sh"]  # run in the checkout, in a terminal: the server updates nothing itself; with the flags it was installed with
CLIENT = ("OAUTH2_PROXY_CLIENT_ID", "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET")  # what ./install.sh takes from its environment beside --sign-in


def installed_with(flags):
    """`flags`: [flag, value] each, as ./install.sh was last given them; what it takes from its environment beside them is named, in a line that a shell passes over."""
    variables = [*(CLIENT if any(flag == "--sign-in" for flag, _ in flags) else ()), *(value for flag, value in flags if flag == "--env")]
    UPDATE[1:] = [*([f"# with {', '.join(variables)} set as before"] if variables else []), shlex.join(["./install.sh", *(word for one in flags for word in one)])]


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
