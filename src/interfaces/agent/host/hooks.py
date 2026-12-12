#!/usr/bin/env python3
"""An agent's hooks that run outside a run, each in a process of its own, for the driver interface
(its agents.py), with the driver's environment as os.environ:

    hooks.py AGENT_DIR after_sign_in           after a sign-in of the agent has succeeded (AGT-78)
    hooks.py AGENT_DIR forget_run RUN_ID       once the run is gone for good (AGT-79)

Exits 0 once every one the agent.py registered ran, NONE where it registered none (or has no
agent.py), 1 where one failed (or the agent cannot be loaded), what failed on stderr (AGT-81).
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))  # src

from common.host import Die  # noqa: E402
from interfaces.agent.host import agents  # noqa: E402

NONE = 3
HOOKS = {"after_sign_in": "sign_ins", "forget_run": "forgets"}


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in HOOKS:
        print(f"usage: hooks.py AGENT_DIR {{{'|'.join(HOOKS)}}} [ARG...]", file=sys.stderr)
        return 2
    directory, hook, args = Path(argv[0]), argv[1], argv[2:]
    try:
        api = agents.load(agents.Agent(directory.name, directory, {}))
        fns = getattr(api, HOOKS[hook])
        for fn in fns:
            try:
                fn(*args)
            except Exception as e:  # said as it is: the driver names the agent (AGT-81)
                raise Die(str(e) or type(e).__name__) from e
    except Die as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0 if fns else NONE


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
