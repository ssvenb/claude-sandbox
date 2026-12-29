"""Acceptance tests of the archive of the host's part, which CI puts on the repository's GitHub release (.github/spec/REQUIREMENTS.md, "Tests in CI": CI-49, CI-50, CI-56, and by them CI-36; › Installation and running: what the host's part is; SECURITY.md: CI-51): the job of tests.yml that may write the repository's
contents, run as GitHub runs it after the images' (ci_registry.py), with stand-ins of docker, gh and the registry. The release is called `main` and its tag `archive`: a tag of the branch's name would stand in for the branch in `git fetch origin main`. The archive has one folder, `claude-sandbox-<commit>`, and in
it images.json, `{<image>: "sha256:…"}`. That the installers, run.sh and the broker have in it all that they need, is tried here on a host of stand-ins (tests/acceptance/installers.py); the last test asks a real registry for the digests."""
import gzip
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import zlib

import pytest

from acceptance import real_docker
from acceptance.stack_stub import template_version
from test_ci_pull_request import mapping, steps
from ci_registry import EVERY, LABEL, OWN, OWNER, ROOT, RUNS, SERVICES, SHARED, TOKEN, Real, append, archiving_job, event, every_job, git, installs, permissions, pushing_job, registry, starts, template

__all__ = ["registry", "template"]  # ci_registry.py's fixtures
ARCHIVE, RELEASE, TAG = "claude-sandbox.tar.gz", "main", "archive"
HOSTS = "src/broker/broker.py"  # a file of the host's part, and of no image's


@pytest.fixture
def pushed(registry):
    """The repository with each image in the registry, shown to everybody."""
    for image in EVERY:
        registry.runs(image)
    registry.public(*EVERY)
    return registry


def archived(registry, **how):
    done = registry.archives(**how)
    assert not done.failed, f"CI-49: {done.said}"
    return done


def there(registry) -> bytes:
    """What whoever downloads the archive gets."""
    assert [(r["name"], r["tag_name"], r["draft"]) for r in registry.releases] == [(RELEASE, TAG, False)], f"CI-49: the releases are {registry.releases}"
    [release] = registry.releases
    assert [a["name"] for a in release["assets"]] == [ARCHIVE], f"CI-49: on the release are {release['assets']}"
    return (registry.here / "assets" / str(release["assets"][0]["id"])).read_bytes()


def unpacked(archive: bytes, commit: str) -> dict:
    """{path below the archive's one folder: (its member, what it holds)}."""
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
        found = {m.name: (m, tar.extractfile(m).read() if m.isfile() else b"") for m in tar}
    top = f"claude-sandbox-{commit}/"
    assert found and all(name.startswith(top) or name + "/" == top for name in found), f"CI-49: not all of it lies in {top}: {sorted(found)[:5]}"
    return {name.removeprefix(top): its for name, its in found.items()}


def of_main(registry) -> dict:
    """{image: the digest that its tag main names}, as docker says it."""
    said = {}
    for image in EVERY:
        done = subprocess.run([registry.bin / "docker", "buildx", "imagetools", "inspect", "--format", "{{json .Manifest}}", f"{OWNER}/{image}:main"], capture_output=True, text=True, check=True, env={"PATH": "/usr/bin:/bin", "HOME": str(registry.home)})
        said[image] = json.loads(done.stdout)["digest"]
    return said


# --- what it holds --------------------------------------------------------------------------------------------------------

def test_CI_49_the_archive_has_the_hosts_part_of_the_commit_and_each_images_digest(pushed):
    """CI-49: on the release `main`, made where there is none: one folder named by the commit, each file in it as the commit has it, with its mode; in images.json the digest that each image's tag main names, the web server's among them."""
    archived(pushed)
    files = unpacked(there(pushed), pushed.commit)
    assert json.loads(files.pop("images.json")[1]) == of_main(pushed), "CI-49: images.json"
    listed = {path: (mode, link) for mode, _, link, path in (re.fullmatch(r"(\d+) (\w+) (\d)\t(.*)", line).groups() for line in git(pushed.root, "ls-files", "-s").splitlines())}
    for name, (member, data) in files.items():
        assert name in listed, f"CI-49: {name} is no file of the commit's"
        assert data == (b"" if member.issym() else (pushed.root / name).read_bytes()) and member.issym() == (listed[name][0] == "120000"), f"CI-49: {name}"
        assert member.issym() or bool(member.mode & 0o111) == (listed[name][0] == "100755"), f"CI-49: {name}'s mode is {member.mode:o}"


