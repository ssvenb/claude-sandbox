"""Layer 4, the service client: the ops a job executor takes a service's jobs with (JOB-05), which every service
that has jobs lists (services/interface/server/jobs.py). The standard library alone.

    for said in jobs(client, running): …    the jobs, as the executor whose token `client` has
    job(line, id, out=…); job(line, id, exit=0, last=True)     what one printed, and how it ended
"""
from __future__ import annotations

from .client import Client, Line, Stream


def jobs(client: Client, running: list) -> Stream:
    """The jobs a service has for the job executor `client` is (JOB-05): a stream of {"start": {id, kind, args,
    input?, env?, tokens, timeout?}}, {"say": {id, line}} and {"end": id}; `running`: the kept ones it still runs."""
    return client.stream("jobs", running=running or None)


def job(line: Line, id: str, **said) -> None:
    """What a job printed (`out`, `err`: base64) and how it ended (`exit`, `error`; `last`: it is over)."""
    line.call("job", id=id, **said)
