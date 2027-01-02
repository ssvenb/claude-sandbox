# Requirements of `plugins/git-workspace`

What the git-workspace plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## The clone

- **GW-02** When a run of a project with a repository starts and `/workspace` holds no finished clone of it, the plugin shall clone it there by a start command that stops the run if it fails (SBX-76); else, as in a resumed run (MIR-01), it shall leave `/workspace` as it is.
- **GW-05** When it has cloned, the plugin shall check out the run's branch, `RUN_BRANCH`, as origin has it, where origin has a branch of that name.
- **GW-09** When it has cloned and origin has no branch of that name, the plugin shall cut it from origin's branch `TARGET_BRANCH`.
- **GW-42** If the run's branch is origin's default branch, then the start command shall stop the run, naming the branch: no agent works on a repository's default branch.
- **SET-22** The agent's commits shall have as their author the project group's settings `userName` and `userEmail`, or, for one that is unset, the prefix of the run's own branch (SET-78) and `<prefix>@sandbox.local`.
- **GW-08** The plugin's briefing shall name the branch that the run works on and the target branch that its work lands on.

## The branch guard

A guardrail and no defence (SEC-03): `git push --no-verify` skips it.

- **GW-10** While the project group's setting `branchGuard` is on, as it is by default, a git `pre-push` hook in the agent's container shall reject a push of any ref but the run's branch, naming that branch.
- **GW-12** Where the container has `PUSH_PATHS` or `PUSH_DENIED_PATHS`, glob patterns in which `*` stays within a directory and `**` does not, the guard shall reject a push that changes a path that matches none of the first or one of the second, naming each such path.
- **GW-14** A push shall count as changing each path that its commits which no branch of origin has yet add, edit, delete or rename, and of a merge commit only the paths that differ from git's own merge of its parents.
- **GW-23** The repository's own git hooks shall run as they do without the guard, its `pre-push` hook once the guard's checks have passed.

## Changed files

- **WEB-126** While a run's agent container runs, the plugin's part of the pages shall list the files that the run changed since its branch left the target branch, uncommitted and untracked ones too, each with its diff, as git gives them when it is run in that container.
