# Security requirements of `.github`

What `.github`, the repository's CI/CD, shall do for security. What holds of more than one component is in [the root's](../../spec/SECURITY.md).

## Tests in CI

What a pull request that CI merges by itself (CI-24) brings in is plugin code, which runs with a run's authentications (SEC-28),
and the web pages' code with the npm packages it names, which runs in the user's browser with all that the web UI may do, and
the requirements, the security requirements among them, of both, with no person having approved it: the reviewer app's approval is enough. The user decided so.
Any other change is a person's to approve: where `main` requires review from code owners (a setting the
repository's owner makes on GitHub by hand), GitHub merges a pull request that changes a file outside
`plugins/` and `web/` only once the person CI-31 has the repository name has approved it.

- **CI-28** CI shall count a review as the approval CI-24 needs only where it approves the pull request's current head commit, was given after the pull request's base branch was last changed (to another branch), is its author's latest review that approves or requests changes, has not been dismissed, and is by the GitHub App `agent-sandbox-reviewer-app` or by a person with write access to the repository: the repository is public, and anyone can submit an approving review.
- **CI-29** If a pull request's head branch is in another repository (a fork), then CI shall not merge it by CI-24, whoever approved it.
- **CI-30** CI shall take the auto-merge's code and the rule it applies from the default branch, never from the pull request, and shall run nothing the pull request contains in a run that holds a token that can merge.
- **CI-31** The repository shall name in its `CODEOWNERS` file one person with write access to the repository as the code owner of every file outside `plugins/` and `web/`, that `CODEOWNERS` file included, and no code owner of any file under these two, their `spec/` folders among them.
- **CI-38** CI shall give the permission to write packages to no job but those that push an image (CI-32, CI-46, CI-47) and the one that makes a release (CI-49), in a run started by a push to the repository's default branch or by the weekly build of its head, and such a job shall sign in to the registry with the run's own `GITHUB_TOKEN` and be handed no other secret, so that no run of a pull request, a fork's included, can push an image.
- **CI-51** CI shall give the permission to write the repository's contents, beside the auto-merge's (CI-24), to no job but the one that makes a release (CI-49), in a run as CI-38 names it; that job shall be handed no other secret than the run's own `GITHUB_TOKEN`, build no image, run no code of a plugin, an agent or a test, and change nothing but that release, its tag, and the images' tags `X.Y.Z` and `X.Y`.
- **CI-39** CI shall hand the build of an image it pushes (CI-32, CI-46) no token or other secret, and no such image shall hold one in any layer, environment variable or label, whether the registry shows it to everybody or to the repository's owner alone.