def test_CI_49_it_has_what_the_host_needs_and_nothing_else_of_the_sandbox(pushed):
    """CI-49 (REQUIREMENTS.md, "Installation and running"): the installers, run.sh with its driver, the broker with root's program and the template, the manifests of the drivers, the services and the plugins, and the Python environment's lock; no plugin's or agent's code, no service, no page, no recipe of an
    image, no test and no document."""
    archived(pushed)
    files = set(unpacked(there(pushed), pushed.commit))
    code = {p.relative_to(pushed.root).as_posix() for p in pushed.root.rglob("*") if p.is_file() and ".git" not in p.relative_to(pushed.root).parts}
    wanted = {"install-host.sh", "install.sh", "run.sh", "drivers/cli/run.sh", "drivers/cli/main.py", "src/broker/broker.py", "src/broker/stack.py", "src/broker/compose.yml", "pyproject.toml", "uv.lock"}
    wanted |= {p for p in code if re.fullmatch(r"drivers/[^/]+/driver\.json|plugins/[^/]+/plugin\.json|src/services/[^/]+/service\.json", p)}
    assert wanted <= files, f"CI-49: it lacks {sorted(wanted - files)}"
    others = [p for p in files if re.match(r"(plugins|agents|drivers/(?!cli/)[^/]+)/.*(?<!plugin\.json)(?<!driver\.json)(?<!setup\.sh)$|web/|lab/|research/|\.github/|spec/", p) or re.search(r"(^|/)(tests|spec)/|README\.md$|Dockerfile$", p)]
    assert not others, f"CI-49: it has {sorted(others)[:10]}"


DIGESTS = {image: "sha256:" + f"{n}{n}" * 32 for n, image in enumerate(EVERY, 1)}


def made(root, folder, digests=DIGESTS) -> bytes:
    """What `archive.py make` makes of the commit that `root` is checked out at."""
    file = folder / "made.tar.gz"
    done = subprocess.run([sys.executable, "-I", root / ".github/archive.py", "make", file, json.dumps(digests)], capture_output=True, text=True)
    assert done.returncode == 0, f"CI-49: {done.stderr}"
    return file.read_bytes()


def test_CI_49_make_makes_the_archive_that_is_published_and_list_names_the_files_in_it(pushed, tmp_path):
    """CI-49: `archive.py make FILE DIGESTS`, by which the tests of the stack get theirs, makes the same archive as `publish` puts on the release, and the same again; `archive.py list` names what is in it but images.json."""
    archived(pushed)
    one = made(pushed.root, tmp_path, of_main(pushed))
    assert unpacked(one, pushed.commit).keys() == unpacked(there(pushed), pushed.commit).keys() and one == there(pushed) == made(pushed.root, tmp_path, of_main(pushed)), "CI-49"
    listed = subprocess.run([sys.executable, "-I", ".github/archive.py", "list"], cwd=pushed.root, capture_output=True, text=True, check=True).stdout.splitlines()
    assert sorted([*listed, "images.json"]) == sorted(unpacked(one, pushed.commit)), "CI-49"


