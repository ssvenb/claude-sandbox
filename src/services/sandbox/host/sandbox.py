#!/usr/bin/env python3
"""The sandbox service's container program (SBX-03, SBX-10): it builds a run's image, unless it is up to
date, and starts the run's container, through the runtime port. The run's process runs it, on its own
terminal or pipes, on the command the service answered it with (daemon.py's `container`), so that a
restart of the service's daemon ends no session (SVC-38); its exit status is the container's.

    sandbox.py FD       FD: an inherited descriptor to read one JSON object from, never the command line or
                        the environment (SEC-91):

    {run_id, agent, kind, name, file, build_args, keep, spec, env, tty, networks, began, current}   (Container.run)

`current` is the driver interface's command that says which projects and project groups there still are
(INST-136): a JSON list of [kind, name, file] on its standard input, a list of true or false answered.
Nothing here knows an agent, a plugin or a project.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

if __name__ == "__main__":  # as the run's process runs it: the core's packages, from this checkout
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from common.host import SANDBOX, Die, refuse, say, warn  # noqa: E402
from orchestration.host.image import (AGENT_LABEL, FILE_LABEL, KIND_LABEL, LABEL as INPUTS_LABEL, NAME_LABEL,  # noqa: E402
                                      OWNER, build_lock, inputs as image_inputs, lock_file, tag as image_tag)
from orchestration.host.runtime import PortError, Runtime  # noqa: E402
from services.sandbox.host.spec import workload  # noqa: E402

COMPONENT = "sandbox"  # what its refusals name (LOG-03)
ASKING = 60  # seconds the driver interface's `current` command may take


def command() -> list[str]:
    """The program's command, which the run's process adds the descriptor's number to."""
    return [sys.executable, str(Path(__file__).resolve())]


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a session whose process cannot (it hands a
    signal on rather than dying of it). Whether there was one."""
    try:
        return Runtime().ask("workload.remove", {"name": container_name(run_id)})
    except PortError as e:
        raise Die(e.message) from None


def pairs(build_args: list[str]) -> list[tuple[str, str]]:
    """`--build-arg NAME=VALUE` pairs as (NAME, VALUE)."""
    return [tuple(a.split("=", 1)) for a in build_args[1::2]]


def arg_label(arg: str) -> str:
    """The label an image records a kept build arg's value under."""
    return f"claude-sandbox.arg.{arg.lower()}"


def kept(build_args: list[str], keep, images: list) -> list[str]:
    """`build_args`, each one in `keep` that is empty taking the value `images` (the image under its
    tag) was built with, where it records one."""
    recorded = next((i["labels"] for i in images), {})
    out = []
    for k, v in pairs(build_args):
        if k in keep and not v:
            v = recorded.get(arg_label(k), "")
        out += ["--build-arg", f"{k}={v}"]
    return out


