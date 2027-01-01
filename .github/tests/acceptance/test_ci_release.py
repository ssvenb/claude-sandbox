"""Acceptance tests of the sandbox's releases (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49, CI-50, CI-56, CI-62, CI-63, and by them CI-36, CI-57; .github/spec/SECURITY.md: CI-38, CI-51): the job of deploy.yml that may write the repository's contents, run as GitHub runs it after the images'
(ci_registry.py), with stand-ins of docker, gh and the registry. A release `X.Y.Z` is the tag X.Y.Z on each of the four images, the GitHub release of that name with the archive (what is in it: test_ci_archive.py), and the tag X.Y on the same four. The last test asks a real registry.
What only GitHub shows is tried nowhere: what the job's permissions allow, that a release becomes the latest, two runs at once, one cancelled by a newer push."""
import io
import json
import re
import shutil
import tarfile

import pytest

from acceptance import real_docker
from test_ci_auto_merge import section
from test_ci_pull_request import mapping, scalar, steps
from ci_registry import DRIVERS, EVERY, LABEL, OWN, OWNER, RUNS, SERVICES, TOKEN, WEB, Real, Registry, anew, append, event, every_job, git, installs, permissions, pushing_job, registry, releasing_job, starts, template

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
ARCHIVE = "claude-sandbox.tar.gz"
HOSTS = "src/orchestration/host/stack.py"  # a file of the host's part that is none of what the host and the containers share (CI-63)
KINDS = "src/interfaces/driver/host/kinds.py"


@pytest.fixture(scope="session")
def prepared(tmp_path_factory, template):
    """{"pushed", "released"}: what the stand-ins keep once each image is pushed, and once 0.1.0 is released after that: made once, since the commit is the same in each test."""
    registry, kept = Registry(tmp_path_factory.mktemp("prepared"), template), {}
    for image in EVERY:
        registry.runs(image)
    registry.public(*EVERY)
    kept["pushed"] = tmp_path_factory.mktemp("kept") / "pushed"
    shutil.copytree(registry.here, kept["pushed"])
    released_as(registry, "0.1.0")
    kept["released"] = kept["pushed"].with_name("released")
    shutil.copytree(registry.here, kept["released"])
    return kept


@pytest.fixture
def pushed(registry, prepared):
    """The repository with each image in the registry, shown to everybody; no release yet."""
    shutil.copytree(prepared["pushed"], registry.here, dirs_exist_ok=True)
    return registry


@pytest.fixture
def released(registry, prepared):
    """The same with the release 0.1.0."""
    shutil.copytree(prepared["released"], registry.here, dirs_exist_ok=True)
    git(registry.root, "tag", "0.1.0")
    return registry


def names(registry) -> list:
    return [r["tag_name"] for r in registry.releases]


def of(registry, tag: str) -> dict:
    """{image: what its tag names, None where it has none}"""
    return {image: registry.images.get(f"{OWNER}/{image}:{tag}") for image in EVERY}


def goes_on(registry, version, weekly=False):
    """The job on the commit checked out, which makes the release `version`, or none where that is None."""
    before = registry.releases
    done = registry.releases_it(weekly)
    assert not done.failed, f"CI-49: {done.said}"
    new = [r["tag_name"] for r in registry.releases[len(before):]]
    assert registry.releases[:len(before)] == [{**r, "latest": r["latest"] and not new} for r in before] and new == ([version] if version else []), f"CI-62: released: {new}, not {version}\n{done.said}"
    return done


