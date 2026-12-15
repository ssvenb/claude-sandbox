# The workspace plugins' model

`workspace.smt2` models REQUIREMENTS.md's Plugins › git-workspace, › vs-code and › project-setup
(SPEC-44). It covers how a run provisions `/workspace` and the run's branch, how the branch guard judges
one push, and how project-setup builds the project's tools into the image and runs its setup commands
at boot.

The diagram shows one run of a project with git-workspace and project-setup, from the host stage to the
agent's push. Each transition is labelled with its condition and the requirements whose clauses give
it. The branch's prefix (GW-04), the commit identity (GW-06), which recipes and packages are built in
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
    state "On the named branch" as Named
    state "On the resumed branch" as Resumed
    state "Cutting the run's own branch" as Cut
    state "Setup commands run" as Setup
    state "Agent working" as Working
    state "Push checked by the guard" as Push

    [*] --> Checks
    Checks --> Stopped : npm without node, a malformed setting (PS-05, PS-10)
    Checks --> Built : node warning where setup calls it unset (PS-13)
    Built --> Stopped : Node release without a build or failing its checksum (PS-14)
    Built --> Provision
    Provision --> Stopped : --branch without a repo (GW-18)
    Provision --> Empty : no repo, no --branch, on its own branch unless it has commits (GW-03)
    Provision --> Clone : repo (GW-02)
    Clone --> Stopped : --branch not on origin (GW-19)
    Clone --> Named : --branch on origin, new or resumed (GW-05, GW-11)
    Clone --> Resumed : resumed, origin has its branch, briefed (GW-07)
    Clone --> Cut : new, or resumed with nothing pushed (GW-20)
    Cut --> Stopped : the branch to cut from is not on origin (GW-22)
    Cut --> Setup : from the base given (run.sh --base, GW-40), else baseBranch (GW-21), else the target branch or the default branch (GW-09)
    Named --> Setup
    Resumed --> Setup
    Empty --> Setup
    Setup --> Working : in order (PS-08), failures briefed and the boot goes on (PS-11), success briefed (PS-12)
    Working --> Push : agent pushes, branch guard on
    Push --> Working : another ref, rejected (GW-10)
    Push --> Working : a path outside the push paths, rejected naming them (GW-12, GW-15)
    Push --> Working : a denied path, rejected naming them (GW-16, GW-17)
    Push --> Working : otherwise passed, the repo's own hook run (GW-11, GW-23)
    Stopped --> [*]
```
