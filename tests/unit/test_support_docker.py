"""The stand-in docker (tests/stubs/fake_docker.py, tests/stubs/fake_engine.py) as several callers use it at once."""
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest

from support.harness import Sandbox, fake_engine


@pytest.fixture
def sb(tmp_path):
    made = Sandbox(tmp_path)
    yield made
    made.close()


def test_containers_removed_made_and_started_at_once_are_each_kept_as_asked(sb):
    """The sandbox service removes a run's tied containers side by side (SBX-14): no removal, create or
    start undoes another's."""
    fake = sb.docker()
    going, coming = [f"old-{n}" for n in range(12)], [f"new-{n}" for n in range(12)]
    for name in going:
        fake.running(name)
    env = {**os.environ, **sb.env}

    def docker(*args):
        subprocess.run([str(sb.bin / "docker"), *args], env=env, check=True, capture_output=True)

    def make(name):
        fake_engine.fake_docker_create(str(fake.dir), name, {"Image": "x", "Tty": False, "Labels": {}})
        docker("start", name)

    with ThreadPoolExecutor(24) as pool:
        list(pool.map(lambda job: job[0](*job[1]), [j for old, new in zip(going, coming)
                                                    for j in ((docker, ("rm", "--force", old)), (make, (new,)))]))
    kept = {c["Name"].lstrip("/"): c["State"]["Status"] for c in json.loads((fake.dir / "containers.json").read_text())}
    assert kept == {name: "running" for name in coming}