def whole(registry, version, commit=None):
    """CI-49: the release is complete: the four images that `main` names at both tags, the archive on GitHub, on that commit, the latest."""
    main, minor = of(registry, "main"), version.rpartition(".")[0]
    assert all(main.values()) and main == of(registry, version) == of(registry, minor), f"CI-49: the tags {version} and {minor}: {sorted(registry.images)}"
    [release] = [r for r in registry.releases if r["tag_name"] == version]
    assert (release["latest"], release["draft"], release["commit"]) == (True, False, commit or registry.commit), f"CI-49: {release}"
    [asset] = release["assets"]
    assert asset["name"] == ARCHIVE, f"CI-49: {asset}"
    with tarfile.open(fileobj=io.BytesIO((registry.here / "assets" / str(asset["id"])).read_bytes())) as tar:
        assert tar.extractfile(f"claude-sandbox-{version}/release").read().decode() == f"{version}\n", "CI-49"
        assert tar.extractfile(f"claude-sandbox-{version}/{HOSTS}").read().decode() == git(registry.root, "show", f"{release['commit']}:{HOSTS}") + "\n", "CI-49: another commit's host's part"


def released_as(registry, version, weekly=False):
    done = goes_on(registry, version, weekly)
    whole(registry, version)
    return done


def pushes(registry, *changes, images=()) -> str:
    """A push with these changes, and the jobs of its run for `images`, which are those whose inputs change: the others' find nothing to do (test_ci_images.py)."""
    commit = registry.push(lambda root: [change(root) for change in changes])
    for image in images:
        assert registry.runs(image).pushed, f"the check itself: {image} is not another"
    return commit


def says(text):
    return lambda root: (root / "VERSION").write_text(f"{text}\n")


# --- a release (CI-49) ----------------------------------------------------------------------------------------------------

def test_CI_49_CI_62_the_first_release_and_the_order_of_its_steps(pushed):
    """CI-49, CI-62: 0.1.0, where there is no release yet: the four tags 0.1.0, the look without a login, the GitHub release, the four tags 0.1."""
    calls = released_as(pushed, "0.1.0").calls
    steps_ = []
    for c in calls:
        line = " ".join(c["argv"])
        if " imagetools create " in f" {line} ":
            steps_.append(re.search(r"--tag \S+:(\S+)", line)[1])
        elif c["argv"][:2] == ["release", "create"]:
            steps_.append("GitHub")
        elif "imagetools inspect" in line and line.endswith(":0.1.0"):
            assert not c["signed_in"], "CI-50: asked for with a login"
            steps_.append("look")
    assert steps_ == ["0.1.0"] * 4 + ["look"] * 4 + ["GitHub"] + ["0.1"] * 4, f"CI-49: {steps_}"


def test_CI_62_the_release_of_before_that_is_named_by_no_version_is_none(pushed):
    """CI-62: the one with the tag `archive`, GitHub's latest until then: 0.1.0 comes all the same, and that one stays, no longer the latest."""
    pushed.releases = [{"id": 7, "tag_name": "archive", "name": "main", "draft": False, "latest": True, "commit": pushed.commit, "assets": []}]
    released_as(pushed, "0.1.0")
    assert names(pushed) == ["archive", "0.1.0"], "CI-62"


# {what a push changes: (its changes, the version after 0.1.0)}
AFTER = {"nothing": ((), None), "a document": ((append("README.md"),), None), "a test": ((append("src/broker/tests/unit/test_stack.py"),), None), "CI's code": ((append(".github/ci.py"),), None), "what the broker is to do": ((anew("src/broker/spec/SECURITY.md"),), None),
         "an image's code": ((append(OWN[RUNS]),), "0.1.1"), "the web pages": ((append(OWN[WEB]),), "0.1.1"), "the host's part alone": ((append(HOSTS),), "0.1.1"), "the mode of a file of the host's part": ((lambda root: (root / "install.sh").chmod(0o644),), "0.1.1"),
         "a manifest of a plugin's deleted": ((lambda root: next(iter(sorted(root.glob("plugins/*/plugin.json")))).unlink(),), "0.1.1"),
         "the broker": ((append("src/broker/broker.py"),), "0.2.0"), "the broker and an image's code": ((append("src/broker/broker.py"), append(OWN[RUNS])), "0.2.0"), "a contract": ((append("src/services/credentials/host/contract.py"),), "0.2.0"),
         "a contract moved to where the list has none": ((lambda root: (root / "src/services/poll/host/contract.py").rename(root / "src/services/poll/host/another.py"),), "0.2.0"), "a contract deleted": ((lambda root: (root / "src/services/poll/host/contract.py").unlink(),), "0.2.0"),
         "the jobs' kinds": ((lambda root: (root / KINDS).write_text("# another\n"),), "0.2.0"),
         "VERSION, to the next minor": ((says("0.2"),), "0.2.0"), "VERSION, further on": ((says("0.7"),), "0.7.0"), "VERSION, to the next major": ((says("1.0"), append("src/broker/broker.py")), "1.0.0")}


