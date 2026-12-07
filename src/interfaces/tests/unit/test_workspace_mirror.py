"""The plugin interface's workspace_mirror: a run's /workspace on this machine, the core's, for any
plugin's host stage that asks for it, made once and removed with the run."""


def mirror(sb, **env):
    """A host stage that asks for the mirror twice (two plugins): the same one, mounted once."""
    return sb.staged('workspace_mirror\nfirst=$WORKSPACE_MIRROR\nworkspace_mirror\n[ "$first" = "$WORKSPACE_MIRROR" ]', **env)


def test_workspace_mirror_is_nothing_until_asked_for(sb):
    run = sb.staged('[ -z "$WORKSPACE_MIRROR" ]').ok()
    assert run.mounts == [] and not (sb.home / ".agent-workspaces").exists()


def test_workspace_mirror_mounts_a_fresh_dir_and_removes_it_after(sb):
    mirrors = sb.home / ".agent-workspaces"
    run = mirror(sb).ok()
    run_dir = mirrors / "project-20260102-abc123"
    assert run.mounts == [f"{run_dir}:/workspace"]
    assert not run_dir.exists()


def _undeletable_mirror(sb):
    """A run's mirror holding a file your rm cannot delete, as one a container's own user wrote."""
    run_dir = sb.home / ".agent-workspaces/project-20260102-abc123"
    (run_dir / "neo4j/data").mkdir(parents=True)
    (run_dir / "neo4j/data/store").write_text("x")
    (run_dir / "neo4j/data").chmod(0o555)
    return run_dir


def test_workspace_mirror_removes_what_its_containers_wrote_as_root(sb):
    run_dir = _undeletable_mirror(sb)
    # Stands in for root in the throwaway container, who may delete anything under the mount.
    docker = sb.docker(on_start=f'chmod -R u+w "{run_dir}" && find "{run_dir}" -mindepth 1 -delete\n',
                       images=[{"Id": "0123abcd0123", "RepoTags": ["claude-agent:claude-1"]},
                               {"Id": "4567cdef4567", "RepoTags": ["claude-agent:copilot-2"]}])
    run = mirror(sb, AGENT="claude", RESUME=1).ok()
    assert "Clearing" in run.out and "Permission denied" not in run.out + run.err
    assert not run_dir.exists()  # emptied for the run, then removed on exit
    # Any of the sandbox's images (each variant has a tag of its own), with nothing but the mirror.
    assert docker.calls("images")[0][-1] == "claude-agent"
    [create] = docker.created()[:1]
    assert create["HostConfig"]["Binds"] == [f"{run_dir}:/mirror:rw"] and create["HostConfig"]["NetworkMode"] == "none"
    assert create["Entrypoint"] == ["find"] and create["User"] == "0"
    assert (create["Image"], create["Cmd"]) == ("0123abcd0123", ["/mirror", "-mindepth", "1", "-delete"])


def test_workspace_mirror_says_how_to_remove_what_it_cannot(sb):
    run_dir = _undeletable_mirror(sb)
    sb.stub("docker", "exit 1")
    run = mirror(sb, RESUME=1).dies("has to be empty")
    assert f"sudo rm -rf '{run_dir}'" in run.err and "Permission denied" not in run.err
    (run_dir / "neo4j/data").chmod(0o755)


def test_workspace_mirror_names_a_url_repos_dir_after_the_repo(sb):
    for url in ("https://github.com/acme/widgets.git", "git@github.com:widgets.git"):
        run = mirror(sb, HOST_CWD="", REPO_URL=url).ok()
        assert run.mounts == [f"{sb.home}/.agent-workspaces/widgets-20260102-abc123:/workspace"]


def test_workspace_mirror_always_removes_the_mirror_on_exit(sb):
    """#86: no setting keeps it, so mirrors cannot pile up on this machine run after run."""
    mirrors = sb.home / ".agent-workspaces"
    run = mirror(sb).ok()
    assert "Removing" in run.out and not (mirrors / "project-20260102-abc123").exists()


def test_workspace_mirror_resume_reuses_and_empties_the_runs_dir(sb):
    old = sb.home / ".agent-workspaces/project-20251231-abc123"
    old.mkdir(parents=True)
    (old / "uncommitted.txt").write_text("x")
    (old / ".git").mkdir()
    (old / ".git/config").write_text("x")
    # What the container gets is looked at once the stage is done, before the exit hooks remove the mirror.
    run = sb.staged(f"workspace_mirror\nls -A {old} > {sb.tmp}/mounted", RESUME=1).ok()
    assert run.mounts == [f"{old}:/workspace"]
    assert "Clearing" in run.out
    assert (sb.tmp / "mounted").read_text() == ""  # emptied: git clone needs it so
    assert not old.exists()  # and removed on exit, as every run's



def test_workspace_mirror_mirrors_into_one_place_that_nothing_moves(sb):
    """Its directory is no setting, nor anything else: ~/.agent-workspaces, whatever your environment exports."""
    run = mirror(sb, AGENT_WORKSPACE_DIR=sb.tmp / "elsewhere", VS_CODE_DIR=sb.tmp / "elsewhere").ok()
    assert run.mounts == [f"{sb.home}/.agent-workspaces/project-20260102-abc123:/workspace"]
