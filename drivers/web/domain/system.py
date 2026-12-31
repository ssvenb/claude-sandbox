"""What the server says of itself (WEB-335): the commit it runs, and the commands that update it."""
import shlex
import subprocess
from pathlib import Path

from infra import paths

UPDATE = ["git pull", "./install.sh"]  # run in the checkout, in a terminal: the server updates nothing itself; with the flags it was installed with
# In place of the first, where the stack is a release's: for a bugfix the stack's command (STK-47); else the newest archive fetched and unpacked, beside those of before, and its folder, which its version names.
BUGFIX = ["# for a bugfix", "sudo docker compose -f /etc/claude-sandbox/compose.yml up -d"]
NEWEST = ["# for a newer minor or major version", "curl -fLO https://github.com/ssvenb/claude-sandbox/releases/latest/download/claude-sandbox.tar.gz", "tar -xzf claude-sandbox.tar.gz",
          'cd "$(tar -tzf claude-sandbox.tar.gz | head -n 1 | cut -d / -f 1)"']
CLIENT = ("OAUTH2_PROXY_CLIENT_ID", "OAUTH2_PROXY_CLIENT_SECRET", "OAUTH2_PROXY_COOKIE_SECRET")  # what ./install.sh takes from its environment beside --sign-in


def installed_with(flags, from_archive=""):
    """`flags`: [flag, value] each, as ./install.sh was last given them; `from_archive`: the user whose stack a release's is, nothing in a clone. What it takes from its environment beside them is named, in a line that a shell passes over."""
    variables = [*(CLIENT if any(flag == "--sign-in" for flag, _ in flags) else ()), *(value for flag, value in flags if flag == "--env")]
    UPDATE[:] = [*([*BUGFIX, *NEWEST, f"sudo ./install-host.sh --user {shlex.quote(from_archive)}"] if from_archive else ["git pull"]), *([f"# with {', '.join(variables)} set as before"] if variables else []), shlex.join(["./install.sh", *(word for one in flags for word in one)])]


def commit(root: Path) -> str:
    """The commit of the code in `root`: as its image has it, the one that was built from, which lies beside it (STK-38);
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