def test_CI_49_what_the_hosts_part_newly_needs_comes_into_it(registry, tmp_path):
    """CI-49: a module that a program of the host's part imports, one that this one imports, a script that an installer runs and a new driver's manifest are in the archive of the commit that brings them, with no change of CI; a module that nobody of the host's part imports is not."""
    def change(root):
        (root / "src/common/host/of_new.py").write_text("from common.host import beneath_new  # noqa: F401\n")
        (root / "src/common/host/beneath_new.py").write_text("")
        (root / "src/common/host/of_nobody.py").write_text("")
        (root / "src/broker/new.sh").write_text("#!/bin/sh\n")
        (root / "drivers/brand-new").mkdir()
        (root / "drivers/brand-new/driver.json").write_text("{}")
        broker, installer = root / "src/broker/broker.py", root / "install-host.sh"
        broker.write_text(broker.read_text() + "\n\ndef _new():\n    from common.host import of_new  # noqa: F401\n")
        installer.write_text(installer.read_text() + '\nsh "$here/src/broker/new.sh"\n')
    files = unpacked(made(registry.root, tmp_path), registry.commit)
    new = {"src/common/host/of_new.py", "src/common/host/beneath_new.py", "src/broker/new.sh", "drivers/brand-new/driver.json"}
    assert not new & set(files)
    commit = registry.push(change)
    assert set(unpacked(made(registry.root, tmp_path), commit)) - set(files) == new, "CI-49"


@pytest.fixture
def host_of_it(host, registry, tmp_path):
    """A host of stand-ins with nothing of the sandbox's but the folder that the archive of this repository unpacks to: `.root_`, with the Python environment that install.sh would make (.venv)."""
    folder = tmp_path / "downloaded"
    folder.mkdir()
    with tarfile.open(fileobj=io.BytesIO(made(registry.root, tmp_path))) as tar:
        tar.extractall(folder, filter="data")
    [host.root_] = folder.iterdir()
    (host.root_ / ".venv").symlink_to(ROOT / ".venv")
    return host


def test_CI_49_the_installers_and_run_sh_run_out_of_it_alone(host_of_it):
    """CI-49: with nothing of the repository's beside it: install-host.sh, as root, writes the compose file's template out; install.sh then builds no image and hands `stack.up` the digest of each that images.json has; run.sh says how it is used. None misses a file."""
    host = host_of_it
    host.root()
    first = host.install_host("--network-range", "10.231.0.0/16", root=host.root_)  # one that the machine this runs on is not in
    assert first.returncode == 0 and (host.compose / "compose.yml").is_file(), f"CI-49: {first.stdout[-1500:]}{first.stderr[-2500:]}"
    host.session()
    host.stack.template = template_version(host.root_) or 1
    second = host.install(root=host.root_, env={})
    assert second.returncode == 0, f"CI-49: {second.stdout[-1500:]}{second.stderr[-2500:]}"
    [asked] = [a for a in host.stack.asked if a["op"] == "stack.up"]
    assert asked["args"].get("images") == DIGESTS and not host.stack.built, f"CI-49: {asked['args'].get('images')}, built: {host.stack.built}"
    used = subprocess.run([host.root_ / "run.sh", "--help"], cwd="/", capture_output=True, text=True, env={"PATH": os.environ["PATH"], "HOME": str(host.home)})
    assert used.returncode == 0 and "run.sh --import FILE" in used.stdout + used.stderr, f"CI-49: {used.stdout[-500:]}{used.stderr[-1500:]}"
    for done in (first, second, used):
        assert not re.search(r"No such file or directory|ModuleNotFoundError|Traceback", done.stdout + done.stderr), f"CI-49: {done.stdout[-1500:]}{done.stderr[-2500:]}"


