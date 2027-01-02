# Security requirements of `.github`

What `.github`, the repository's CI, shall do for security. What holds of more than one component is in [the root's](../../spec/SECURITY.md).

## Tests in CI

CI merges a change of a plugin, whose code is trusted as the sandbox's own (SEC-28), and of the pages on the reviewer app's approval alone, without a person having seen it: the user
decided so. Every other change is a person's to approve, where the repository's owner has `main` require a review from code owners.

- **CI-28** CI shall count as an approval only a review of the pull request's head commit, given since its base branch was last changed, not dismissed, and the latest of its author's, who is the GitHub App `agent-sandbox-reviewer-app` or a person with write access to the repository; on a fork's pull request it shall count none.
- **CI-30** CI shall take the auto-merge's code from the default branch, and run nothing of a pull request in a run that holds a token that can merge.
- **CI-31** The file `CODEOWNERS` shall name one person with write access to the repository as the owner of every file outside `plugins/` and `web/`, itself included, and nobody as the owner of a file under these two.
- **CI-38** CI shall give a run of a pull request or of a push to another branch than the default one a token that can only read, and no secret; only the jobs that push an image or make a release shall be able to write packages, and only the release's and the auto-merge the repository's contents.
- **CI-39** CI shall hand an image's build no token and no secret, no image that it pushes shall hold one, and a job that can write packages shall run no test and, outside such a build, no code of a plugin or an agent.