@pytest.mark.parametrize("what", AFTER)
def test_CI_62_CI_63_the_next_version_by_what_has_changed(released, what):
    """CI-62, CI-63: after 0.1.0: none, a bugfix, a minor or a major."""
    changes, version = AFTER[what]
    if changes:
        released.push(lambda root: [change(root) for change in changes])
        for image in EVERY:
            released.runs(image)
    goes_on(released, version)
    if version:
        whole(released, version)


def test_CI_62_a_history_of_releases(released):
    """CI-62: each release starts from the last: bugfixes follow each other, a minor and a major begin at 0 again, VERSION counts no more once the releases have passed it; no tag X.Y.Z of an earlier release moves, and X.Y of an earlier minor stays at its last bugfix."""
    kept = {"0.1.0": of(released, "0.1.0")}
    for change, images, version in ((append(OWN[RUNS]), [RUNS], "0.1.1"), (append(OWN[SERVICES]), [SERVICES], "0.1.2"), (append("install-host.sh"), [], "0.2.0"), (append("README.md"), [], None), (append(OWN[DRIVERS]), [DRIVERS], "0.2.1"), (says("1.0"), [], "1.0.0"),
                                    (append(OWN[RUNS], "# more\n"), [RUNS], "1.0.1"), (append("src/broker/stack.py"), [], "1.1.0")):
        pushes(released, change, images=images)
        goes_on(released, version)
        if version:
            whole(released, version)
            kept[version] = of(released, version)
        assert {v: of(released, v) for v in kept} == kept, f"CI-50: with {version} a tag of an earlier release has moved"
    assert of(released, "0.1") == kept["0.1.2"] and of(released, "0.2") == kept["0.2.1"] and of(released, "1.0") == kept["1.0.1"], "CI-49: the tags X.Y"


def test_CI_62_CI_47_the_weekly_build_makes_a_bugfix(released):
    """CI-49, CI-62: the commit is the same; one image has a newer package."""
    released.holds(versions={"libc6": "2.0-1"})
    released.runs(SERVICES, weekly=True)
    released_as(released, "0.1.1", weekly=True)
    goes_on(released, None, weekly=True)


@pytest.mark.parametrize("text", ["", "0.1.0", "v0.1", "0.1\n0.2", None])
def test_CI_62_where_VERSION_says_no_version_the_check_fails(pushed, text):
    """CI-62: one line, `<major>.<minor>`; no release by a guess."""
    pushed.push((lambda root: (root / "VERSION").unlink()) if text is None else says(text))
    done = pushed.releases_it()
    assert done.failed and "VERSION" in done.said and "Traceback" not in done.said and not pushed.releases and not any(of(pushed, "0.1").values()), f"CI-62: {done.said}"


# --- when there is none (CI-56) -------------------------------------------------------------------------------------------

