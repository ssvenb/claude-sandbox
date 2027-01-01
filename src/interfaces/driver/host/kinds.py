"""The kinds of the jobs (jobs.py) that a job executor (executor.py) runs for a service, and nothing else: which there are, their arguments and who may send them. An open run's executor is of the image that the run
began with, and the services may be newer, so a change here makes a minor version."""
from __future__ import annotations

from typing import NamedTuple


class Kind(NamedTuple):
    """What the executor knows of a kind of job: which services may send it (JOB-09), how many arguments it takes, whether it outlives its
    service's connection (JOB-08), whether it reads lines from its service (`say`), and whether it runs in an empty directory of its own, gone with it."""
    of: tuple
    args: tuple
    kept: bool = False
    lines: bool = False
    apart: bool = False


OF_A_RUN = {  # a run's executor's
    "stage": Kind(("sandbox",), (1,), kept=True), "page-command": Kind(("sandbox",), (2, 3), apart=True), "page-server": Kind(("sandbox",), (1,), kept=True),
    "mint": Kind(("credentials",), (3,)), "provide": Kind(("credentials",), (3,)), "gives": Kind(("credentials",), (2,)),
    "credential-provider": Kind(("credproxy",), (2,)),
}
OF_THE_STACK = {  # the stack's
    "catalog": Kind(("poll", "credentials"), (1,), apart=True), "action": Kind(("poll",), (4,), apart=True),
    "worker": Kind(("poll",), (3,), lines=True, apart=True), "status": Kind(("poll",), (2,), apart=True), "suggest": Kind(("poll",), (2,), apart=True),
    "view-provide": Kind(("credentials",), (4,), apart=True),
    "agents": Kind(("agent",), (0,)), "agent-signed-in": Kind(("agent",), (1,)), "agent-sign-in": Kind(("agent",), (1,), lines=True),
    "agent-suggest": Kind(("agent",), (1,)), "agent-models": Kind(("agent",), (2,), apart=True), "agent-forget": Kind(("agent",), (2,)),
    "watch": Kind(("poll", "credentials", "credproxy", "sandbox"), (0,), lines=True), "google-check": Kind(("credentials",), (1,)),
    "plan": Kind(("sandbox",), (0,)), "settings": Kind(("sandbox", "credentials"), (0,), lines=True),
}
