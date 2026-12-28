# The git-workspace plugin's model

`git-workspace.smt2` models this plugin's requirements: how a run provisions `/workspace` and the run's branch, and how the branch guard judges one push.
Each transition is labelled with its condition and the requirements whose clauses give it. The run's branch is the sandbox's `RUN_BRANCH` (SET-80), so the plugin works out no branch name. The commit identity (GW-06) holds wherever the run goes, and is not drawn.

```mermaid
stateDiagram-v2
    state "Run stopped with an error message" as Stopped
    state "Provisioning /workspace" as Provision
    state "Empty repo" as Empty
    state "Clone" as Clone
    state "On origin's branch of RUN_BRANCH" as Named
    state "Cutting RUN_BRANCH afresh" as Cut
    state "Agent working" as Working
    state "Push checked by the guard" as Push

    [*] --> Provision
    Provision --> Empty : no repo, put on RUN_BRANCH unless it has commits (GW-03, GW-04)
    Provision --> Clone : repo (GW-02)
    Clone --> Stopped : RUN_BRANCH is origin's default branch, new or resumed, any role (GW-42)
    Clone --> Named : origin has RUN_BRANCH, not its default branch, new or resumed (GW-05, GW-11) — resumed, briefed (GW-07)
    Clone --> Cut : origin has no RUN_BRANCH: new, resumed with nothing pushed, or --branch not on origin (GW-20)
    Cut --> Stopped : the branch to cut from is not on origin (GW-22)
    Cut --> Working : from the base given (run.sh --base, GW-40), else baseBranch (GW-21), else the target branch or the default branch (GW-09)
    Named --> Working
    Empty --> Working
    Working --> Push : agent pushes, branch guard on
    Push --> Working : another ref, rejected (GW-10)
    Push --> Working : a path outside the push paths, rejected naming them (GW-12, GW-15)
    Push --> Working : a denied path, rejected naming them (GW-16, GW-17)
    Push --> Working : otherwise passed, the repo's own hook run (GW-11, GW-23)
    Stopped --> [*]
```