def test_CI_49_CI_56_CI_47_it_runs_only_once_every_image_is_through():
    """CI-49, CI-56: after the job that pushes the images, and only where every one of its images has succeeded; not in a cancelled run; one release at a time, none of which another run cuts short."""
    job, images = releasing_job(), pushing_job().key
    assert images in job.needs, f"CI-49: it does not wait for the images: {job.needs}"
    for result in ("success", "failure", "skipped", "cancelled"):
        assert starts(job=job, results={images: result}) is starts(event("schedule"), job=job, results={images: result}) is (result == "success"), f"CI-56: where the images' job ended as {result}"
    assert not starts(job=job, cancelled=True), "CI-19"
    alone = section(job.lines, "concurrency")
    group = scalar(alone, mapping(alone)["group"])
    assert "${{" not in group and "true" not in "".join(alone), f"CI-49: two runs, a push's and the weekly one, may release at once: {alone}"


def test_CI_56_CI_62_what_a_push_without_a_release_would_have_brought_counts_for_the_next(released):
    """CI-56, CI-62: a push changes the broker and an image's code, and that image's build fails: its run makes no release (the test above); the next push, of a document, brings that image, and the release is the minor that the broker's change makes."""
    released.push(lambda root: (append("src/broker/broker.py")(root), append(OWN[RUNS])(root)))
    released.fails([f"docker build .*{RUNS}:", "it went wrong"])
    assert [image for image in EVERY if released.run(image).failed] == [RUNS], "the check itself"
    released.fails()
    pushes(released, append("README.md"), images=[RUNS])
    released_as(released, "0.2.0")


def test_CI_56_a_commit_that_is_no_longer_the_head_makes_none(released):
    """CI-56: the branch has moved on as the run gets to it: that commit's own run releases it, and the job passes."""
    before = released.images
    released.push(append(HOSTS))
    released.head_is("f" * 40)
    goes_on(released, None)
    assert released.images == before, "CI-56: a tag was set"


# --- what goes wrong (CI-50) ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("private", [RUNS, WEB])
def test_CI_50_an_image_that_nobody_may_fetch_without_a_login_fails_the_check_before_there_is_a_release(pushed, private):
    """CI-50: one package is private, as each is until its owner makes it public: the check fails, naming it; no GitHub release and no tag X.Y; once it is public the same number comes."""
    pushed.public(*[image for image in EVERY if image != private])
    done = pushed.releases_it()
    assert done.failed and private in done.said and "Traceback" not in done.said, f"CI-50: {done.said}"
    assert not pushed.releases and not any(of(pushed, "0.1").values()), "CI-50"
    pushed.public(*EVERY)
    released_as(pushed, "0.1.0")


WRITES = [*(f"^docker buildx imagetools create .*/{image}:0\\.@\\.\\d+ " for image in EVERY), "^gh release create ", *(f"^docker buildx imagetools create .*/{image}:0\\.@ " for image in EVERY)]


@pytest.mark.parametrize("then", ["the same again", "another push", "a push that changes the broker"])
@pytest.mark.parametrize("kind", ["a bugfix", "a minor"])
@pytest.mark.parametrize("cut", range(len(WRITES)), ids=[*(f"X.Y.Z of the {n}." for n in (1, 2, 3, 4)), "the GitHub release", *(f"X.Y of the {n}." for n in (1, 2, 3, 4))])
def test_CI_50_what_was_left_undone_the_next_run_makes_good(released, cut, kind, then):
    """CI-50: a release fails at each of its nine writes, as if cut short there: the check fails; the next run, of the same commit or of another push, ends with one whole release: the same number where there was no GitHub release of it, the next one where there was; and no tag X.Y.Z of a released version has moved."""
    pushes(released, append(OWN[RUNS]), *([append("src/broker/broker.py")] if kind == "a minor" else []), images=[RUNS])
    first, minor = ("0.2.0", 2) if kind == "a minor" else ("0.1.1", 1)
    released.fails([WRITES[cut].replace("@", str(minor)), "it went wrong"])
    done = released.releases_it()
    assert done.failed and "Traceback" not in done.said, f"CI-50: {done.said}"
    was_released = cut > 4
    assert names(released) == ["0.1.0", *([first] if was_released else [])], f"CI-50: {names(released)}"
    kept = {v: of(released, v) for v in names(released)}
    released.fails()
    if then != "the same again":
        pushes(released, append(OWN[DRIVERS]), *([append("src/broker/broker.py", "\n# one more\n")] if "broker" in then else []), images=[DRIVERS])
    broker = "broker" in then
    if not was_released:
        version = "0.2.0" if kind == "a minor" or broker else first
    elif broker:
        version = f"0.{minor + 1}.0"
    elif of(released, "main") == of(released, first.rpartition(".")[0]):
        version = None  # the tags X.Y that were not set are where they were to go: nothing was left undone
    else:
        version = f"0.{minor}.{int(first[-1]) + 1}"
    goes_on(released, version)
    whole(released, version or first)
    assert {v: of(released, v) for v in kept} == kept, "CI-50: a tag of a released version has moved"