@pytest.mark.parametrize("program", ["src/broker/broker.py", "src/broker/stack.py"])
def test_CI_49_roots_programs_find_all_they_import_in_it(host_of_it, program):
    """CI-49: each module that the broker and root's program import, wherever in their code, and that is the sandbox's own, is one of the archive's: loaded there with nothing of the repository's on the path."""
    script = """if True:
        import ast, importlib, sys
        from pathlib import Path
        root, program = Path(sys.argv[1]), Path(sys.argv[2])
        sys.path[:0] = [str(root / "src"), str(program.parent)]
        ours = {p.stem for p in program.parent.glob("*.py")} | {p.name for p in (root / "src").iterdir()}
        wanted = {n.module for n in ast.walk(ast.parse(program.read_text())) if isinstance(n, ast.ImportFrom) and n.module and not n.level} | {a.name for n in ast.walk(ast.parse(program.read_text())) if isinstance(n, ast.Import) for a in n.names}
        for name in sorted(w for w in wanted if w.split(".")[0] in ours) + [program.stem]:
            its = importlib.import_module(name)
            assert Path(its.__file__ or root).resolve().is_relative_to(root.resolve()), its
    """
    done = subprocess.run([sys.executable, "-I", "-c", script, host_of_it.root_, host_of_it.root_ / program], cwd="/", capture_output=True, text=True)
    assert done.returncode == 0, f"CI-49: {done.stderr[-2000:]}"


# --- when it is made ------------------------------------------------------------------------------------------------------

def test_CI_49_it_is_put_in_place_of_the_one_there_where_an_image_has_moved(pushed):
    """CI-49, WEB-335: a push that changes one image alone: the new archive is there under the same name, and no other; of the images that this push left where they were it has the digests of before."""
    archived(pushed)
    first, before = pushed.commit, json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1])
    second = pushed.push(append(OWN[RUNS]))
    pushed.runs(RUNS)
    archived(pushed)
    now = json.loads(unpacked(there(pushed), second)["images.json"][1])
    assert second != first and {image for image in EVERY if now[image] != before[image]} == {RUNS} and now == of_main(pushed), f"CI-49: {before} {now}"


def test_CI_49_it_is_put_in_place_where_a_file_of_the_hosts_part_has_changed(pushed):
    """CI-49: no image is another."""
    archived(pushed)
    before = json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1])
    commit = pushed.push(append(HOSTS))
    archived(pushed)
    files = unpacked(there(pushed), commit)
    assert files[HOSTS][1].endswith(b"# a change\n") and json.loads(files["images.json"][1]) == before, "CI-49"


def test_CI_49_CI_47_the_weekly_build_brings_it_the_new_digests(pushed):
    """CI-49: the weekly build has moved a tag `main`; the host's part is that of the same commit."""
    archived(pushed)
    before = json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1])
    pushed.holds(versions={"libc6": "2.0-1"})
    pushed.runs(SERVICES, weekly=True)
    archived(pushed, weekly=True)
    now = json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1])
    assert {image for image in EVERY if now[image] != before[image]} == {SERVICES} and now == of_main(pushed), f"CI-49: {before} {now}"


def test_CI_49_it_is_left_where_neither_has_changed(pushed):
    """CI-49: a push that changes a document alone: what is on the release stays, the folder's name among it."""
    archived(pushed)
    first, was = pushed.commit, pushed.releases
    pushed.push(append("README.md"))
    archived(pushed)
    assert pushed.releases == was and unpacked(there(pushed), first), "CI-49"


def test_CI_56_CI_33_an_older_commit_puts_none_in_place_of_a_newer_ones(pushed):
    """CI-56, CI-33: the branch has moved on as the run gets to it: the archive, maybe the newer commit's already, stays."""
    archived(pushed)
    was = there(pushed)
    pushed.push(append(HOSTS))
    pushed.head_is("f" * 40)
    archived(pushed)
    assert there(pushed) == was


def test_CI_49_CI_47_it_is_made_once_the_images_are_through_and_not_where_they_did_not_run():
    """CI-49, CI-46: after the job that pushes the images: also where one of the images failed, since another's tag may have moved (whether each then fits the host's part the job looks at itself); not where that job was not run, for a unit test that failed in the weekly run (CI-47) or an event that pushes nothing; and not in a cancelled run."""
    job, images = archiving_job(), pushing_job().key
    assert images in job.needs, f"CI-49: it does not wait for the images: {job.needs}"
    for result, wanted in (("success", True), ("failure", True), ("skipped", False)):
        assert starts(job=job, results={images: result}) is wanted is starts(event("schedule"), job=job, results={images: result}), f"CI-49, CI-47: where the images' job ended as {result}"
    assert not starts(job=job, cancelled=True), "CI-19"


