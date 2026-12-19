# The workspace plugins' model

`workspace.smt2` models REQUIREMENTS.md's Plugins › git-workspace, › vs-code and › project-setup
(SPEC-44). It covers how a run provisions `/workspace` and the run's branch, how the branch guard judges
one push, and how project-setup builds the project's tools into the image and runs its setup commands
at boot.

The diagram shows one run of a project with git-workspace and project-setup, from the host stage to the
agent's push. Each transition is labelled with its condition and the requirements whose clauses give
it. The run's branch is the sandbox's `RUN_BRANCH` (SET-80: `run.sh --branch`'s, else the run's own, GW-04),
so git-workspace works out no branch name. The commit identity (GW-06), which recipes and packages are built in
(PS-02, PS-06, PS-07), what Node the agent's PATH has (PS-03, PS-04) and the run's mirror on the host
(VSC-02) hold wherever the run goes, and are not drawn.

```mermaid
stateDiagram-v2
    state "Host stage checks" as Checks
    state "Run stopped with an error message" as Stopped
    state "Image built" as Built
    state "Provisioning /workspace" as Provision
    state "Empty repo" as Empty
    state "Clone" as Clone
    state "On origin's branch of RUN_BRANCH" as Named
    state "Cutting RUN_BRANCH afresh" as Cut
    state "Setup commands run" as Setup
    state "Agent working" as Working
    state "Push checked by the guard" as Push

    [*] --> Checks
    Checks --> Stopped : npm without node, a malformed setting (PS-05, PS-10)
    Checks --> Built : node warning where setup calls it unset (PS-13)
    Built --> Stopped : Node release without a build or failing its checksum (PS-14)
    Built --> Provision
    Provision --> Empty : no repo, put on RUN_BRANCH unless it has commits (GW-03, GW-04)
    Provision --> Clone : repo (GW-02)
    Clone --> Stopped : RUN_BRANCH is origin's default branch, new or resumed, any role (GW-42)
    Clone --> Named : origin has RUN_BRANCH, not its default branch, new or resumed (GW-05, GW-11) — resumed, briefed (GW-07)
    Clone --> Cut : origin has no RUN_BRANCH: new, resumed with nothing pushed, or --branch not on origin (GW-20)
    Cut --> Stopped : the branch to cut from is not on origin (GW-22)
    Cut --> Setup : from the base given (run.sh --base, GW-40), else baseBranch (GW-21), else the target branch or the default branch (GW-09)
    Named --> Setup
    Empty --> Setup
    Setup --> Working : in order (PS-08), failures briefed and the boot goes on (PS-11), success briefed (PS-12)
    Working --> Push : agent pushes, branch guard on
    Push --> Working : another ref, rejected (GW-10)
    Push --> Working : a path outside the push paths, rejected naming them (GW-12, GW-15)
    Push --> Working : a denied path, rejected naming them (GW-16, GW-17)
    Push --> Working : otherwise passed, the repo's own hook run (GW-11, GW-23)
    Stopped --> [*]
```
