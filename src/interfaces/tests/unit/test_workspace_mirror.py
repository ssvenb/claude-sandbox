"""A run's workspace_mirror: its /workspace on this machine, a volume of the sandbox service's, for any plugin's host stage
that asks for it, made once and removed with the run; here through a host stage in this process and the service's daemon.
Which mirrors of other runs go: src/services' test_own.py."""
import json

VOLUME = "workspace/abc123:/workspace"


def askers(sb, ask=True):
    """Two plugins whose host stages ask for the mirror (or, `ask` false, for nothing), each saying what it got: the
    checkout's plugins, for this test (SEC-28)."""
    root = sb.tmp / "plugins"
    sb.roots(plugins_dir=root)
    for name in ("one", "two"):
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "plugin.json").write_text(json.dumps({}))
        got = "run.workspace_mirror()" if ask else "None"
        (root / name / "plugin.py").write_text(f"def register(api):\n    api.on_start(lambda run: print('mirror', {got}))\n")
    return root


def mirror(sb, during=None, **env):
    """A host stage that asks for the mirror twice (two plugins): the same one, mounted once."""
    askers(sb)
    run = sb.staged(during, plugins="one two", **env)
    if run.code == 0:
        said = [line for line in run.out.splitlines() if line.startswith("mirror ")]
        assert said == ["mirror workspace/abc123"] * 2, run.out  # by its name alone (MIR-08)
        assert [v for v in run.volumes if "/workspace" in v] == [VOLUME]
    return run


def test_workspace_mirror_is_nothing_until_asked_for(sb):
    askers(sb, ask=False)
    run = sb.staged(plugins="one two").ok()
    assert run.volumes == [] and not (sb.home / ".agent-workspaces").exists()


def test_workspace_mirror_mounts_a_fresh_dir_and_removes_it_after(sb):
    mirrors = sb.home / ".agent-workspaces"
    seen = []
    mirror(sb, lambda stage: seen.extend(p.name for p in mirrors.iterdir())).ok()
    assert seen == ["repo-20260102-abc123"] and list(mirrors.iterdir()) == []


def _undeletable_mirror(sb):
    """A run's mirror holding a file your rm cannot delete, as one a container's own user wrote."""
    run_dir = sb.home / ".agent-workspaces/repo-20260102-abc123"
    (run_dir / "neo4j/data").mkdir(parents=True)
    (run_dir / "neo4j/data/store").write_text("x")
    (run_dir / "neo4j/data").chmod(0o555)
    return run_dir


def test_workspace_mirror_removes_what_its_containers_wrote_as_root(sb):
    run_dir = _undeletable_mirror(sb)
    # Stands in for root in the throwaway container, who may delete anything under the mount.
    docker = sb.docker(on_detached=f'chmod -R u+w "{run_dir}" && find "{run_dir}" -mindepth 1 -delete\n',
                       images=[{"Id": f"{n}123abcd0123", "RepoTags": [f"claude-agent:{n}"], "Created": f"2026-01-0{n}T00:00:00Z",
                                "Config": {"Labels": {"claude-sandbox.inputs": "x"}}} for n in (1, 3, 2)])
    run = mirror(sb, AGENT="claude", RESUME=1).ok()
    assert "⚠️  workspace mirror: clearing" in run.err and "Permission denied" not in run.out + run.err
    assert not run_dir.exists()  # emptied for the run, then removed on exit
    # The newest of the images the sandbox's run built, with nothing but the mirror.
    [create] = docker.created()[:1]
    assert create["HostConfig"]["Binds"] == [f"{run_dir}:/volume:rw"] and create["HostConfig"]["NetworkMode"] == "none"
    assert create["Entrypoint"] == ["find"] and create["User"] == "0"
    assert (create["Image"], create["Cmd"]) == ("3123abcd0123", ["/volume", "-mindepth", "1", "-delete"])


def test_workspace_mirror_says_how_to_remove_what_it_cannot(sb):
    run_dir = _undeletable_mirror(sb)
    sb.stub("docker", "exit 1")
    run = mirror(sb, RESUME=1).dies("has to be empty")
    assert f"sudo rm -rf '{run_dir}'" in run.err and "Permission denied" not in run.err
    (run_dir / "neo4j/data").chmod(0o755)


def test_workspace_mirror_names_a_url_repos_dir_after_the_repo(sb):
    for url in ("https://github.com/acme/widgets.git", "git@github.com:widgets.git"):
        run = mirror(sb, REPO_URL=url).ok()
        assert f"/workspace is mirrored to {sb.home}/.agent-workspaces/widgets-20260102-abc123 on this machine" in run.out


def test_workspace_mirror_always_removes_the_mirror_on_exit(sb):
    """#86: no setting keeps it, so mirrors cannot pile up on this machine run after run."""
    mirrors = sb.home / ".agent-workspaces"
    run = mirror(sb).ok()
    assert "Removing" in run.out and not (mirrors / "repo-20260102-abc123").exists()


def test_workspace_mirror_resume_reuses_and_empties_the_runs_dir(sb):
    old = sb.home / ".agent-workspaces/project-20251231-abc123"
    old.mkdir(parents=True)
    (old / "uncommitted.txt").write_text("x")
    (old / ".git").mkdir()
    (old / ".git/config").write_text("x")
    # What the container gets is looked at once the stage is done, before the exit hooks remove the mirror.
    seen = []
    run = mirror(sb, lambda stage: seen.extend(old.iterdir()), RESUME=1).ok()
    assert f"⚠️  workspace mirror: clearing {old}" in run.err  # LOG-02: a warning, on stderr
    assert seen == []  # emptied: git clone needs it so
    assert not old.exists()  # and removed on exit, as every run's



def test_workspace_mirror_mirrors_into_one_place_that_nothing_moves(sb):
    """Its directory is no setting, nor anything else: ~/.agent-workspaces, whatever your environment exports."""
    run = mirror(sb, AGENT_WORKSPACE_DIR=sb.tmp / "elsewhere", VS_CODE_DIR=sb.tmp / "elsewhere").ok()
    assert f"{sb.home}/.agent-workspaces/repo-20260102-abc123 on this machine" in run.out and not (sb.tmp / "elsewhere").exists()