NOT_PUSHED = {"its build failed": "docker build .*{}:", "its push failed": "docker push .*{}:[0-9a-f]{{40}}$", "the move of its tag failed": "docker push .*{}:main$", "it holds what may not be passed on": None}


@pytest.mark.parametrize("why", NOT_PUSHED)
def test_CI_56_CI_46_no_archive_where_an_image_that_has_changed_was_not_pushed(pushed, why):
    """CI-56, CI-46, CI-43: a push changes the host's part and what three images are built from, and one of them does not get into the registry, or its tag main not to it: the archive of before stays, whole, with the images it was made with, and the job says for which image; its own check passes, that image's has
    failed. The next push, though it changes neither, brings that image, and with it the archive of both."""
    archived(pushed)
    was, first = there(pushed), pushed.commit
    pushed.push(lambda root: (append(SHARED)(root), append(HOSTS)(root)))
    if NOT_PUSHED[why]:
        pushed.fails([NOT_PUSHED[why].format(RUNS), "it went wrong"])
    failed = []
    for image in EVERY:
        pushed.holds(**({"npm": ["@anthropic-ai/claude-code"]} if image == RUNS and not NOT_PUSHED[why] else {}))
        failed += [image] * pushed.run(image).failed
    assert failed == [RUNS], f"the check itself: {failed}"
    done = archived(pushed)
    assert there(pushed) == was and unpacked(was, first) and RUNS in done.said, f"CI-56: {done.said}"
    pushed.fails()
    pushed.holds()
    commit = pushed.push(append("README.md"))
    for image in EVERY:
        pushed.runs(image)
    archived(pushed)
    files = unpacked(there(pushed), commit)
    assert files[HOSTS][1].endswith(b"# a change\n") and json.loads(files["images.json"][1]) == of_main(pushed), "CI-49: the next push"


def test_CI_56_CI_42_no_archive_where_nobody_can_say_what_an_image_was_built_from(pushed):
    """CI-56, CI-42: the image that a tag main names has no label to compare by, and was not pushed anew: the archive stays."""
    archived(pushed)
    was = there(pushed)
    pushed.push(append(HOSTS))
    images = pushed.images
    images[f"{OWNER}/{RUNS}:main"]["config"]["Labels"] = {}
    pushed.images = images
    done = archived(pushed)
    assert there(pushed) == was and RUNS in done.said, f"CI-56: {done.said}"


def test_CI_56_CI_49_CI_48_a_weekly_build_that_fails_with_its_inputs_unchanged_holds_no_archive_back(pushed):
    """CI-56, CI-49, CI-48: nothing that an image is built from has changed: the one whose weekly build fails fits as before, and the archive has its old digest beside the new ones of the others."""
    archived(pushed)
    before = of_main(pushed)
    pushed.holds(versions={"libc6": "2.0-1"})
    pushed.fails([f"docker build .*{RUNS}:", "it went wrong"])
    assert [image for image in EVERY if pushed.run(image, weekly=True).failed] == [RUNS]
    pushed.fails()
    archived(pushed, weekly=True)
    now = json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1])
    assert now == of_main(pushed) and [image for image in EVERY if now[image] == before[image]] == [RUNS], f"CI-49: {before} {now}"


# --- what goes wrong (CI-50) ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("private", [RUNS, "claude-sandbox-web-server"])
def test_CI_50_an_image_that_nobody_may_fetch_without_a_login_fails_the_check_and_the_archive_stays(pushed, private):
    """CI-50: one package is private, as each is until its owner makes it public: the check fails, naming it; the archive is that of before."""
    archived(pushed)
    was, releases = there(pushed), pushed.releases
    pushed.push(append(HOSTS))
    pushed.public(*[image for image in EVERY if image != private])
    done = pushed.archives()
    assert done.failed and private in done.said and "Traceback" not in done.said, f"CI-50: {done.said}"
    assert there(pushed) == was and pushed.releases == releases, "CI-50: the archive that was there"


