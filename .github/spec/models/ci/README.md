# The CI model

`ci.smt2` models REQUIREMENTS.md's Tests in CI: one CI run, a push's or a pull request
event's, or the weekly build's, which tests and checks it runs, whether it pushes an image and whether it makes a release. Each of the four images goes by the same rules, by itself (CI-32, CI-46): what is drawn for one holds for each. What the run changes is taken as CI-06 and CI-07 say for the
tests and as CI-15 says for the Mermaid check.

The diagram shows one run, and beside it the auto-merge of one pull request. Each transition is labelled with its condition and the requirements whose
clauses give it. The model check itself, where a `spec/`
folder changes, is one of the checks beside the tests (SPEC-10, SPEC-11).

```mermaid
stateDiagram-v2
    state "What the run changes is taken (CI-06, CI-07, CI-15)" as Taken
    state "Run of a push to another branch than the default one" as Push
    state "Run of a push to the default branch, only the images and the release" as Trunk
    state "Pull request event, not a draft" as Ready
    state "Pull request event, a draft" as Draft
    state "Unit tests of the changed components" as Unit
    state "No unit tests" as NoUnit
    state "Only tests/unit" as Cross
    state "No integration or acceptance tests" as Acc
    state "Unit, integration and acceptance tests of what changed and what is built on it" as Integ
    state "No unit, integration or acceptance tests" as Nothing
    state "Architecture checks, and lint, trace and Mermaid checks where what they read changed" as Checks
    state "Run's check failed" as Failed
    state "Run's check passed" as Passed

    state "Weekly build of the images" as Weekly

    [*] --> Taken
    [*] --> Trunk : the default branch pushed to, no test, no lint, trace, architecture, model or Mermaid check, no auto-merge run (CI-57)
    Taken --> Push : another branch than the default one pushed to
    Taken --> Ready : opened, reopened, pushed to or marked ready for review
    Taken --> Draft : opened, reopened or pushed to while a draft
    Push --> Failed : which runs finished cannot be looked up, no test run and no Mermaid block parsed (CI-06, CI-15)
    Push --> Unit : a component's files outside acceptance and spec changed (CI-03), files of no component that are no Markdown too (CI-18), no other component's unit tests (CI-08)
    Push --> Unit : the shared test harness changed, every component's unit tests (CI-17)
    Push --> NoUnit : only acceptance folders or Markdown files of no component changed, or nothing (CI-09)
    Push --> Cross : only files of no component outside the shared harness changed, one at least no Markdown (CI-18), no component's unit tests (CI-08)
    Unit --> Acc : also where acceptance folders changed (CI-10)
    NoUnit --> Acc : (CI-10)
    Cross --> Acc : (CI-10)
    Ready --> Integ : of each changed component and each but .github/ and examples/ built on one (CI-05, CI-53, CI-55), of every component on shared files (CI-12)
    state "Unit, integration and acceptance tests of .github/ or examples/ alone" as CiOnly
    Ready --> CiOnly : files under .github/ or examples/ alone changed, no tests of others or across components, no check of the containers' programs (CI-05, CI-54, CI-60)
    CiOnly --> Checks
    Ready --> Integ : a file outside .github/ and examples/ that is no Markdown changed, the check of the containers' programs too (CI-60)
    Ready --> Integ : a core component that another than .github/ and examples/ is built on, or a file of the root's, changed, also the tests across components and the image's (CI-54), else none of these
    Draft --> Nothing : (CI-11)
    state "Architecture checks, and lint and trace checks where what they read changed" as Lint
    Acc --> Checks
    Integ --> Checks
    Nothing --> Lint : a draft, no Mermaid check (CI-14)
    Lint --> Failed : a lint finding (CI-13), a broken trace between research/, lab/ and the requirements (CI-23), or a finding of the architecture's checks (CI-52)
    Lint --> Passed : no finding of the checks that run (CI-13, CI-23, CI-52)
    Checks --> Failed : the model check or its tests fail, where a spec/ folder, the check or the solver's version changed (SPEC-10, SPEC-11)
    Checks --> Failed : a lint finding (CI-13), a broken trace (CI-23), a finding of the architecture's checks (CI-52), or a changed Markdown file's Mermaid block that does not parse or has a semicolon in a transition label (CI-14, CI-16)
    Checks --> Passed : no finding of the checks that run (CI-13, CI-14, CI-16, CI-23, CI-52, SPEC-11)
    state "Image built and pushed under its commit" as Pushed
    state "Tag main on the pushed image" as Moved
    state "Tag main left where it was" as Stays
    Trunk --> Pushed : what the image is built from changed (CI-32) or not to be compared (CI-42)
    Trunk --> Stays : what the image is built from unchanged, nothing built (CI-41)
    Pushed --> Moved : the commit still the default branch's head (CI-33)
    Pushed --> Stays : no longer its head (CI-33)
    Trunk --> Stays : building, pushing or moving the tag fails, and with it the run's check (CI-35)
    Trunk --> Stays : the image built holds an agent's program or what may not be passed on, nothing pushed and the run's check fails (CI-43)
    Passed --> Stays : nothing built for the registry (CI-36)
    Failed --> Stays : nothing built for the registry (CI-36)
    [*] --> Weekly : once a week, on the default branch's head (CI-47)
    Weekly --> Pushed : every unit test passed, a package is newer than in the image main names or its inputs are others (CI-47)
    Weekly --> Stays : no package newer and the inputs the same (CI-47), a unit test failed (CI-47), or the build fails, and with it the run's check (CI-48)
    state "All four images done" as Done
    state "Release X.Y.Z made, the tags X.Y moved" as Released
    state "No release" as NoRelease
    Moved --> Done : the other three moved too or not due
    Stays --> Done : not due, the other three moved or not due, on a push to the default branch or a weekly build whose unit tests passed
    Stays --> NoRelease : an image due and not pushed, a unit test of the weekly build failed or the commit no longer the head (CI-56), or another event (CI-36)
    Done --> NoRelease : another of the four due and not pushed (CI-56)
    Done --> Released : no last release, or VERSION ahead of it, its version (CI-62, CI-49)
    Done --> Released : else a file changed that host and containers share, the next minor (CI-62, CI-63, CI-49)
    Done --> Released : else an image or the host's part differs, the next bugfix (CI-62, CI-49)
    Done --> NoRelease : nothing differs from the last release (CI-62)
    Done --> Failed2 : a step fails, made good by the next run (CI-50)
    state "Run's check failed, the release unfinished" as Failed2
    Released --> [*]
    NoRelease --> [*]
    Failed2 --> [*]

    state "A pull request the auto-merge looks at" as Look
    state "Merged with a merge commit" as Merged
    state "Left unmerged for a person" as Left
    state "Waits for its next own event" as Waits
    [*] --> Look : a condition of the auto-merge may have come to hold, the approval or the green CI last (CI-24)
    Look --> Merged : into the default branch, open, no draft, only plugins/ and web/ changed (CI-25), approved (CI-28), no changes requested, CI green (CI-26), no fork (CI-29), head unchanged (CI-24)
    Look --> Left : a condition not met, or GitHub refuses the merge (CI-27)
    [*] --> Waits : the conditions met only because the default branch was pushed to, which starts no auto-merge (CI-24, CI-57)
    Waits --> Look : its CI or a review of it finishes (CI-24)
    Merged --> [*]
    Left --> [*]
```

