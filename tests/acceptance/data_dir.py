"""A project's data directory (SBX-09) in a run end to end: a plugin that asks for it and says what it got (PROBE), and what of it the run's container was given, by the fake Docker's
`create` ("source:target[:ro]")."""
import os
from pathlib import Path

from support.harness import FakeDocker

from acceptance.services import agents_container

# SVC-18: the kinds of a service's errors; a hook's call the service refused or failed raises one.
KINDS = {"bad_request", "unknown_op", "refused", "not_found", "conflict", "too_large", "timeout", "failed"}
DATA = ".local/share/claude-sandbox/data"  # under HOME, whatever XDG_DATA_HOME says

PROBE = '''
import json, os

def log(**what):
    with open(os.environ["LOG"], "a") as f:
        f.write(json.dumps(what) + "\\n")

def tried(fn):
    try:
        return {"ok": fn()}
    except Exception as e:
        return {"kind": getattr(e, "kind", None), "text": f"{type(e).__name__}: {e}"}

def register(api):
    api.on_start(start)

def start(run):
    target = run.env.get("PROBE_DIR") or "/probe-data"
    read_only = run.env.get("PROBE_RO") == "1"
    log(what="data", **tried(lambda: run.pass_data_dir(target, read_only)))
'''


def entries(done, what):
    return [e for e in done.log if e.get("what") == what]


def created(cred) -> list[dict]:
    """Every container the run created, as Docker's create got it."""
    return FakeDocker(cred.sb.tmp / "fake-docker").created()


def binds_at(container: dict, target: str) -> list[list[str]]:
    """The container's binds at `target`, each split: [source, target, *mode]."""
    return [b.split(":") for b in (container.get("HostConfig") or {}).get("Binds") or [] if b.split(":")[1:2] == [target]]


def the_runs_container(cred, done) -> dict:
    found = [c for c in created(cred) if c["name"] == agents_container(cred.sb.env["RUN_ID"])]
    assert found, f"the run created no container:\n{done.said}"
    return found[0]


def said(done) -> dict:
    [got] = entries(done, "data") or [None]
    assert got is not None, f"the probe's hook never ran:\n{done.said}"
    return got


def project_file(cred, name: str) -> Path:
    """The run's project file, under the file name `name`: a hard link of the one cred() writes
    (sb.tmp/project.json, rewritten in place on each run), so the run's project is named after `name`."""
    sb = cred.sb
    original = sb.tmp / "project.json"
    original.touch()
    link = sb.tmp / "named" / name
    link.parent.mkdir(exist_ok=True)
    os.link(original, link)
    return link


def is_rw(bind: list[str]) -> bool:
    return bind[2:] in ([], ["rw"])