@pytest.mark.parametrize("fault", ["^docker login", "^docker buildx imagetools inspect .*:main$", "^gh api .*git/ref/heads/main", "^gh api .*releases/latest", "^gh api .*releases.per_page"], ids=["the registry's sign-in", "what main names", "the branch's head", "the last release", "the releases"])
def test_CI_50_an_answer_that_fails_to_come_fails_the_check_and_changes_nothing(released, fault):
    """CI-50: neither is a last release that cannot be asked for taken as none."""
    pushes(released, append(HOSTS))
    before = released.images, released.releases
    released.fails([fault, "HTTP 503: it went wrong"])
    done = released.releases_it()
    assert done.failed and "Traceback" not in done.said and (released.images, released.releases) == before, f"CI-50: {done.said}"
    released.fails()
    released_as(released, "0.1.1")


def test_CI_50_a_draft_that_a_cut_run_left_is_no_release_and_is_gone_afterwards(released):
    """CI-50: `gh release create` makes a draft, uploads its file and publishes it last; the run was cut short in between: the number is taken again."""
    pushes(released, append(HOSTS))
    released.releases = [*released.releases, {**released.releases[0], "id": 8, "tag_name": "0.1.1", "name": "0.1.1", "draft": True, "latest": False, "assets": []}]
    done = released.releases_it()
    assert not done.failed and names(released) == ["0.1.0", "0.1.1"], f"CI-50: {done.said}"
    whole(released, "0.1.1")


def test_CI_50_the_tags_of_a_release_never_move_though_github_calls_another_the_latest(released):
    """CI-50: a person has made another release the latest, of a name that is no version: the next version seems to be 0.1.0, which there is: the check fails, naming it, and no tag moves."""
    pushes(released, append(OWN[RUNS]), images=[RUNS])
    before = released.images
    released.releases = [{**released.releases[0], "latest": False}, {**released.releases[0], "id": 9, "tag_name": "a-persons", "latest": True}]
    done = released.releases_it()
    assert done.failed and "0.1.0" in done.said and released.images == before and len(released.releases) == 2, f"CI-50: {done.said}"


# --- what the job may (CI-38, CI-51) --------------------------------------------------------------------------------------

