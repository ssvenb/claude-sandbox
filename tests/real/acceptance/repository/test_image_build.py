"""Acceptance tests: REQUIREMENTS.md › Installation and running › Image build (INST-31..36, INST-46,
INST-130, INST-132..INST-138), through the sandbox's run: the run process every driver starts
(runs.command(), what run.sh, the web UI and the orchestrator run), with `docker` stood in for by
image_docker.py (beside this file), which keeps images and containers as Docker does and records
every call. What needs a real Docker build (INST-37, 38, 47, 131) is tests/e2e/acceptance's.

An image "the sandbox's run built" under the earlier tag scheme is one with the label every such
build carried (claude-sandbox.inputs); one built by hand has none.
"""
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from acceptance.services import agents_creates, needs_services, settings_of
from support.harness import REPO, FakeDocker

from interfaces.driver.host import runs

HERE = Path(__file__).resolve().parents[3] / "acceptance"

# As tests/integration/test_run.py runs a session: a token, and plugins that need neither the network,
# a GitHub App nor a Docker socket.
BASE = {"agentVersion": "1.2.3", "agents": {"claude": {"auth": "tok"}}, "plugins": {
    name: {"enabled": True} for name in ("dev-server", "agent-status")}}

OLD_LABEL = {"claude-sandbox.inputs": "e" * 64}  # what the sandbox's run's builds carry
IMAGE_VERBS = ("images", "image", "build", "buildx", "rmi", "pull")
REMOVALS = ("rmi", "image rm", "image remove", "image prune")


def expected_tag(agent: str, name: str, group: bool = False) -> str:
    """INST-33's tag, worked out from its text."""
    kind = "group" if group else "project"
    digest = hashlib.sha256(f"{agent}:{kind}:{name}".encode()).hexdigest()[:12]
    part = re.sub(r"[^A-Za-z0-9_.-]", "-", f"{agent}-group-{name}" if group else f"{agent}-{name}")
    return f"claude-agent:{part[:128 - len('-' + digest)]}-{digest}"


def is_removal(call) -> bool:
    return " ".join(call[:2]) in REMOVALS or call[0] == "rmi"


class Docker:
    """The stand-in's state: its images, containers and calls."""

    def __init__(self, directory: Path):
        self.dir = directory

    def images(self) -> list[dict]:
        path = self.dir / "images.json"
        return json.loads(path.read_text()) if path.exists() else []

    def ids(self) -> set[str]:
        return {i["Id"] for i in self.images()}

    def tagged(self, tag: str) -> list[dict]:
        return [i for i in self.images() if tag in i.get("RepoTags", [])]

    def add_image(self, tags=(), labels=None) -> str:
        images = self.images()
        n = len(images) + 1
        image_id = f"sha256:{'c' * 8}{n:056x}"
        images.append({"Id": image_id, "RepoTags": list(tags), "Config": {"Labels": dict(labels or {})},
                       "Created": "2026-01-01T00:00:00Z"})
        (self.dir / "images.json").write_text(json.dumps(images))
        return image_id

    def add_container(self, image_id: str, running: bool) -> None:
        path = self.dir / "containers.json"
        containers = json.loads(path.read_text()) if path.exists() else []
        containers.append({"Id": f"{'d' * 8}{len(containers) + 1:056x}", "Name": f"/other-{len(containers)}",
                           "Image": image_id, "create": {},
                           "Config": {"Tty": False, "Labels": {}},
                           "State": {"Status": "running" if running else "exited", "Running": running},
                           "NetworkSettings": {"Ports": {}}})
        path.write_text(json.dumps(containers))

    def calls(self) -> list[list]:
        return FakeDocker(self.dir).calls()

    def builds(self) -> list[list]:
        return [c for c in self.calls() if c[0] == "build" or c[:2] in (["image", "build"], ["buildx", "build"])]

    def creates(self) -> list[dict]:
        return [c[2] for c in agents_creates(self.calls())]

    def hook(self, name: str, body: str) -> None:
        (self.dir / name).write_text(body)


