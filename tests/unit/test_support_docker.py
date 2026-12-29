"""The stand-in docker (tests/stubs/fake_docker.py, tests/stubs/fake_engine.py) as several callers use it at once."""
import json
import os
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from support.harness import FakeDocker, Sandbox, fake_engine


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


def test_a_call_that_is_being_written_is_none_yet(tmp_path):
    (tmp_path / "calls.jsonl").write_text('["ps"]\n["rm", "a"]\n["inspe')
    assert FakeDocker(tmp_path).calls() == [["ps"], ["rm", "a"]]


def test_a_container_that_is_added_is_there_whole_or_not_at_all_and_none_is_lost(tmp_path):
    """While the stand-in's own processes read them and make others."""
    docker, over, torn = FakeDocker(tmp_path), threading.Event(), []
    docker.running("first")

    def read():
        while not over.is_set():
            try:
                json.loads((tmp_path / "containers.json").read_text())
            except ValueError as e:
                torn.append(e)
    reader = threading.Thread(target=read)
    reader.start()
    adding = [threading.Thread(target=lambda n=n: [docker.running(f"c{n}-{i}", image="x" * 20000) for i in range(10)]) for n in range(4)]
    for t in adding:
        t.start()
    for t in adding:
        t.join()
    over.set()
    reader.join()
    assert torn == [] and len(json.loads((tmp_path / "containers.json").read_text())) == 41


def test_an_engine_that_is_stopped_writes_nothing_any_more(sb):
    """How a container ended lies in the test's directory, which goes as soon as the test is over (#537)."""
    fake = sb.docker()
    containers = fake_engine._serving[sb.env["DOCKER_HOST"]].containers
    ids = [f"{n:064x}" for n in range(8)]
    for cid in ids:
        containers.start(cid, False, ["sleep", "300"], dict(os.environ))
    fake_engine.stop(sb.env["DOCKER_HOST"])
    assert [cid for cid in ids if not (fake.dir / f"exit-{cid}").exists()] == [], "these are still to be written"
    assert not [t for t in threading.enumerate() if getattr(getattr(t, "_target", None), "__module__", None) == "fake_engine" and t.name.startswith("container ")]