def test_CI_51_CI_38_what_that_job_may_and_what_it_changes(released):
    """CI-51, CI-38: no other job but the auto-merge's writes contents; no secret; the token in no command line, handed to gh and to the registry's sign-in alone; the checkout leaves none behind; it builds and pushes no image, and changes nothing but the release and the images' tags X.Y.Z and X.Y."""
    writes = [(name, key) for name, key, lines in every_job() if isinstance(p := permissions(lines), dict) and p.get("contents") == "write" and not name.startswith("auto-merge")]
    job = releasing_job()
    assert writes == [("deploy.yml", job.key)] and permissions(job.lines) == {"contents": "write", "packages": "write"}, f"CI-51: {writes}, {permissions(job.lines)}"
    assert "environment" not in job.keys and not re.search(r"\bsecrets\b", "\n".join(job.lines)), "CI-51: the job is handed a secret"
    for step in steps("\n".join(job.lines)):
        assert "uses" not in mapping(step) or re.search(r"persist-credentials:\s*false\b", "\n".join(step)), "CI-51: the checkout leaves the token behind"
    pushes(released, append(OWN[RUNS]), images=[RUNS])
    calls = released_as(released, "0.1.1").calls
    assert calls and not [c["argv"] for c in calls if TOKEN in " ".join(c["argv"])], "CI-51"
    assert not [c["argv"] for c in calls if c["tool"] == "docker" and TOKEN in json.dumps(c["env"])], "CI-51: docker has the token in its environment"
    assert not (released.home / ".docker").exists(), "CI-51: the token is left on the runner"
    changing = [" ".join(c["argv"]) for c in calls if not re.match(r"login |buildx imagetools inspect ", " ".join(c["argv"])) and not (c["argv"][0] == "api" and "--method" not in c["argv"])]
    others = [line for line in changing if not re.match(rf"release create 0\.1\.1 |buildx imagetools create .*--tag {re.escape(OWNER)}/[a-z-]+:0\.1(\.1)? ", line)]
    assert len(changing) == 9 and not others, f"CI-51: it changes {others or changing}"


def test_CI_51_it_runs_no_code_of_a_plugin_an_agent_or_a_test(pushed):
    """CI-51: every plugin's, agent's and test's code there is broken, and would say so were it run or imported: the release is made all the same; its job installs no environment and starts no test."""
    def broken(root):
        for file in [*root.glob("plugins/*/*.py"), *root.glob("agents/*/*.py"), root / "conftest.py"]:
            file.write_text("raise SystemExit('it was run')\n")
    pushed.push(broken)
    for image in EVERY:
        pushed.runs(image)
    assert "it was run" not in released_as(pushed, "0.1.0").said
    text = "\n".join(line.partition(" # ")[0] for line in releasing_job().lines)
    assert not re.search(r"\buv\b|pytest|npm|install\.sh", text), "CI-51"


# --- a real registry ------------------------------------------------------------------------------------------------------

def test_CI_49_CI_50_on_a_real_registry_the_tags_are_the_very_images(tmp_path, template):
    """CI-49, CI-50, STK-05: four images of the test's own in a registry: after the release each tag, X.Y.Z and X.Y, names the very manifest that `main` names, no list made of it, and docker pulls it by the tag; after a bugfix of one image X.Y is at that, and the old X.Y.Z where it was."""
    real_docker.needed()
    registry = Real(tmp_path, template, to_everybody=True)
    try:
        def image_of(image, more=""):
            ref = f"{registry.at}/an-owner/{image}:main"
            real_docker.docker("build", "--quiet", "--provenance=false", "--tag", ref, "-", input=f"FROM scratch\nLABEL of={image}{more} {LABEL}={installs(registry.root, image)['labels'][LABEL]}\n")
            real_docker.docker("push", "--quiet", ref)
        for image in EVERY:
            image_of(image)
        goes_on(registry, "0.1.0")
        first = {image: registry.tags(image) for image in EVERY}
        assert all(set(tags) == {"main", "0.1", "0.1.0"} and len(set(tags.values())) == 1 for tags in first.values()), f"CI-49: {first}"
        goes_on(registry, None)
        image_of(RUNS, "-anew")
        goes_on(registry, "0.1.1")
        now = {image: registry.tags(image) for image in EVERY}
        for image, tags in now.items():
            assert tags["main"] == tags["0.1"] == tags["0.1.1"] and tags["0.1.0"] == first[image]["main"] and (tags["0.1"] != tags["0.1.0"]) is (image == RUNS), f"CI-49: {image}: {tags}"
        ref = f"{registry.at}/an-owner/{RUNS}:0.1"
        real_docker.docker("pull", "--quiet", ref)
        assert real_docker.docker("image", "inspect", "--format", '{{index .Config.Labels "of"}}', ref).strip() == f"{RUNS}-anew", "CI-50"
    finally:
        registry.close()