class Session:
    """Sessions of the sandbox's run, each a process of its own, as a driver starts one."""

    def __init__(self, sb, docker: Docker, projects: Path, services):
        self.sb, self.docker, self.projects, self.services = sb, docker, projects, services
        self.checkout = REPO
        self.group_names = ()

    def project(self, name: str, config=None) -> Path:
        """A project's file, in the projects' directory, `config` (BASE) its configuration."""
        self.sb.config(config or BASE)
        path = self.projects / f"{name}.json"
        shutil.copy(self.sb.tmp / "project.json", path)
        if self.group_names:  # the configuration written again names the groups there were
            self.groups(*self.group_names)
        return path

    def groups(self, *names: str) -> None:
        """The project groups the sandbox's settings name (each with the group's settings of BASE)."""
        self.group_names = names
        settings = settings_of(self.sb) / "settings.json"
        data = json.loads(settings.read_text())
        data["groups"] = sorted(names)
        settings.write_text(json.dumps(data))
        for name in names:
            group = settings_of(self.sb) / "groups" / f"{name}.json"
            if not group.exists():
                shutil.copy(settings_of(self.sb) / "groups" / "test.json", group)

    def enter(self) -> None:
        """What the test has written until now is what the services keep; but for a project whose group is gone, which goes with it."""
        there = json.loads((settings_of(self.sb) / "settings.json").read_text())["groups"]
        for file in self.projects.glob("*.json"):
            if json.loads(file.read_text())["group"] not in there:
                file.unlink()
        self.services.enter()

    def argv(self, args) -> list[str]:
        main = self.checkout / "src/interfaces/driver/host/__main__.py"
        return [sys.executable, str(main), *args] if self.checkout != REPO else [*runs.command(), *args]

    def run(self, *args, timeout=90, **env):
        self.enter()
        done = subprocess.run(self.argv(args), cwd=self.sb.cwd, env=self.sb._env(env), capture_output=True,
                              text=True, timeout=timeout, check=False)
        done.output = done.stdout + done.stderr
        return done

    def start(self, *args, out: Path, **env):
        needs_services()
        self.enter()
        return subprocess.Popen(self.argv(args), cwd=self.sb.cwd, env=self.sb._env(env), stdout=open(out, "w"),
                                stderr=subprocess.STDOUT)

    def of(self, name: str, *args, **env):
        """A session of project `name` (its file made where there is none)."""
        if not (self.projects / f"{name}.json").exists():
            self.project(name)
        return self.run("--project", name, *args, **env)


@pytest.fixture
def session(sb, short_tmp, credentials_service):
    sb.docker()
    sb.stub("docker", f'exec "{sys.executable}" "{HERE / "image_docker.py"}" "$@"\n')
    sb.env["TMPDIR"] = str(short_tmp)
    auth = settings_of(sb) / "auth.json"
    auth.write_text(json.dumps({"tok": {"type": "claude-token", "token": "t"}}))
    auth.chmod(0o600)
    projects = settings_of(sb) / "projects"
    projects.mkdir()
    sb.config(BASE)
    return Session(sb, Docker(sb.tmp / "fake-docker"), projects, credentials_service)


def only(docker: "Docker", tag: str) -> dict:
    """The one image `tag` names."""
    found = docker.tagged(tag)
    assert len(found) == 1, f"{len(found)} images tagged {tag}: {docker.images()}"
    return found[0]


def last_tag(session) -> str:
    """The tag of the last build (whatever the scheme: the requirement under test is not INST-33)."""
    builds = session.docker.builds()
    assert builds, "nothing was built"
    return builds[-1][builds[-1].index("--tag") + 1]


def ok(done):
    assert done.returncode == 0, f"exit {done.returncode}\n{done.output}"
    return done


def started_on(session, tag: str) -> bool:
    """Whether the last container the run created runs the image `tag` names (by its tag or its id)."""
    ids = [i["Id"] for i in session.docker.tagged(tag)]
    created = session.docker.creates()
    return bool(created and len(ids) == 1 and created[-1]["Image"] in (tag, ids[0]))


def wait_for(predicate, what: str, seconds: float = 60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}")


# --- INST-33, INST-132: the tag --------------------------------------------------------------------