@pytest.mark.parametrize("fault", ["^docker buildx imagetools inspect .*:main$", "^docker buildx imagetools inspect .*@sha256:", "^gh release upload", "^gh api .*releases/assets/102 .*PATCH .*name=claude-sandbox.tar.gz$", "^gh api .*releases.per_page"],
                         ids=["the tag's digest", "the image by its digest", "the upload", "the name it gets", "the question what is there"])
def test_CI_50_what_fails_fails_the_check_and_leaves_the_archive_that_is_there(pushed, fault):
    """CI-50: whoever downloads the archive then gets that of before; the next run that goes through puts the new one there, and nothing of the attempt stays."""
    archived(pushed)
    was = there(pushed)
    commit = pushed.push(append(HOSTS))
    pushed.fails([fault, "it went wrong"])
    done = pushed.archives()
    assert done.failed and "Traceback" not in done.said, f"CI-50: the check passed, or says nothing: {done.said}"
    [release] = pushed.releases
    [asset] = [a for a in release["assets"] if a["name"] == ARCHIVE] or [None]
    assert asset and (pushed.here / "assets" / str(asset["id"])).read_bytes() == was, f"CI-50: the archive that was there: {release['assets']}"
    pushed.fails()
    archived(pushed)
    assert unpacked(there(pushed), commit)[HOSTS][1].endswith(b"# a change\n"), "CI-49: the next run"


@pytest.mark.parametrize("cut", ["before its file was up", "with its file whole"])
def test_CI_49_a_draft_that_a_cancelled_first_run_left_is_no_release_that_anybody_can_download(pushed, cut):
    """CI-49, CI-50: `gh release create` makes a draft, uploads its file and publishes it last; the first run was cancelled in between. Though nothing has changed since, the next run leaves one release, published, with the archive."""
    archived(pushed)
    [release] = pushed.releases
    pushed.releases = [{**release, "draft": True, "assets": release["assets"] if cut == "with its file whole" else []}]
    archived(pushed)
    assert json.loads(unpacked(there(pushed), pushed.commit)["images.json"][1]) == of_main(pushed), "CI-49"


def test_CI_49_CI_50_a_draft_beside_the_release_leaves_the_release_as_it_is(pushed):
    """CI-49, CI-50: GitHub lists a draft with the same tag first: the archive that whoever downloads it gets is replaced all the same, and the draft is gone."""
    archived(pushed)
    pushed.releases = [{**pushed.releases[0], "id": 8, "draft": True, "assets": []}, *pushed.releases]
    commit = pushed.push(append(HOSTS))
    archived(pushed)
    assert unpacked(there(pushed), commit)[HOSTS][1].endswith(b"# a change\n") and pushed.releases[0]["id"] == 7, "CI-49"


