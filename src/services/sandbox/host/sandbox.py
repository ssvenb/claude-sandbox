"""A run's sandbox: its image and its container, on the host's Docker. The one place either is
built, started or removed, for the driver interface (layer 5) alone, which hands over what it
resolved and what the run's host stage reported: the build args, the spec entries, the container's
own environment. Nothing here knows an agent, a plugin or a project.

    host = Host(env)            the host's Docker, chosen once from the stage's environment
    host.describe()             which one it is, to say
    host.run(run_id, …)         the image, built unless it is up to date, then the container,
                                attached to this process's terminal or pipes: its exit status;
                                old images removed after the check and once the container ends
    remove(run_id), ready()     without a run: its container gone, whether Docker answers
"""
from __future__ import annotations

import os
import time

import orchestration.host  # noqa: F401  puts layer 2's flat module on the path
from common.host import SANDBOX, Die, say, warn
from orchestration.host.image import (AGENT_LABEL, FILE_LABEL, KIND_LABEL, LABEL as INPUTS_LABEL, NAME_LABEL, build_lock,
                                      inputs as image_inputs, lock_file, tag as image_tag)
from sandbox_docker import OWNER, DockerFailed, Refused, connect, spec as sandbox_spec  # noqa: E402


def container_name(run_id: str) -> str:
    """The name of a run's container."""
    return f"sandbox-{run_id}"


def remove(run_id: str) -> bool:
    """Removes a run's container, running or not: what stops a run whose process cannot (the
    docker client forwards a signal rather than dying of it). Whether there was one."""
    try:
        return connect().remove(container_name(run_id), force=True)
    except (Refused, DockerFailed, OSError) as e:
        raise Die(str(e)) from None


def ready() -> bool:
    """Whether the host's Docker answers (after a boot it may take a while)."""
    try:
        connect().info()
        return True
    except (Refused, DockerFailed, OSError):
        return False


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


class Host:
    """The host's Docker for one run: install-host.sh's broker where there is one, this user's own
    otherwise, as `env` (the host stage's) says."""

    def __init__(self, env: dict):
        self.env = env
        self.docker = connect(env)

    def describe(self) -> str:
        return self.docker.describe()

    def run(self, run_id: str, *, agent: str, kind: str, name: str, current, build_args: list[str], spec: list[str],
            env: dict, tty: bool, file: str = "", keep: tuple = (), began: float | None = None) -> int:
        """The run's container, from the image of `agent` and the project (`kind` "project") or
        project group ("group") `name`, built with `build_args` (`--build-arg NAME=VALUE` pairs):
        with what `spec` hands it (spec.py's entries) over `env`, its own. Its exit status, or the
        build's when that failed. `file`: a project's file, which its image's labels name.
        `current(kind, name, file)`: whether a project (its name, and its file where the image names
        one) or project group is still there (its images are old images once it is not). `keep`:
        the build args whose empty value means the value the image under its tag was built with
        (labelled so), such as a CLI version the registry did not name (SET-72). `began`: when the
        run's start began (time.monotonic()), which the container's start says how long ago it was
        (LOG-26). A refusal of Docker's is a Die."""
        docker = self.docker
        image = image_tag(agent, kind, name)
        try:
            with build_lock(lock_file(self.env), say=say):
                try:
                    # Nothing it is built from changed since it was: no build at all, which on a slow
                    # disk spares minutes of context transfer and cache checks. Asked under the lock,
                    # as another session may just have built it.
                    current_images = [i for i in docker.images(image) if image in i["tags"]]
                    build_args = kept(build_args, keep, current_images)
                    digest = image_inputs(SANDBOX, build_args)
                    if any(i["labels"].get(INPUTS_LABEL) == digest for i in current_images):
                        say(f"🧱 Image up to date: {image}")
                    else:
                        # On the newest base images (INST-133); labelled whose it is, to find it
                        # once that project or group is gone (INST-138).
                        say(f"🔨 Building the image {image}")  # LOG-04
                        building = time.monotonic()
                        built = docker.build(image, context=str(SANDBOX), pull=True,
                                             labels={INPUTS_LABEL: digest, AGENT_LABEL: agent, KIND_LABEL: kind,
                                                     NAME_LABEL: name, **({FILE_LABEL: file} if file else {}),
                                                     **{arg_label(k): v for k, v in pairs(build_args) if k in keep}},
                                             build_args=dict(pairs(build_args)))
                        if built:
                            return built
                        say(f"🧱 Image built in {time.monotonic() - building:.0f} s: {image}")  # LOG-26
                finally:
                    # Built or not, before another session checks its own (INST-46).
                    self.remove_old(current)

            # What the plugins handed the sandbox (env, mounts, features), and the host's own
            # services at host.docker.internal from inside: the container has a network of its
            # own, and nothing it serves is published (dev-server's demo container shows you the checkout).
            handed = sandbox_spec(spec)
            took = "" if began is None else f" (the run's start took {time.monotonic() - began:.0f} s)"
            say(f"📦 Starting the container {container_name(run_id)}{took}")  # LOG-04, LOG-26
            cid = docker.create(name=container_name(run_id), image=image, env={**env, **handed["env"]},
                                mounts=handed["mounts"], features=handed["features"], ports=handed["ports"],
                                interactive=True, tty=tty, remove=True, host_gateway=True,
                                init=True)  # an init process as its PID 1 reaps orphans (AGT-89)
            # The web UI removes the container by name to stop a session.
            try:
                code = docker.start(cid, attach=True, interactive=True)
            finally:
                # The container has ended: old images go, unless another session checks, builds or
                # removes them right now, whose removal follows (INST-137).
                with build_lock(lock_file(self.env), wait=False) as held:
                    if held:
                        self.remove_old(current)
        except (Refused, DockerFailed) as e:
            raise Die(f"Docker: {e}") from None
        return code if code >= 0 else 128 - code

    def remove_old(self, current) -> None:
        """Removes this user's old images (INST-136): those the sandbox's run built that no tag of
        its own names (untagged), or whose project or project
        group is gone (`current`), but none a container uses (Docker refuses that). Under the build
        lock; a failure is said, and stops nothing."""
        mine = str(os.getuid())
        try:
            old = []
            for i in self.docker.images(built=True):
                labels = i["labels"]
                if labels.get(OWNER, mine) != mine:
                    continue  # another user's
                owner = (labels.get(AGENT_LABEL), labels.get(KIND_LABEL), labels.get(NAME_LABEL))
                if None in owner or image_tag(*owner) not in i["tags"] or \
                        not current(owner[1], owner[2], labels.get(FILE_LABEL, "")):
                    old.append(i["id"])
            if old:
                self.docker.remove_images(old)
        except (Refused, DockerFailed) as e:
            warn("sandbox", f"old sandbox images not removed: {e}; they are tried again after the next build")