def test_inst33_a_projects_image_is_tagged_with_the_agent_the_project_and_its_hash(session):
    """INST-33: claude-agent:<agent>-<project>-<hash>, the hash the first 12 hex digits of the
    SHA-256 of <agent>:project:<project>."""
    done = ok(session.of("my-app"))
    tag = expected_tag("claude", "my-app")
    assert [b for b in session.docker.builds() if tag in b], \
        f"no build tagged {tag}: {session.docker.builds()}"
    assert started_on(session, tag), done.output


def test_inst33_a_project_groups_image_is_tagged_with_group_and_its_hash(session):
    """INST-33: claude-agent:<agent>-group-<group>-<hash> for a project group's run, the hash of
    <agent>:group:<group>."""
    session.groups("test", "team")
    ok(session.run("--group", "team"))
    tag = expected_tag("claude", "team", group=True)
    assert [b for b in session.docker.builds() if tag in b], f"no build tagged {tag}: {session.docker.builds()}"
    assert started_on(session, tag)


@pytest.mark.parametrize("name", ["a b+c", "ü-app", "x" * 200])
def test_inst33_other_characters_are_replaced_and_the_tag_is_cut_to_128(session, name):
    """INST-33: each character before -<hash> other than a letter, a digit, _, . and - is a -, and
    that part is cut so the tag after claude-agent: is at most 128 characters."""
    ok(session.of(name))
    tag = expected_tag("claude", name)
    assert len(tag.split(":", 1)[1]) <= 128
    assert [b for b in session.docker.builds() if tag in b], f"no build tagged {tag}: {session.docker.builds()}"


def test_inst33_the_tag_is_the_same_whatever_the_other_build_args(session):
    """INST-33: whatever its other build args (a new CLI release here), a project's tag stays."""
    ok(session.of("app"))
    session.project("app", {**BASE, "agentVersion": "1.2.4"})
    ok(session.of("app"))
    tags = [b[b.index("--tag") + 1] for b in session.docker.builds()]
    assert len(tags) == 2 and tags[0] == tags[1] == expected_tag("claude", "app"), tags


@pytest.mark.parametrize("first, second", [
    (("project", "a b"), ("project", "a-b")),
    (("project", "x" * 200 + "1"), ("project", "x" * 200 + "2")),  # the same once cut
    (("project", "test"), ("group", "test")),
    (("project", "group-team"), ("group", "team")),
    (("group", "team"), ("group", "crew")),
])
def test_inst132_two_projects_or_groups_never_share_a_tag(session, first, second):
    """INST-132: two projects, two groups, or a project and a group: different tags, whatever their names."""
    session.groups("test", "team", "crew")
    for kind, name in (first, second):
        ok(session.run("--group", name) if kind == "group" else session.of(name))
    tags = [b[b.index("--tag") + 1] for b in session.docker.builds()]
    assert len(tags) == 2 and tags[0] != tags[1], tags
    assert len(session.docker.tagged(tags[0])) == 1 and len(session.docker.tagged(tags[1])) == 1


# --- INST-31, INST-34, INST-35, INST-36, INST-133, INST-130: whether it builds, and on what ---------

def test_inst31_no_image_with_the_tag_builds_it_then_starts_the_container_on_it(session):
    """INST-31: no image has the tag: the run builds it and, once built, starts the container on it."""
    ok(session.of("app"))
    calls = session.docker.calls()
    build = calls.index(session.docker.builds()[0])
    create = calls.index(agents_creates(calls)[0])
    assert build < create
    assert started_on(session, last_tag(session))


def test_inst31_an_image_built_from_other_inputs_is_built_again(session):
    """INST-31: the image the tag names was not built from the session's build inputs: built."""
    ok(session.of("app"))
    tag = last_tag(session)
    images = session.docker.images()
    for i in images:  # as if built from other inputs (an earlier checkout's)
        i["Config"]["Labels"] = {k: "0" * len(v) if k.startswith("claude-sandbox") else v for k, v in i["Config"]["Labels"].items()}
    (session.docker.dir / "images.json").write_text(json.dumps(images))
    stale = only(session.docker, tag)["Id"]
    ok(session.of("app"))
    assert len(session.docker.builds()) == 2
    assert started_on(session, tag) and only(session.docker, tag)["Id"] != stale


