"""The job commands (REQUIREMENTS.md › Services › Jobs): what a job executor (executor.py) runs for a service, each
as `views.py job KIND ARG…`, a process of its own, with the token of who it runs as in SANDBOX_SERVICE_TOKEN. This,
with what it uses of its own (view_jobs.py, run_jobs.py, stages.py, agent_jobs.py, watch_job.py, plan_job.py, settings_job.py, google_job.py), is the one part of the driver
interface that loads a plugin.py or an agent.py, or starts a program of theirs; no driver and no run's process
imports it (SVC-83).

    a run's (its environment the run's)
        stage RUN                              the run's job: its hooks (stages.py)
        mint KIND NAME CREDENTIAL              a timed credential's mint of plugin (KIND "plugin") or agent NAME
        provide PLUGIN TYPE WHICH              a token from PLUGIN's provider of TYPE (CRED-11)
        gives PLUGIN TYPE                      whether that provider would answer, minting nothing
        credential-provider PATH OPTIONS       a credential proxy's route's provider (CPX-03)
        page-command PLUGIN NAME [ARG]         a page command, the run's mirror on its input (SBX-22)
        page-server PLUGIN                     a page server, its port and its secret on its input (SBX-23, SEC-114)
    without a run (the stack's executor's environment)
        catalog P                              project P's plugins, sources, filters, declarations
        worker P PLUGIN SOURCE                 a source's job worker (POLL-10)
        action P PLUGIN NAME ARG               one action, ARG as data (POLL-25)
        status P PLUGIN                        its status command, the change on its input (POLL-44)
        view-provide P PLUGIN TYPE WHICH       a token of P's configuration without a role (CRED-11)
        suggest PLUGIN GROUP                   what PLUGIN suggests for the setting's value on its input (POLL-45)
        agents                                 the agents' names
        agent-signed-in, agent-sign-in, agent-suggest AGENT; agent-models AGENT GROUP; agent-forget AGENT RUN_ID
                                               an agent's commands and hooks (AGS-11, AGS-12)
        watch                                  a worker: what one service has to know of what the others keep (USR-04, USR-05): watch_job.py
        google-check ENTRY                     what Google says to the credential on its input (AUTH-44): google_job.py
        plan                                   a run worked out from what its driver handed over, on its input (USR-02): plan_job.py
        settings                               a worker: what a driver reads and saves of what the user has entered (USR-19): settings_job.py

A job answers by one JSON value on its standard output and exit status 0, else by its complaint on its standard error
(SVC-46): what a plugin's or an agent's code prints goes there too. `catalog` and `action` say how they failed in
their answer, {"ok": …} or {"error": why}. It is its executor that ends it, with all it started, once it runs too long.
"""
from __future__ import annotations

import contextlib
import json
import os
import sys
from pathlib import Path

from common.host import SANDBOX, Die, as_job, say
from interfaces.plugin.host.api import TIMEOUT, in_process
from interfaces.service.host.client import Error

from . import agent_jobs, entered, google_job, plan_job, run_jobs, settings_job, stages, view_jobs, watch_job
from .config import declared, without_settings


@contextlib.contextmanager
def answering():
    """Meanwhile what this process, or what it starts, writes to its standard output goes to its standard error: the
    output, handed as a function that writes a value there as one JSON line, is the answer's alone."""
    sys.stdout.flush()
    out, stdout = os.dup(1), sys.stdout
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def answer(value) -> None:
        data = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "backslashreplace") + b"\n"
        while data:
            data = data[os.write(out, data):]
    try:
        yield answer
    finally:
        sys.stderr.flush()
        sys.stdout = stdout
        os.dup2(out, 1)
        os.close(out)


def why(e: BaseException) -> str:
    return (e.message if isinstance(e, Error) else str(e)) or type(e).__name__


def answer_job(fn) -> int:
    """`fn()`'s value as the job's answer; what it raised on stderr, exit status 1."""
    with answering() as answer:
        try:
            value = fn()
            try:
                answer(value)
            except (TypeError, ValueError) as e:
                raise Die(f"answered what is not JSON ({e})") from None
        except BaseException as e:  # noqa: BLE001 - whatever it was, its first line is what the service says
            say(why(e).rstrip("\n"), file=sys.stderr)
            return 1
    return 0


def verdict_job(fn) -> int:
    """`fn()`'s value as {"ok": value}, or {"error": why} where it raised."""
    with answering() as answer:
        try:
            said = {"ok": fn()}
        except BaseException as e:  # noqa: BLE001 - whatever it was, the service says it
            said = {"error": why(e)}
        try:
            answer(said)
        except (TypeError, ValueError) as e:
            answer({"error": f"returned what is not JSON ({e})"})
    return 0


def held(fn):
    """`fn(*args)` as one call held to TIMEOUT by a supervisor of its own (in_process)."""
    return lambda *args: in_process(lambda: fn(*args), TIMEOUT)


def bare() -> None:
    """This process's environment less every setting of the sandbox's (POLL-21): a plugin's code reads os.environ too."""
    kept = without_settings(dict(os.environ), declared(os.environ))
    os.environ.clear()
    os.environ.update(kept)


# {kind: (how it answers, its function, whether its environment is made bare first)}
JOBS = {
    "stage": (None, stages.job, False),
    "mint": (answer_job, run_jobs.mint, False),
    "provide": (answer_job, run_jobs.provide, False),
    "gives": (answer_job, run_jobs.gives, False),
    "credential-provider": (answer_job, run_jobs.credential_provider, False),
    "page-command": (answer_job, run_jobs.page_command, False),
    "page-server": (None, run_jobs.page_server, False),
    "catalog": (answer_job, view_jobs.cataloged, True),
    "action": (verdict_job, held(view_jobs.action), True),
    "worker": (None, view_jobs.worker, True),
    "status": (None, view_jobs.status, True),
    "view-provide": (answer_job, view_jobs.view_provide, True),
    "suggest": (answer_job, agent_jobs.plugin_suggest, False),
    "agents": (answer_job, agent_jobs.agents, False),
    "agent-signed-in": (answer_job, agent_jobs.signed_in, False),
    "agent-sign-in": (None, agent_jobs.sign_in, False),
    "agent-suggest": (answer_job, agent_jobs.suggest, False),
    "agent-models": (answer_job, agent_jobs.models, False),
    "agent-forget": (answer_job, agent_jobs.forget, False),
    "watch": (None, watch_job.worker, False),
    "google-check": (answer_job, google_job.check, False),
    "plan": (answer_job, plan_job.job, False),
    "settings": (None, settings_job.worker, False),
}


APART = ("catalog", "action", "worker", "status", "view-provide", "suggest", "agent-models")  # those whose plugin or agent code finds a settings directory (AUTH-24)


def main(argv: list[str]) -> int:
    found = JOBS.get(argv[1]) if len(argv) > 1 and argv[0] == "job" else None
    if found is None:
        say(f"usage: views.py job KIND ARG…, KIND one of {', '.join(JOBS)}", file=sys.stderr)
        return 2
    how, fn, is_bare = found
    as_job()  # LOG-16: no info or debug line on its standard error
    if argv[1] != "page-command":  # that one runs in the empty directory its executor gave it
        entered.own_folder = Path.cwd() if argv[1] in APART else None
        os.chdir(SANDBOX)
    if is_bare:
        bare()
    if how is not None:
        return how(lambda: fn(*argv[2:]))
    try:  # one that has its streams to itself
        return fn(*argv[2:]) or 0
    except (Die, OSError, Error) as e:
        say(why(e), file=sys.stderr)
        return 1
