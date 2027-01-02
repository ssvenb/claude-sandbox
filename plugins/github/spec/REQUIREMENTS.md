# Requirements of `plugins/github`

What the github plugin shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).
It has no credentials of its own: it takes tokens of the type `github-app` from whichever plugin mints them (PLG-33).

## In the agent's container

- **GH-02** A run's image shall have GitHub's CLI, `gh`.
- **GH-04** At each call, `gh` and git over `https` shall act on the run's repository with the token that `/run/credentials/github-token` holds at that moment, and without a login where there is no such file.
- **GH-07** Where there is `/run/credentials/github-token-all`, `gh` and git shall act with it on every repository but the run's own, on the host of the run's repository or, where the run has none, `github.com`.
- **GH-08** When `gh pr create` is called without `--base` on the run's repository, it shall take `TARGET_BRANCH` (CFG-04) as the base.

## The project's view

- **GH-12** The view of a project with a repository on GitHub shall list its open issues, its open pull requests and its 50 last merged ones, marked as done, each pull request with its CI status and, if it is from no fork, its branch; for any other project it shall list nothing.
- **GH-13** The view shall have the repository's branches, those with the latest commit first, up to 5,000, each with the time of that commit and the default one marked, and a note where there are more.
- **GH-14** A commit's CI status shall be `failing` when one of its checks or commit statuses failed, else `running` when one has not finished, else `passing`, and none where it has none; a workflow run that another event than `push` or `pull_request` started shall not count.
- **GH-18** The sources of pull requests and of CI shall be called every 10 s, those of issues and of branches every 60 s.
- **GH-19** An issue in the view shall offer **Resolve**, which starts a run with a first message that names the issue, in the role that `resolveRole`, a setting of this machine, names, or, where it names none, in one that the user picks.
- **GH-17** An open pull request in the view shall have the action `github.close`, for the user, which comments on it that it was closed from the sandbox, naming the run that worked on its branch where there is one, and closes it.
- **GH-25** If a request to GitHub has no token of the type `github-app` to go with, is refused or is not answered, then the source or the action that makes it shall fail with one line that says which, in GitHub's own words where it gave any.

### Rate limits

- **GH-42** When a source is called and GitHub answers its conditional requests with `304 Not Modified`, the source shall give its last answer again and ask nothing more, unless it last asked for everything 5 minutes ago or longer.
- **GH-45** If GitHub answers that a rate limit is exceeded, then the source shall send GitHub nothing until the time that the answer's `retry-after` or `x-ratelimit-reset` gives, or for 60 s where it gives none, and fail until then, naming that time.

## Actions for drivers

- **GH-27** When a driver asks for `forge.create-branch` with `{name}`, the plugin shall create that branch at the head of the repository's default branch and answer `{"created": true}`, or, where the repository has it already, leave it as it is and answer `{"created": false}`.
- **GH-28** When a driver asks for `forge.merge` with `{number, base}`, the plugin shall merge that pull request with a merge commit and answer `{"merge_commit"}`, if it is open, no draft, aimed at `base`, approved with no reviewer's last review requesting changes, and `passing` (GH-14) at the head commit that it merges.
- **GH-29** If that pull request is merged into `base` already, then the plugin shall answer its merge commit and change nothing.
- **GH-30** If that pull request fails one of the conditions of GH-28, and GH-29 does not apply, then the action shall fail, naming each that it fails, and merge nothing.

## Events

- **GH-34** The plugin shall give these events (POLL-40), each with the branch that it concerns; of pull requests only for those from the repository itself, none from a fork:

| Event | When | Fields |
|---|---|---|
| `github.pr.ci-passed`, `github.pr.ci-failed` | the CI status of an open pull request's head commit has become `passing` or `failing` | `number`, `url`, `head`, `status` |
| `github.pr.pushed` | an open pull request is new or has another head commit | `number`, `url`, `head` |
| `github.pr.ready`, `github.pr.draft` | an open pull request is new as, or has become, one ready for review or a draft | `number`, `url`, `head` |
| `github.pr.approved`, `github.pr.changes-requested`, `github.pr.commented` | an open pull request has a new review that does so | `number`, `url`, `head`, `reviewer` |
| `github.pr.merged` | a pull request was merged | `number`, `url`, `head` |
| `github.branch.ci-passed`, `github.branch.ci-failed` | the CI status of a branch's latest commit has become `passing` or `failing`, with a pull request or without | `url`, `head` |