def test_inst34_a_rebuild_moves_the_tag_to_the_new_image(session):
    """INST-34: once built again (a new CLI release), the tag names the new image, and only it."""
    ok(session.of("app"))
    tag = last_tag(session)
    first = only(session.docker, tag)
    session.project("app", {**BASE, "agentVersion": "1.2.4"})
    ok(session.of("app"))
    assert len(session.docker.builds()) == 2 and last_tag(session) == tag
    assert only(session.docker, tag)["Id"] != first["Id"]
    assert started_on(session, tag)


def test_inst35_an_image_built_from_the_sessions_inputs_is_not_built_again(session):
    """INST-35: the image was built from the session's build inputs: no `docker build`, the
    container on that image."""
    ok(session.of("app"))
    tag = last_tag(session)
    image = only(session.docker, tag)
    ok(session.of("app"))
    assert len(session.docker.builds()) == 1
    assert len(session.docker.creates()) == 2 and session.docker.creates()[-1]["Image"] in (tag, image["Id"])


def test_inst36_an_up_to_date_image_stays_on_its_base_images(session):
    """INST-36: while the image was built from the session's inputs, the container starts on it as it
    is: no newer base image fetched, nothing built."""
    ok(session.of("app"))
    before = len(session.docker.calls())
    ok(session.of("app"))
    later = session.docker.calls()[before:]
    assert not [c for c in later if c[0] in ("pull", "build", "buildx") or c[:2] in (["image", "pull"], ["image", "build"])], later
    assert started_on(session, last_tag(session))


def base_images() -> list[str]:
    """The base images the Dockerfile names (FROM, its ARGs' defaults filled in), not its own stages."""
    text = (REPO / "Dockerfile").read_text()
    defaults = dict(re.findall(r"^ARG (\w+)=(\S*)", text, re.M))
    stages, bases = set(), []
    for ref, _, stage in re.findall(r"^FROM\s+(\S+)(\s+AS\s+(\S+))?", text, re.M | re.I):
        ref = re.sub(r"\$\{(\w+)\}", lambda m: defaults.get(m[1], ""), ref)
        if ref not in stages and ref not in bases:
            bases.append(ref)
        if stage:
            stages.add(stage)
    return bases


def test_inst133_a_build_fetches_the_newest_base_images(session):
    """INST-133: a build of the run's is on the newest published base images, fetched for that build
    (`docker build --pull`, or a pull of each base image before it), never the host's older ones."""
    ok(session.of("app"))
    calls = session.docker.calls()
    [build] = session.docker.builds()
    pulled = any(a == "--pull" or a.startswith("--pull=") and a.split("=", 1)[1] in ("true", "always") for a in build)
    if not pulled:
        at = calls.index(build)
        fetched = {c[-1] for c in calls[:at] if c[0] == "pull" or c[:2] == ["image", "pull"]}
        missing = [b for b in base_images() if b not in fetched and f"docker.io/library/{b}" not in fetched]
        assert not missing, f"the build {build} fetched no newer {missing}: neither --pull nor a pull of each"


def test_inst130_a_failed_build_starts_nothing_keeps_the_tag_and_is_the_runs_status(session):
    """INST-130: the build fails: no container, the tag still on the image it named, the build's status."""
    ok(session.of("app"))
    tag = last_tag(session)
    before = only(session.docker, tag)
    session.project("app", {**BASE, "agentVersion": "1.2.4"})
    session.docker.hook("on-build", "exit 7\n")
    done = session.of("app")
    assert len(session.docker.builds()) == 2, "nothing was built"
    assert done.returncode == 7, done.output
    assert len(session.docker.creates()) == 1  # the first session's alone
    assert only(session.docker, tag)["Id"] == before["Id"]


# --- INST-134: the build inputs ---------------------------------------------------------------------

@pytest.fixture
def checkout(session, tmp_path, credentials_service):
    """A copy of the sandbox's checkout, to change its files, which the run and the services run from, as
    install.sh sets them up (STK-05): the sandbox service's container program builds the image (SBX-03),
    from the checkout the service runs from."""
    root = tmp_path / "checkout"
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True,
                           text=True, check=True).stdout.splitlines()
    for rel in files:
        src = REPO / rel
        if rel.startswith("web/") or not src.is_file():
            continue
        dst = root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
    session.checkout = root
    credentials_service.root = root  # the services', started once the fixtures are done (services.py)
    return root