def test_CI_49_CI_50_a_damaged_archive_on_the_release_is_replaced(pushed):
    """CI-49, CI-50: from the middle of its largest file on, the archive's compressed bytes are none that can be unpacked: the next run puts a whole one in its place, though nothing has changed."""
    archived(pushed)
    whole = there(pushed)
    tar = gzip.decompress(whole)
    with tarfile.open(fileobj=io.BytesIO(tar)) as its:
        largest = max(its, key=lambda m: m.size)
    pack = zlib.compressobj(wbits=31)  # gzip's
    damaged = pack.compress(tar[:largest.offset_data + largest.size // 2]) + pack.flush(zlib.Z_FULL_FLUSH) + b"\xff" * 64  # no block of deflate's begins so
    with pytest.raises(zlib.error):
        gzip.decompress(damaged)
    [asset] = pushed.releases[0]["assets"]
    (pushed.here / "assets" / str(asset["id"])).write_bytes(damaged)
    archived(pushed)
    assert there(pushed) == whole, "CI-49"


# --- what the job may (CI-51) ---------------------------------------------------------------------------------------------

def test_CI_51_that_job_alone_may_write_the_repositorys_contents_and_has_the_runs_token_alone(pushed):
    """CI-51: no other job but the auto-merge's; no secret; the token in no command line and not with docker; the checkout leaves none behind; it asks GitHub to change nothing but that release."""
    writes = [(name, key) for name, key, lines in every_job() if isinstance(p := permissions(lines), dict) and p.get("contents") == "write" and not name.startswith("auto-merge")]
    job = archiving_job()
    assert writes == [("tests.yml", job.key)] and permissions(job.lines) == {"contents": "write"}, f"CI-51: {writes}, {permissions(job.lines)}"
    assert "environment" not in job.keys and not re.search(r"\bsecrets\b", "\n".join(job.lines)), "CI-51: the job is handed a secret"
    for step in steps("\n".join(job.lines)):
        assert "uses" not in mapping(step) or re.search(r"persist-credentials:\s*false\b", "\n".join(step)), "CI-51: the checkout leaves the token behind"
    archived(pushed)
    pushed.push(append(HOSTS))
    calls = archived(pushed).calls
    assert calls and not [c["argv"] for c in calls if TOKEN in " ".join(c["argv"])], "CI-51"
    assert not [c["argv"] for c in calls if c["tool"] == "docker" and (TOKEN in json.dumps(c["env"]) or c["signed_in"])], "CI-50, CI-51: docker has the token"
    changing = [c["argv"] for c in calls if c["tool"] == "gh" and ("--method" in c["argv"] or c["argv"][0] != "api")]
    others = [argv for argv in changing if not (argv[:3] == ["release", "upload", TAG] or argv[0] == "api" and re.fullmatch(r"repos/An-Owner/r/releases/assets/\d+", argv[1]))]
    assert changing and not others, f"CI-51: it changes {others}"


def test_CI_51_it_runs_no_code_of_a_plugin_an_agent_or_a_test(pushed):
    """CI-51: every plugin's, agent's and test's code there is broken, and would say so were it run or imported: the archive is made all the same; its job installs no environment and starts no test."""
    def broken(root):
        for file in [*root.glob("plugins/*/*.py"), *root.glob("agents/*/*.py"), root / "conftest.py"]:
            file.write_text("raise SystemExit('it was run')\n")
    commit = pushed.push(broken)
    for image in EVERY:
        pushed.runs(image)
    assert "it was run" not in archived(pushed).said and unpacked(there(pushed), commit)
    text = "\n".join(line.partition(" # ")[0] for line in archiving_job().lines)
    assert not re.search(r"\buv\b|pytest|npm|install\.sh", text), "CI-51"


# --- a real registry ------------------------------------------------------------------------------------------------------

def test_CI_49_CI_50_a_real_registry_gives_the_digests_by_which_docker_pulls(tmp_path, template):
    """CI-49, CI-50, STK-05: four images of the test's own in a registry that anybody may read: each digest in images.json is one by which docker pulls that very image."""
    real_docker.needed()
    registry = Real(tmp_path, template, to_everybody=True)
    try:
        for image in EVERY:
            real_docker.docker("build", "--quiet", "--provenance=false", "--tag", f"{registry.at}/an-owner/{image}:main", "-", input=f"FROM scratch\nLABEL of={image} {LABEL}={installs(registry.root, image)['labels'][LABEL]}\n")
            real_docker.docker("push", "--quiet", f"{registry.at}/an-owner/{image}:main")
        archived(registry)
        digests = json.loads(unpacked(there(registry), registry.commit)["images.json"][1])
        assert digests == {image: registry.tags(image)["main"] for image in EVERY}, f"CI-49: {digests}"
        for image, digest in digests.items():
            ref = f"{registry.at}/an-owner/{image}@{digest}"
            real_docker.docker("pull", "--quiet", ref)
            assert real_docker.docker("image", "inspect", "--format", '{{index .Config.Labels "of"}}', ref).strip() == image, "CI-50"
    finally:
        registry.close()
