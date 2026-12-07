"""A run's sandbox: its image and its container, on the host's Docker. The one place either is
built, started or removed, for the driver interface (layer 5) alone, which hands over what it
resolved and what the run's host stage reported: the build args, the spec entries, the container's
own environment. Nothing here knows an agent, a plugin or a project.

    host = Host(env)            the host's Docker, chosen once from the stage's environment
    host.describe()             which one it is, to say
    host.run(run_id, …)         the image, built unless it is up to date, then the container,
                                attached to this process's terminal or pipes: its exit status
    remove(run_id), ready()     without a run: its container gone, whether Docker answers
"""
from __future__ import annotations

import orchestration.host  # noqa: F401  puts layer 2's flat module on the path
from common.host import SANDBOX, Die, say
from orchestration.host.image import LABEL as INPUTS_LABEL, build_lock, inputs as image_inputs, lock_file, tag as image_tag
from sandbox_docker import DockerFailed, Refused, connect, spec as sandbox_spec  # noqa: E402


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


class Host:
    """The host's Docker for one run: install-host.sh's broker where there is one, this user's own
    otherwise, as `env` (the host stage's) says."""

    def __init__(self, env: dict):
        self.env = env
        self.docker = connect(env)

    def describe(self) -> str:
        return self.docker.describe()

    def run(self, run_id: str, *, variant: str, build_args: list[str], spec: list[str], env: dict, tty: bool) -> int:
        """The run's container, from the image of `variant` (its tag's: the driver names it) built
        with `build_args` (`--build-arg NAME=VALUE` pairs): with what
        `spec` hands it (spec.sh's entries) over `env`, its own. Its exit status, or the build's
        when that failed. A refusal of Docker's is a Die."""
        docker = self.docker
        image = image_tag(variant)
        # Nothing it is built from changed since it was: no build at all, which on a slow disk spares
        # minutes of context transfer and cache checks. Asked under the lock, as another session
        # may just have built it.
        digest = image_inputs(SANDBOX, build_args)
        try:
            with build_lock(lock_file(self.env), say=say):
                if any(i["labels"].get(INPUTS_LABEL) == digest for i in docker.images(image) if image in i["tags"]):
                    say(f"🧱 Image up to date: {image}")
                else:
                    built = docker.build(image, context=str(SANDBOX), labels={INPUTS_LABEL: digest},
                                         build_args=dict(a.split("=", 1) for a in build_args[1::2]))
                    if built:
                        return built
                    # The image the tag named before is untagged now: gone, unless a container still runs it.
                    try:
                        docker.prune()
                    except (Refused, DockerFailed) as e:
                        say(f"⚠️  Old sandbox images not pruned: {e}")

            # What the plugins handed the sandbox (env, mounts, features), and the host's own
            # services at host.docker.internal from inside: the container has a network of its
            # own, and nothing it serves is published (dev-server's demo container shows you the checkout).
            handed = sandbox_spec(spec)
            cid = docker.create(name=container_name(run_id), image=image, env={**env, **handed["env"]},
                                mounts=handed["mounts"], features=handed["features"], ports=handed["ports"],
                                interactive=True, tty=tty, remove=True, host_gateway=True)
            # The web UI removes the container by name to stop a session.
            code = docker.start(cid, attach=True, interactive=True)
        except (Refused, DockerFailed) as e:
            raise Die(f"Docker: {e}") from None
        return code if code >= 0 else 128 - code