def rebuilt_after(session, change) -> bool:
    ok(session.of("app"))
    builds = len(session.docker.builds())
    change()
    ok(session.of("app"))
    return len(session.docker.builds()) > builds


def a_plugin(checkout: Path) -> Path:
    return checkout / "plugins/dev-server"


def test_inst134_a_changed_file_the_dockerfile_copies_is_a_change(session, checkout):
    """INST-134: a plugin's file (an install hook) changed: built again."""
    hook = checkout / "plugins/github/install.sh"
    assert rebuilt_after(session, lambda: hook.write_text(hook.read_text() + "\n# changed\n"))


def test_inst134_a_changed_mode_of_a_copied_file_is_a_change(session, checkout):
    """INST-134: a copied file's mode changed: built again."""
    hook = a_plugin(checkout) / "plugin.json"
    assert rebuilt_after(session, lambda: hook.chmod(hook.stat().st_mode ^ 0o100))


def test_inst134_the_container_side_code_under_src_is_a_build_input(session, checkout):
    """INST-134: the sandbox's container-side code under src/ changed: built again."""
    entry = checkout / "src/orchestration/container/entrypoint.sh"
    assert rebuilt_after(session, lambda: entry.write_text(entry.read_text() + "\n# changed\n"))


def test_inst134_a_new_agent_file_is_a_change(session, checkout):
    """INST-134: every agent's files are inputs (another agent's than the session's too)."""
    other = checkout / "agents/copilot/notes.txt"
    assert rebuilt_after(session, lambda: other.write_text("new\n"))


def test_inst134_the_dockerfile_is_a_build_input(session, checkout):
    """INST-134: the Dockerfile changed: built again."""
    dockerfile = checkout / "Dockerfile"
    assert rebuilt_after(session, lambda: dockerfile.write_text(dockerfile.read_text() + "\n# changed\n"))


def test_inst134_a_build_arg_is_a_build_input(session):
    """INST-134: a build arg changed (the plugins enabled): built again."""
    ok(session.of("app"))
    session.project("app", {**BASE, "plugins": {"dev-server": {"enabled": True}}})
    ok(session.of("app"))
    assert len(session.docker.builds()) == 2


@pytest.mark.parametrize("rel", ["plugins/dev-server/tests/unit/test_new.py", "agents/claude/tests/notes.txt",
                                 "plugins/dev-server/__pycache__/x.pyc", "agents/claude/.env.local", "plugins/dev-server/README.md",
                                 "plugins/dev-server/spec/REQUIREMENTS.md", "agents/claude/README.md", "agents/claude/spec/models/its/its.smt2"])
def test_inst134_what_dockerignore_leaves_out_is_no_build_input(session, checkout, rel):
    """INST-134: a file .dockerignore leaves out of the build context (a plugin's or an agent's tests,
    say) is no build input: changing it builds nothing. CMP-13: nor a component's README or its spec/."""
    path = checkout / rel

    def change():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("changed\n")
    assert not rebuilt_after(session, change)


def test_inst134_a_file_the_dockerfile_does_not_copy_is_no_build_input(session, checkout):
    """INST-134: only what the Dockerfile copies counts: the README changed builds nothing."""
    readme = checkout / "README.md"
    assert not rebuilt_after(session, lambda: readme.write_text(readme.read_text() + "\nchanged\n"))


# --- INST-46, INST-136, INST-138, INST-135: removing old images at a session's start -------------

def old_images(docker: Docker) -> dict[str, str]:
    """Old images (INST-136): an untagged one, the run's."""
    return {"untagged": docker.add_image([], OLD_LABEL)}


def removals(docker: Docker) -> list[int]:
    return [i for i, c in enumerate(docker.calls()) if is_removal(c)]


def test_inst46_old_images_go_after_the_build(session):
    """INST-46, INST-136: at a session's start, once it has built its image, every old image goes:
    an untagged one."""
    old = old_images(session.docker)
    ok(session.of("app"))
    left = {k: v for k, v in old.items() if v in session.docker.ids()}
    assert not left, f"old images left: {left}"
    calls = session.docker.calls()
    build = calls.index(session.docker.builds()[0])
    assert removals(session.docker) and min(removals(session.docker)) > build, calls


