# Requirements of `.github`

What `.github`, the repository's CI, shall do. What holds of more than one component is in [the root's requirements](../../spec/REQUIREMENTS.md).

## Tests in CI

- **CI-03** When another branch than the default one is pushed to, CI shall run the unit tests of each component that the push changes outside `acceptance/`, and no integration or acceptance test.
- **CI-05** When a pull request that is not a draft is opened, reopened, pushed to or marked ready for review, CI shall run the unit, integration and acceptance tests of each component that it changes and of each that is built on one of these, but those of `.github` and `examples` only where it changes them.
- **CI-54** CI shall count `tests/` as a component that is built on each one under `src/` and holds the root's files, a change of the shared test harness, `pyproject.toml` or `uv.lock` as one of every component, and one in a `spec/` folder, `lab/`, `research/` or a Markdown file of the root as one of none.
- **CI-58** CI shall find the components in the repository's tree and manifests, and what is built on what in the rules of SVC-68, so that a new plugin, agent or driver needs no change to `.github`; of a service, only what the service client uses of it shall count for others.
- **CI-06** CI shall take as what a push changes all that its branch has changed since the last commit whose run was not cancelled or, where it has none, since it left the default branch, and as what a pull request changes its difference to its base branch.
- **CI-19** When a newer push to a branch or a newer event of a pull request starts a run, CI shall cancel the run of the same workflow and the same kind of event that is unfinished for the older commit.
- **CI-52** When another branch than the default one is pushed to, or on an event that CI-05 names, CI shall run each of these checks for which it changes a file, and fail where the check finds something:

| Check | Runs on a change of |
|---|---|
| the architecture, the names and the links (SVC-68, SVC-83, STK-14, CMP-06, CMP-07) | any file |
| lint, by the rules in `pyproject.toml` | Python code outside `lab/`, `pyproject.toml`, `uv.lock` |
| the model check (SPEC-13 to SPEC-23), and its own tests where its code has changed | a `spec/` folder, the model check's code |
| the trace check (CI-23, CI-64) | `lab/`, `research/`, a `REQUIREMENTS.md`, a `SECURITY.md` |
| Mermaid: every diagram in the changed file can be drawn | a Markdown file outside `lab/` |

- **CI-23** If a requirement cites `(PoC: lab/<NNN>-<slug>)` and there is no such experiment, or its verdict is not `confirmed`, then the trace check shall fail, naming the file and the line.
- **CI-64** If an `ASM` ID that an experiment names is not that of exactly one row of `research/assumptions.md`, a row has another status than `untested` without an experiment whose verdict gives it (ORC-261), or two experiments share a number without a letter each that tells them apart, then the trace check shall fail, naming the file and the line.

## Images and releases

- **CI-32** When the default branch is pushed to, CI shall run no test and no check, but build each image of STK-38 whose inputs differ from those of the image that its tag `main` names, with the recipe of STK-39, push it as `ghcr.io/<owner>/<image>:<commit>`, and move the tag `main` to it.
- **CI-43** If an image holds an agent's program, a Debian package of another section than `main`, or a program or package whose licence is not on the repository's list (STK-33), then CI shall not push it and shall fail, naming each.
- **CI-47** Once a week, when the unit tests of every component have passed on the default branch's head, CI shall build each image anew with the newest Debian packages, and push it and move its tag `main` where a package or an input differs from the image that the tag names. (PoC: lab/072-weekly-older-inputs)
- **CI-56** If an image that is due cannot be built or may not be pushed, then CI shall fail, leave its tag `main` where it is, go on with the others, and make no release.
- **CI-49** When all four tags `main` are up to date with the default branch's head and CI-62 gives a version, CI shall release it, in this order: the tag `X.Y.Z` on the four images, the GitHub release `X.Y.Z` with the host's part as the archive `claude-sandbox.tar.gz`, and the tag `X.Y` on the same four images.
- **CI-62** CI shall give a release the `<major>.<minor>` of the file `VERSION` with the bugfix 0 where that is ahead of the last release, else the next minor where the host's part differs from the last release's, else the next bugfix where an image does, and else make none.
- **CI-50** If a release was cut short, or one of its images cannot be fetched without a login, then CI shall fail, and its next run shall make the release good, moving no tag `X.Y.Z` that has a GitHub release. (PoC: lab/071-version-program)

## The auto-merge

- **CI-24** When a pull request into the default branch is ready for review, changes only files under `plugins/` and `web/` (a moved one counted at both its places), is approved (CI-28) with no request for changes open, and has passed every check on its head commit, CI-05's tests among them, CI shall merge that very commit; any other it shall leave to a person, its log naming what is missing.
