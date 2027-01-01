"""ASM-98, on the stand-ins of this repository's own CI tests (.github/tests/acceptance/ci_registry.py), in a copy of the repository: the real images.py runs, against a stand-in of docker and gh."""
import json
import os
import re
import subprocess

from acceptance import real_docker
from ci_registry import CLEAN, EVERY, LABEL, OWN, OWNER, SERVICES, RUNS, git, registry, starts, event, template, whole_run

__all__ = ["registry", "template"]
CONDITION = os.environ["LAB_CONDITION"] == "with"


def inputs(registry):
    """{image: the label that this commit's inputs have, by the product's own code}: what a build of it from nothing would be labelled"""
    before, found = registry.images, {}
    registry.images = {}
    for image in EVERY:
        found[image] = registry.runs(image).builds[0]["labels"][LABEL]
    registry.images = before
    return found


def main_of(registry):
    return {i: registry.images[f"{OWNER}/{i}:main"]["config"]["Labels"][LABEL] for i in EVERY}


def test_it(registry):
    for image in EVERY:
        registry.runs(image)
    first = main_of(registry)

    def change(root):  # one image's inputs, and the host's part
        for file in (OWN[SERVICES], "src/broker/compose.yml"):
            (root / file).write_text((root / file).read_text() + "\n# another\n")
    registry.push(change)
    registry.fails(["^docker build ", "the build broke down"])
    failed = {i: registry.run(i).failed for i in EVERY}
    registry.fails()
    wanted = inputs(registry)
    print("LAB after the push: the images' jobs that failed:", [i for i, f in failed.items() if f], "; `main` of another inputs than the commit's:", [i for i in EVERY if main_of(registry)[i] != wanted[i]])
    assert failed == {i: i == SERVICES for i in EVERY} and wanted[SERVICES] != first[SERVICES]

    weekly = {i: registry.run(i, weekly=True) for i in EVERY}
    green = not any(d.failed for d in weekly.values())
    older = [i for i in EVERY if main_of(registry)[i] != wanted[i]]
    print("LAB the weekly run, no package newer: every image's job ended well:", green, "; pushed:", {i: [p.rpartition(":")[2][:7] for p in d.pushed] for i, d in weekly.items() if d.pushed}, "; `main` of another inputs than the commit's:", older)
    print("LAB so a release made where all four jobs succeeded would have", "four images of this commit's inputs" if not older else f"{older} OF OLDER INPUTS beside the newer compose file")
    assert green and (not older) is CONDITION

    again = {i: registry.runs(i, weekly=True).pushed for i in EVERY}
    print("LAB the next weekly run, no package newer: pushed:", {i: p for i, p in again.items() if p} or "none")
    if CONDITION:
        assert not any(again.values()), "a week with nothing new pushes nothing"
        registry.holds(versions={"libc6": "2.0-1"})
        assert all(registry.runs(i, weekly=True).pushed for i in EVERY)
        print("LAB a package newer: all four are pushed, as today")


def test_the_job_that_failed_gives_no_release(registry):
    """The other half of the assumption: only where all four succeeded. Today's archive job runs whatever the images' jobs came to (CI-48, CI-56)."""
    from ci_registry import archiving_job
    job = archiving_job()
    print("LAB the archive's job today, by its `if:`, with one image's job failed: starts:", starts(event(), results={"images": "failure"}, job=job), "; its condition:", job.condition)