def test_inst46_old_images_go_when_the_image_was_up_to_date(session):
    """INST-46: no build needed, the old images go all the same."""
    ok(session.of("app"))
    old = old_images(session.docker)
    ok(session.of("app"))
    assert len(session.docker.builds()) == 1
    left = {k: v for k, v in old.items() if v in session.docker.ids()}
    assert not left, f"old images left: {left}"


def test_inst46_old_images_go_when_the_build_failed(session):
    """INST-46: whether or not the build succeeded."""
    old = old_images(session.docker)
    session.docker.hook("on-build", "exit 5\n")
    done = session.of("app")
    assert done.returncode == 5, done.output
    left = {k: v for k, v in old.items() if v in session.docker.ids()}
    assert not left, f"old images left: {left}"


def test_inst46_the_image_the_tag_named_before_a_rebuild_goes(session):
    """INST-46: once a new image is built, the one the tag named before goes."""
    ok(session.of("app"))
    tag = last_tag(session)
    first = only(session.docker, tag)
    session.project("app", {**BASE, "agentVersion": "1.2.4"})
    ok(session.of("app"))
    assert first["Id"] not in session.docker.ids(), "the image the tag named before is left"
    only(session.docker, tag)


def test_inst136_inst135_what_is_no_old_image_stays(session):
    """INST-136, INST-135: the run removes no image but old ones: not one a container uses, running
    or stopped (though built by the run), not one built by hand (INST-37), not
    one of another project's whose file is there, nor anything that is not the sandbox's."""
    d = session.docker
    stays = {
        "by hand": d.add_image(["claude-agent:claude"]),
        "by hand, untagged": d.add_image([]),
        "another image": d.add_image(["debian:trixie-slim"]),
        "used by a stopped container": d.add_image(["claude-agent:claude-stopped"], OLD_LABEL),
        "used by a running container": d.add_image([], OLD_LABEL),
    }
    d.add_container(stays["used by a stopped container"], running=False)
    d.add_container(stays["used by a running container"], running=True)
    ok(session.of("other"))
    stays["another project's"] = only(d, last_tag(session))["Id"]
    tags = {i["Id"]: i["RepoTags"] for i in d.images()}
    ok(session.of("app"))
    gone = {k: v for k, v in stays.items() if v not in d.ids()}
    assert not gone, f"removed what is no old image: {gone}"
    retagged = {k: v for k, v in stays.items() if {i["Id"]: i["RepoTags"] for i in d.images()}[v] != tags[v]}
    assert not retagged, f"untagged what is no old image: {retagged}"


def test_inst138_a_deleted_projects_images_go(session):
    """INST-138, INST-136: a project's file deleted: its images go at the next removal of old images."""
    d = session.docker
    ok(session.of("gone"))
    gone = only(d, last_tag(session))
    ok(session.of("kept"))
    kept = only(d, last_tag(session))
    (session.projects / "gone.json").unlink()
    ok(session.of("kept"))
    assert gone["Id"] not in d.ids(), "the deleted project's image is left"
    assert kept["Id"] in d.ids()


def test_inst138_a_group_taken_out_of_the_groups_loses_its_images(session):
    """INST-138, INST-136: a project group taken out of the project groups: its images go."""
    d = session.docker
    session.groups("test", "team")
    ok(session.run("--group", "team"))
    team = only(d, last_tag(session))
    session.groups("test")
    ok(session.of("app"))
    assert team["Id"] not in d.ids(), "the removed group's image is left"


def test_inst138_a_deleted_projects_image_a_container_uses_stays(session):
    """INST-138: except one a container, running or stopped, uses."""
    d = session.docker
    ok(session.of("gone"))
    gone = only(d, last_tag(session))
    d.add_container(gone["Id"], running=False)
    (session.projects / "gone.json").unlink()
    ok(session.of("kept"))
    assert gone["Id"] in d.ids()


# --- INST-137: when a session's container ends -----------------------------------------------------

