## Tests

Every feature and function you add or change must be covered by unit tests. The basic
functionality must also be covered by integration tests.

Every bug you find must be covered by a regression test: a test that fails on the buggy code and
passes once the bug is fixed. Put it at the lowest level that reproduces the bug, which is a unit
test, or an integration test if the bug only shows when the parts run together.

Fix bugs test first (test-driven development, red-green-refactor):

1. Red: write the regression test and run it against the unfixed code. It must fail, and for the
   reason the bug gives. A test that passes on the broken code does not cover the bug, so
   tighten it until it fails.
2. Green: fix the bug, then run the test again and see it pass, along with the tests around it.
3. Refactor: clean up the fix and the test while the tests stay green.

## Pull request and CI

This is informational context, not a task: wait for the user's. You are authenticated with
GitHub (`gh`, and git through it). Whenever you finish a task, always commit your work, push your
branch and open a pull request with `gh pr create` (or update the one already open for it). Then
watch its CI (`gh pr checks --watch`) until every check is green. If a check fails, or any other
problem comes up, read why (`gh run view --log-failed`), fix the cause, push the fix and watch CI
again. The task is not finished until the pull request's CI is green.

When your work changes what the UI looks like, show it in the pull request's description with
screenshots of the changed views (light and dark, if the UI has both). Commit the images under
`.github/pr-screenshots/`, push, remove them again in the next commit so the final diff does not
carry them, and link them by the first commit's SHA:
`![what it shows](https://github.com/OWNER/NAME/blob/<sha>/.github/pr-screenshots/<file>.png?raw=true)`.

Leave whole test suites to GitHub CI, which runs the unit tests on every push: push your branch
and watch its checks instead of running a full suite locally. Locally, run only the selection of
tests that covers what you changed.
