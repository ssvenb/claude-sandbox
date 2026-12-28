"""A forge provider of the tests' own (PLG-56), for a project group's run on one of its projects, whose branch it makes (ORC-236)."""
# A provider plugin of the test's own (PLG-56): it provides forge.create-branch, records each call
# (its argument, and how many agents' containers, `sandbox-<RUN_ID>`, the stand-in docker had created by then) in CALLS, and
# answers what ANSWER holds: {"raise": message} raises, anything else is its answer.
FORGER = """
import json, os
CALLS, ANSWER, DOCKER = {calls!r}, {answer!r}, {docker!r}

def created():
    try:
        return sum(1 for line in open(DOCKER) if json.loads(line)[0] == "create" and json.loads(line)[1].startswith("sandbox-"))
    except OSError:
        return 0

def create_branch(view, arg):
    if isinstance(arg, str):
        arg = json.loads(arg)
    with open(CALLS, "a") as f:
        f.write(json.dumps({{"arg": arg, "containers_before": created()}}) + "\\n")
    try:
        said = json.load(open(ANSWER))
    except (OSError, ValueError):
        said = {{"created": True, "message": "made it"}}
    if isinstance(said, dict) and "raise" in said:
        raise RuntimeError(said["raise"])
    return said

def register(api):
    api.provide("forge.create-branch", create_branch)
"""
# What the forger's manifest declares of the operation it provides (PLG-56, PLG-68: the sandbox declares none).
OPERATIONS = {"forge.create-branch": {"takes": {"name": "string"}, "answers": {"created": "boolean", "message": "string"}}}