def test_inst137_old_images_go_when_a_sessions_container_ends(session, tmp_path):
    """INST-137: once a session's container ends, the old images (made old while it ran) go."""
    d = session.docker
    running, release = tmp_path / "running", tmp_path / "release"
    d.hook("on-start", f'touch "{running}"; while [ ! -e "{release}" ]; do sleep 0.1; done\n')
    session.project("app")
    proc = session.start("--project", "app", out=tmp_path / "out")
    try:
        wait_for(running.exists, "the container to run")
        old = old_images(d)
        release.touch()
        assert proc.wait(timeout=60) == 0, (tmp_path / "out").read_text()
    finally:
        if proc.poll() is None:
            proc.kill()
    left = {k: v for k, v in old.items() if v in d.ids()}
    assert not left, f"old images left after the container ended: {left}"


# --- INST-32: one at a time ---------------------------------------------------------------------------

def image_calls(calls) -> list:
    return [c for c in calls if c[0] in IMAGE_VERBS]


@pytest.mark.parametrize("held", ["on-build", "on-remove"])
def test_inst32_a_session_waits_while_another_builds_or_removes_old_images(session, tmp_path, held):
    """INST-32: while another session builds (or removes old images), a session starting says it waits
    and checks nothing of its own image until that one is done."""
    d = session.docker
    holding, release = tmp_path / "holding", tmp_path / "release"
    d.hook(held, f'touch "{holding}"; while [ ! -e "{release}" ]; do sleep 0.1; done\n')
    if held == "on-remove":
        old_images(d)  # something to remove
    session.project("first")
    session.project("second")
    first = session.start("--project", "first", out=tmp_path / "first")
    second = None
    try:
        wait_for(holding.exists, f"the first session to be held in {held}")
        before = len(d.calls())
        second = session.start("--project", "second", out=tmp_path / "second")
        wait_for(lambda: "wait" in (tmp_path / "second").read_text().lower(), "the second session to say it waits")
        time.sleep(2)
        assert image_calls(d.calls()[before:]) == [], "the second session went on while the first was held"
        release.touch()
        assert first.wait(timeout=60) == 0, (tmp_path / "first").read_text()
        assert second.wait(timeout=60) == 0, (tmp_path / "second").read_text()
    finally:
        release.touch()
        for p in (first, second):
            if p is not None and p.poll() is None:
                p.kill()
    assert len(d.builds()) == 2


# --- INST-135: no other host program removes an image --------------------------------------------

# The sandbox's run path: the driver interface's run, the sandbox service's image and container, the
# Docker orchestration and the broker that carry its operations.
RUN_PATH = ("src/interfaces/driver/host/", "src/services/sandbox/host/", "src/orchestration/host/", "src/broker/")
REMOVAL = re.compile(r"""\brmi\b|image[."',\s]+(prune|rm|remove)\b|\.prune\(|remove_image|images?_remove|image_prune""")


def host_code() -> list[Path]:
    """The other host programs' code: the drivers (the web UI server, the orchestrator), the services
    (the polling service among them), the plugins' and agents' host code, the installers."""
    files = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=REPO, capture_output=True,
                           text=True, check=True).stdout.splitlines()
    found = []
    for rel in files:
        if rel.startswith(RUN_PATH) or "/tests/" in f"/{rel}" or "/container/" in rel:
            continue
        top = rel.split("/")[0]
        if top in ("plugins", "agents"):  # their host side: plugin.py, agent.py alone (ARCHITECTURE.md, rule 21)
            if rel.endswith(("/plugin.py", "/agent.py")):
                found.append(REPO / rel)
        elif top in ("drivers", "src") and rel.endswith((".py", ".sh", ".mjs", ".js")) \
                or rel in ("install.sh", "install-host.sh", "run.sh"):
            found.append(REPO / rel)
    return found


def test_inst135_no_host_program_but_the_run_removes_an_image():
    """INST-135: no host program but the sandbox's run (whichever driver started it) removes an image:
    no image removal (docker rmi, image rm, image prune, or the sandbox API's) in their code."""
    offending = []
    for path in host_code():
        for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            code = line.split("#", 1)[0] if path.suffix in (".py", ".sh") or path.name.endswith(".sh") else line
            if REMOVAL.search(code):
                offending.append(f"{path.relative_to(REPO)}:{n}: {line.strip()}")
    assert not offending, "\n".join(offending)