A push to the default branch runs no test and none of the checks below, and starts no auto-merge: only the images and the release (CI-57).
What follows of a push is said of one to another branch.

The architecture's checks run on every such push and every pull request event, drafts included, over the whole tree (CI-52). The lint and the trace check run, drafts included,
only where the event changes what they read: the lint check a Python file outside `lab/`, `pyproject.toml` or `uv.lock` (CI-13); the trace check
`research/assumptions.md`, `lab/`, a `REQUIREMENTS.md` or `SECURITY.md`, or its own program, and a repository with none of the first three passes it (CI-23). So a change of `CLAUDE.md` alone runs neither.
No test stage runs the experiments under `lab/` (CI-22). The Mermaid check
runs on a push and on a pull request event that is not a draft, on no draft (CI-14): it parses the Mermaid
blocks of each Markdown file the run changes, taken as CI-06 and CI-07 take it (CI-15), and of every
model's README when the run changes the Mermaid check's workflow (CI-16).

A push that changes a file of no component that is no Markdown file and lies outside the shared test harness (`install.sh`, `pyproject.toml`, …) runs the unit tests across
components (CI-18) and no component's unit tests but those of the components it changes (CI-08). One that
changes the shared test harness runs every component's unit tests (CI-17). A push that changes only Markdown files
of no component (`CLAUDE.md`, `README.md`, …), or nothing, runs no unit tests, as one that changes only acceptance folders (CI-09). No push runs an integration or acceptance test, whatever it changes (CI-10):
these run on a pull request that is not a draft alone (CI-05, CI-12, CI-54).

What a push changes (CI-06) is taken against the last commit of the branch whose run finished:
it had chosen its tests, whether they then passed or failed, and was not cancelled. So a later push that leaves a component alone does not run its unit tests again, but where the run
before it was cancelled (CI-19), or failed before it had chosen its tests, does. Where the branch has no such commit (a new one) or it is not an
ancestor of the pushed commit (a force-push), it is every file changed by the push's commits: those
reachable from the pushed commit, but neither from the head another branch had before the push nor from
that last commit, each against its first parent (a root commit: all its files).

`.github/` and `examples/` are components as any other; of `.github/`: a push that changes it runs its unit tests (CI-03), a pull request that changes it alone its own tests of every kind and no others (CI-05, CI-54, CI-60).
It is built on every other component, but a change of another runs its tests only where all share what changed (CI-12, CI-17).
`examples/` goes by the same rules.

What is built on what CI reads from the architecture's rules (CI-53). A plugin, an agent, the pages or the command line's driver has nothing built on it, so a pull
request that changes one of these alone runs its own tests and nothing across components (CI-54). A change of a service counts for the others only where it is one
of the part that its client imports (CI-55).

An image is pushed on a push to the default branch, waiting for no test or check (CI-57), and by the weekly build once every unit test
has passed (CI-47, CI-48). On a push that is only where the digest of what it is built from (CI-40, not drawn) is not that of the
image the tag `main` names (CI-41) or that one cannot be read (CI-42). An image that holds an
agent's program, or anything whose licence does not let it be passed on, is not pushed (CI-43). No image but these four is pushed (CI-37, not
drawn). The release follows, once for the four images together: the diagram draws one image, the model has the three others as one variable. What the pushing job may reach and what the image may not hold (CI-38, CI-39, CI-51) are SECURITY.md's.

The auto-merge is modelled apart from the event: one pull request as it is when CI looks at it, and whether
CI merges it (CI-24), leaves it to a person (CI-27), or waits for its next own event, since only the default branch moved (CI-24). What counts as an approval (CI-28) and a fork
(CI-29) are conditions of it here. They are in SECURITY.md's Tests in CI, which the exempt list names, as
are CI-30 (the auto-merge's code comes from the default branch) and CI-31 (the code owners), which are not
drawn.
