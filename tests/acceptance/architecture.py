"""A copy of this checkout, with stand-in host code added or appended, and `tests/unit/test_architecture.py`
run on it as CI runs it: what SVC-51's, SVC-68's, RTM-06's and STO-14's acceptance tests read the check's verdict from.

The copy holds every file `git ls-files` names here (the tracked ones and the untracked ones not
ignored: the architecture check reads the checkout the same way), in a git repository of its own with
nothing committed, so the stand-ins count as the checkout's files too. Each stand-in's write is one
line, at a line number the test knows; its benign twin (the same line reading instead of writing)
keeps every line number, so a copy of twins shows the stand-ins pass every other architecture check."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from support.harness import REPO

CHECK = "tests/unit/test_architecture.py"


def copy_checkout(dest: Path) -> Path:
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO,
                         capture_output=True, text=True, check=True).stdout
    for rel in filter(None, out.split("\0")):
        source = REPO / rel
        if not (source.is_file() or source.is_symlink()):
            continue  # deleted in the working tree
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_symlink():
            target.symlink_to(os.readlink(source))
        else:
            shutil.copy2(source, target)
    subprocess.run(["git", "init", "-q", str(dest)], check=True)
    return dest


@dataclass
class Verdict:
    code: int
    out: str

    def names(self, path: str, line: int) -> bool:
        """Whether the check's output names `path` and `line` (as "path:line")."""
        return f"{path}:{line}" in self.out


def run_check(root: Path) -> Verdict:
    """`tests/unit/test_architecture.py` in the checkout at `root`: its exit status and what it printed."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTEST_", "COV_"))}
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "--tb=short", "-p", "no:cacheprovider",
                           "-p", "no:randomly", CHECK], cwd=root, env=env, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=600)
    return Verdict(done.returncode, done.stdout + done.stderr)


# --- stand-ins ---------------------------------------------------------------------------------------

PLUGIN_PY = '''"""A stand-in plugin's host side (SVC-51's acceptance tests)."""
import os
import shutil
import subprocess
import sys
from pathlib import Path


def start(run):
    target = Path(run.env["HOME"]) / ".cache" / "stand-in" / "state"
    {line}
    {start}


def register(api):
    api.on_start(start)
'''

AGENT_PY = '''"""A stand-in agent's host side (SVC-51's acceptance tests)."""
import os
from pathlib import Path


def start(run):
    target = Path(run.env["HOME"]) / ".cache" / "stand-in" / "login"
    {line}


def register(api):
    api.on_start(start)
'''

MODULE = '''"""A stand-in module on the host (SVC-51's, SVC-68's and RTM-06's acceptance tests)."""
import os
import shutil
import subprocess
from pathlib import Path


def main():
    target = Path.home() / ".cache" / "stand-in" / "state"
    {line}


if __name__ == "__main__":
    main()
'''

PROGRAM = "#!/usr/bin/env python3\n" + MODULE


def line_of(text: str, line: str) -> int:
    """The 1-based number of the line of `text` that is `line` (stripped)."""
    return [i for i, ln in enumerate(text.splitlines(), 1) if ln.strip() == line.strip()][0]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@dataclass
class Placed:
    """A stand-in's write: the file of the checkout it is in and its line."""
    path: str
    line: int


def plugin(root: Path, name: str, line: str, *, host: dict[str, str] | None = None,
           start: str = "pass") -> Placed:
    """plugins/<name>, whose plugin.py's start(run) runs `line`; `host`: its host/ files {name: text}."""
    d = root / "plugins" / name
    write(d / "plugin.json", '{"title": "%s", "description": "A stand-in (SVC-51)."}\n' % name)
    text = PLUGIN_PY.format(line=line, start=start)
    write(d / "plugin.py", text)
    for file, body in (host or {}).items():
        write(d / "host" / file, body)
        if body.startswith("#!"):
            (d / "host" / file).chmod(0o755)
    return Placed(f"plugins/{name}/plugin.py", line_of(text, line))


def agent(root: Path, name: str, line: str, *, host: dict[str, str] | None = None) -> Placed:
    """agents/<name>, whose agent.py's start(run) runs `line`; `host`: its host/ files {name: text}."""
    d = root / "agents" / name
    write(d / "agent.json", '{"name": "%s", "title": "%s", "description": "A stand-in (SVC-51)."}\n' % (name, name))
    text = AGENT_PY.format(line=line)
    write(d / "agent.py", text)
    for file, body in (host or {}).items():
        write(d / "host" / file, body)
    return Placed(f"agents/{name}/agent.py", line_of(text, line))


def module(root: Path, rel: str, line: str, *, program: bool = False) -> Placed:
    """A new host module (or, `program`, an executable without .py) at `rel` whose main() runs `line`."""
    text = (PROGRAM if program else MODULE).format(line=line)
    write(root / rel, text)
    if program:
        (root / rel).chmod(0o755)
    return Placed(rel, line_of(text, line))


def append(root: Path, rel: str, line: str) -> Placed:
    """`line` in a function appended to the checkout's own file `rel` (a service's module, a plugin's)."""
    path = root / rel
    text = path.read_text()
    text = text.rstrip("\n") + "\n\n\ndef _stand_in_svc51():\n    import os\n    from pathlib import Path\n    " + line + "\n"
    path.write_text(text)
    return Placed(rel, len(text.splitlines()))
