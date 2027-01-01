# Requirements of `plugins/git-workspace`

What `plugins/git-workspace` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Configuration

### Project file

- **CFG-16** Where a project names a repo and the git-workspace plugin is switched on for it (GW-01), the git-workspace plugin shall clone it in the container with the project's credentials (the git credentials that a forge's plugin sets up, or none for a public repo).

## Settings

### Target branch

- **SET-16** Where the run's target branch is its role's `targetBranch` (SET-13), contains `{branch}` (e.g. `integration/{branch}`) and the git-workspace plugin runs, the git-workspace plugin shall replace each `{branch}` by the run's own branch in the container, where `TARGET_BRANCH` shall then be the expanded name.
- **SET-38** Where the run's target branch is its role's `targetBranch` (SET-13) and contains `{branch}`, the git-workspace plugin shall not require origin to have that branch when the run starts.

### Plugin settings

- **SET-20** When the git-workspace plugin cuts the run's branch because origin has no branch of that name (GW-20), the git-workspace plugin shall cut it from the base branch the run is given where one is (GW-40); else from the project's `.plugins["git-workspace"].baseBranch` where set; else from the run's target branch where it is one the run is given (SET-76), or its role's `targetBranch` (SET-13) containing no `{branch}`; else from the repo's own default branch via `origin/HEAD`.
- **SET-21** While `.plugins["git-workspace"].branchGuard` (a project group's; default `true`) is on, the git-workspace plugin shall let the agent's git push only its own branch, through a `pre-push` hook for every agent.
- **SET-39** While the branch guard is on, `git push --no-verify` shall skip it.
- **SET-22** The git-workspace plugin shall commit with `.plugins["git-workspace"].userName` and `.userEmail` (a project group's); where they are unset, with the group's `branchPrefix` (`BRANCH_PREFIX`, SET-23) and `<prefix>@sandbox.local` where that is set, else with the agent manifest's identity.

## Plugins

### git-workspace

- **GW-01** The git-workspace plugin shall be available for any agent, off by default, and switched on per project (`.plugins["git-workspace"].enabled` in the project's file).
- **GW-02** Where the project has a repo, the git-workspace plugin shall clone it into `/workspace` with whatever credentials the run has.
- **GW-03** Where the project has no repo, the git-workspace plugin shall put the empty repo the sandbox started in `/workspace` on the run's branch (`RUN_BRANCH`, SET-80), unless that repo has commits already (a resumed run's).
- **GW-04** The git-workspace plugin shall take the run's branch from the sandbox's `RUN_BRANCH` (SET-80) and work out no branch name of its own.
- **GW-05** Where the project has a repo and origin has a branch of the run's branch's name other than its default branch (GW-42; `RUN_BRANCH`: one `run.sh --branch` names, e.g. a pull request's, or a resumed run's own branch it pushed before), the git-workspace plugin shall check out origin's branch of that name and work on it, whether the run is new or resumed.
- **GW-11** The branch guard shall take the run's branch (`RUN_BRANCH`), whether `run.sh --branch` named it or the sandbox did (SET-80), as the run's branch (GW-10) and let the agent push it, as far as its push paths and denied push paths allow (GW-12, GW-16).
- **GW-06** The git-workspace plugin shall set the agent's commit identity to the project group's `userName` and `userEmail`, and where one is unset, to the group's `branchPrefix` (`BRANCH_PREFIX`, SET-23) and `<branchPrefix>@sandbox.local` where the group sets a `branchPrefix`, else to the agent's own name and email.
- **GW-07** When a run of a project with a repo is resumed and origin has a branch of the run's branch's name (`RUN_BRANCH`) other than its default branch (GW-42), the git-workspace plugin shall check that branch out and brief the agent that it resumes the run on it, naming the branch's open pull request where it has one.
- **GW-20** Where the project has a repo and origin has no branch of the run's branch's name (`RUN_BRANCH`: a new run's own branch, a resumed run's that never pushed, or one `run.sh --branch` names that origin does not have), the git-workspace plugin shall cut a branch of that name afresh (GW-09, GW-21, GW-40).
- **GW-42** If the project has a repo and the run's branch (`RUN_BRANCH`) is origin's default branch, then the git-workspace plugin shall stop the run, new or resumed, of whatever role, with an error message naming the branch and saying that no session works on the repo's default branch, before the agent starts.
- **GW-08** The git-workspace plugin shall brief the agent on where the clone is, on which branch, and where its work lands (the core's `TARGET_BRANCH`: the target branch the run is given, SET-76, or a role's `targetBranch` for the project's group), and nothing of what to do with it (commit, push, open a pull request are the role's briefing's to say, as `examples/roles/coder.json` does).
- **GW-09** Where neither the run is given a base branch of its own nor the project sets `baseBranch`, the git-workspace plugin shall cut the run's own branch from origin's branch of the run's target branch (SET-13), or, where that names `{branch}` (SET-16), from the repo's default branch.
- **GW-21** Where the project sets `baseBranch` and the run is given no base branch of its own, the git-workspace plugin shall cut the run's own branch from origin's branch of that name.
- **GW-40** Where a run is given a base branch (`run.sh --base <branch>`), the git-workspace plugin shall cut the run's own branch from origin's branch of that name, in place of the project's `baseBranch` or the target branch (GW-09, GW-21).
- **GW-22** If the branch a run's own branch is to be cut from (GW-09, GW-21, GW-40) is not on origin, then the git-workspace plugin shall stop the run with an error message naming that branch.
- **GW-10** Where `branchGuard` is on (default on), the git-workspace plugin shall install a git `pre-push` hook that, for every agent, rejects a push of any ref but the run's branch, naming the run's branch.
- **GW-23** Where the branch guard is on, its hooks shall run the repository's own hook of the same name (its `core.hooksPath`'s, else `.git/hooks`'), where it has one, once their own checks pass.
- **GW-12** Where the branch guard is on and the run has push paths (`PUSH_PATHS`, glob patterns in which `*` matches within a directory and `**` any number of directories, none among them, so that `**/spec/SECURITY.md` matches the root's and every component's), the branch guard's `pre-push` hook shall reject a push that changes a path matching none of the patterns.
- **GW-13** The branch guard shall count as changed every path a push adds, edits or deletes, and both the old and the new path of a rename.
- **GW-14** For a branch the remote has, the branch guard shall count a path as changed by a push only where it changed both against what the remote branch has and against each merge base the pushed commit has with the branch it was cut from, with origin's branch of the run's target branch (`TARGET_BRANCH`, SET-13, SET-16) where that is set and the clone has it, and with origin's default branch, so that neither changes a rebase onto or merge of any of these branches brings in nor changes of commits the target branch already has count, even where the branch it was cut from lags behind origin's default branch; where the pushed commit has none of these merge bases, it shall take the changes against what the remote branch has alone; for a branch the remote does not have, it shall do the same with, in place of what the remote branch has, the nearest commit, from the pushed commit back along first parents, that one of origin's branches has as the clone last fetched them (one since deleted on origin included), so that commits others pushed to the branch before origin deleted it do not count, and, where there is no such commit, take the changes against those merge bases alone; and where there is neither, it shall count every path of the pushed commit as changed; where `TARGET_BRANCH` is set, it shall fetch that branch from origin itself before it compares, so that the agent need not run `git fetch` first, and, if that fetch fails, go on with that branch as the clone last fetched it, or, where the clone has none, without it, and not reject the push for the failed fetch.
- **GW-41** For a branch the remote has, the branch guard shall not count a path as changed by a push where git's automatic three-way merge of what the remote branch has with the branch it was cut from, with origin's branch of the run's target branch (`TARGET_BRANCH`), fetched as GW-14 says, where that is set and the clone has it, or with origin's default branch, merges that path without a conflict and the pushed commit's content for it (or its absence) equals that merge's, so that bringing the branch up to date by a merge or a rebase passes the path check for every file git merges by itself; a path that conflicts in that merge shall count as changed as GW-13 and GW-14 say.
- **GW-15** When the branch guard rejects a push for its paths, it shall name every changed path outside the patterns.
- **GW-16** Where the branch guard is on and the run has denied push paths (`PUSH_DENIED_PATHS`, glob patterns as GW-12's), the branch guard's `pre-push` hook shall reject a push that changes a path matching any of them, whether or not the path matches a push path.
- **GW-17** When the branch guard rejects a push for its denied paths, it shall name every changed path that matches one of them.
- **WEB-126** While the git-workspace plugin is enabled and a run's container runs, the plugin's part of the web UI shall list the files the run changed since it left its base branch, committed or not, untracked files included.