class Container:
    """A run's container, on the runtime the environment `env` says (this process's, by default)."""

    def __init__(self, env: dict | None = None):
        self.env = dict(os.environ if env is None else env)
        self.runtime = Runtime(self.env)

    def run(self, run_id: str, *, agent: str, kind: str, name: str, current, build_args: list[str], spec: list[str],
            env: dict, tty: bool, file: str = "", keep: tuple = (), began: float | None = None, networks: tuple = ()) -> int:
        """The run's container, from the image of `agent` and the project (`kind` "project") or
        project group ("group") `name`, built with `build_args` (`--build-arg NAME=VALUE` pairs):
        with what `spec` hands it (spec.py's entries) over `env`, its own, on `networks`, which the sandbox service made for
        it (NET-04; none: it reaches nothing). Its exit status, or the
        build's when that failed. `file`: a project's file, which its image's labels name.
        `current([(kind, name, file), …])`: whether each project (its name, and its file where the image
        names one) or project group is still there (its images are old images once it is not). `keep`:
        the build args whose empty value means the value the image under its tag was built with
        (labelled so), such as a CLI version the registry did not name (SET-72). `began`: when the
        run's start began (time.monotonic()), which the container's start says how long ago it was
        (LOG-26). A refusal of the runtime's is a Die."""
        image = image_tag(agent, kind, name)
        say(f"🐳 Docker: {self.runtime.describe()}")
        try:
            with build_lock(lock_file(self.env), say=say):
                try:
                    # Nothing it is built from changed since it was: no build at all, which on a slow
                    # disk spares minutes of context transfer and cache checks. Asked under the lock,
                    # as another session may just have built it.
                    current_images = [i for i in self.runtime.ask("image.list", {"name": image}) if image in i["names"]]
                    build_args = kept(build_args, keep, current_images)
                    digest = image_inputs(SANDBOX, build_args)
                    if any(i["labels"].get(INPUTS_LABEL) == digest for i in current_images):
                        say(f"🧱 Image up to date: {image}")
                    else:
                        # On the newest base images (INST-133); labelled whose it is, to find it
                        # once that project or group is gone (INST-138).
                        say(f"🔨 Building the image {image}")  # LOG-04
                        building = time.monotonic()
                        built = self.runtime.attached("image.build", {
                            "name": image, "context": str(SANDBOX), "newest_bases": True,
                            "labels": {INPUTS_LABEL: digest, AGENT_LABEL: agent, KIND_LABEL: kind, NAME_LABEL: name,
                                       **({FILE_LABEL: file} if file else {}),
                                       **{arg_label(k): v for k, v in pairs(build_args) if k in keep}},
                            "args": dict(pairs(build_args))})
                        if built:
                            return built
                        say(f"🧱 Image built in {time.monotonic() - building:.0f} s: {image}")  # LOG-26
                finally:
                    # Built or not, before another session checks its own (INST-46).
                    self.remove_old(current)

            # What the plugins handed the sandbox (env, mounts, features), and the host's own
            # services at host.docker.internal from inside: the container has a network of its
            # own (NET-05), and nothing it serves is published (dev-server's demo container shows you the checkout).
            handed = workload(spec)
            took = "" if began is None else f" (the run's start took {time.monotonic() - began:.0f} s)"
            say(f"📦 Starting the container {container_name(run_id)}{took}")  # LOG-04, LOG-26
            try:
                # The web UI removes the container by name to stop a session.
                code = self.runtime.attached("workload.run", {
                    **handed, "name": container_name(run_id), "image": image, "env": {**env, **handed["env"]}, "networks": list(networks),
                    "input": True, "terminal": tty, "cleanup": True, "host_services": True,
                    "reaper": True})  # an init process as its PID 1 reaps orphans (AGT-89)
            finally:
                # The container has ended: old images go, unless another session checks, builds or
                # removes them right now, whose removal follows (INST-137).
                with build_lock(lock_file(self.env), wait=False) as held:
                    if held:
                        self.remove_old(current)
        except PortError as e:
            raise Die(f"Docker: {e}") from None
        return code if code >= 0 else 128 - code

    def remove_old(self, current) -> None:
        """Removes this user's old images (INST-136): those the sandbox's run built that no tag of
        its own names (untagged), or whose project or project
        group is gone (`current`), but none a container uses (the runtime refuses that). Under the build
        lock; a failure is said, and stops nothing."""
        mine = str(os.getuid())
        try:
            old, asked = [], {}
            for i in self.runtime.ask("image.list", {"built": True}):
                labels = i["labels"]
                if labels.get(OWNER, mine) != mine:
                    continue  # another user's
                owner = (labels.get(AGENT_LABEL), labels.get(KIND_LABEL), labels.get(NAME_LABEL))
                if None in owner or image_tag(*owner) not in i["names"]:
                    old.append(i["id"])
                else:
                    asked[i["id"]] = (owner[1], owner[2], labels.get(FILE_LABEL, ""))
            if asked:
                old += [iid for iid, there in zip(asked, current(list(asked.values()))) if not there]
            if old:
                self.runtime.ask("image.remove", {"ids": old})
        except (PortError, ValueError, OSError, subprocess.SubprocessError) as e:
            warn("sandbox", f"old sandbox images not removed: {e}; they are tried again after the next build")


def asking(argv: list[str]):
    """`current` by the driver interface's command `argv`: whether each of [(kind, name, file), …] is still there."""
    def current(owners: list) -> list[bool]:
        done = subprocess.run(argv, input=json.dumps(owners), capture_output=True, text=True, timeout=ASKING, check=False)
        said = json.loads(done.stdout) if done.returncode == 0 else None
        if not isinstance(said, list) or len(said) != len(owners) or not all(isinstance(x, bool) for x in said):
            raise ValueError("which projects there still are could not be asked: "
                             + ((done.stderr.strip().splitlines() or ["no answer"])[-1]))
        return said
    return current


def main(argv: list[str]) -> int:
    if len(argv) != 1 or not argv[0].isdigit():
        say("usage: sandbox.py FD   (the run's process runs it)", file=sys.stderr)
        return 2
    try:
        with os.fdopen(int(argv[0]), "rb") as f:  # closed before anything is started: nothing inherits it
            asked = json.loads(f.read())
        run_id, asked["current"] = asked.pop("run_id"), asking(asked["current"])
    except (OSError, ValueError, KeyError, TypeError):
        return refuse(Die("the container program was handed no run it can read on its descriptor: only a run's process starts it"),
                      COMPONENT)
    try:
        return Container().run(run_id, **asked)
    except Die as e:
        return refuse(e, COMPONENT)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
