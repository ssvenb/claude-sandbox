# The github plugin's model

`github.smt2` models this plugin's requirements, its security requirement among them: what it does with a run's tokens, what a project's view lists of the forge, and the
forge operations. Each transition is labelled with its condition and the requirements whose clauses give it.

The first diagram shows one configuration: the sandbox's run, whichever driver started it, or a project's configuration without a role (the project's view).

```mermaid
stateDiagram-v2
    state "A run's container starts" as Run
    state "Container running, no GitHub token" as NoGitHub
    state "Container running with the GitHub tokens" as Mounted
    state "A project's view" as View
    state "Asking for the view's github-token" as ViewAsk
    state "Pull requests, issues and branches listed" as Listed
    state "Call failed, GitHub not asked: last result kept with why there is no token as a note, without one the branches not listed" as NoToken
    state "Call failed: last result kept with GitHub's answer as a note, without one the branches not listed" as ApiError
    state "Paused: nothing asked, last result kept with a note until when" as RatePaused
    state "Nothing listed, no note" as NoRepo

    [*] --> Run
    [*] --> View
    Run --> Mounted : github-app tokens mounted read-only (GH-03, GH-22)
    Run --> NoGitHub : no github-app token (GH-11)
    Mounted --> Mounted : gh and git logged in, agent briefed (GH-04, GH-06, GH-07, GH-09, GH-10, GH-23)
    View --> NoRepo : no repo (GH-24)
    View --> ViewAsk : the project has a repo
    ViewAsk --> Listed : GitHub answers (GH-12, GH-13, GH-15, GH-33: the default branch named)
    ViewAsk --> NoToken : no github-app entry, or its mint fails (GH-21)
    ViewAsk --> ApiError : GitHub answers with an error or not at all (GH-25)
    ViewAsk --> RatePaused : GitHub says a rate limit is exceeded (GH-45, GH-46)
    RatePaused --> RatePaused : called before the time GitHub gave, else 60 s (GH-45, GH-46)
    RatePaused --> ViewAsk : called after it, or in a new job worker (GH-45)
    Mounted --> [*]
    NoGitHub --> [*]
    NoRepo --> [*]
```

The github plugin also declares in its manifest and provides the forge operations `forge.create-branch`
and `forge.merge` (GH-26, PLG-68), which the polling service runs in a project's configuration without a
role for the orchestrator driver (TOK-54, PLG-58). Its events (GH-34..GH-41: from two results of its
`pulls` and `branch-ci` sources, polled every 10 s, GH-18) are facts of two results, not drawn.

```mermaid
stateDiagram-v2
    state "Forge operation asked" as Op
    state "Failed, GitHub not asked" as NoGh
    state "Asking GitHub" as Ask
    state "Failed with GitHub's answer in one line" as GhFail
    state "Branch created at the default branch's head: created true" as BrCreated
    state "Branch there already, unchanged: created false" as BrExisted
    state "Merged with a merge commit at the checked head" as PrMerged
    state "Merged already: its merge commit, unchanged" as PrAlready
    state "Failed, naming each fault, nothing merged" as PrFail

    [*] --> Op
    Op --> NoGh : no repo on GitHub, or no hostTokens github-app token (GH-31)
    Op --> Ask : otherwise (GH-26)
    Ask --> GhFail : GitHub refuses or does not answer (GH-32)
    Ask --> BrCreated : create-branch, no branch name on the repo (GH-27)
    Ask --> BrExisted : create-branch, the branch on the repo (GH-27)
    Ask --> PrMerged : merge, base is base, open, not a draft, CI passing, approved, no changes requested (GH-28)
    Ask --> PrAlready : merge, base is base, merged already (GH-29)
    Ask --> PrFail : merge, another base, or not merged and closed, a draft, CI not passing or not approved (GH-30)
    NoGh --> [*]
    GhFail --> [*]
    BrCreated --> [*]
    BrExisted --> [*]
    PrMerged --> [*]
    PrAlready --> [*]
    PrFail --> [*]
```

The last diagram shows what one call of the `pulls` source asks GitHub for.

```mermaid
stateDiagram-v2
    state "pulls called, every 10 s" as Call
    state "Two lists asked for conditionally" as Check
    state "Pull requests asked for in full, right after the two lists" as Full
    state "Earlier result returned" as Same
    state "New result returned" as New
    state "Nothing asked, call failed" as Paused

    [*] --> Call
    Call --> Paused : a rate limit this job worker met has not passed its time (GH-45, GH-46)
    Call --> Paused : no github-app token for the project (GH-21)
    Call --> Full : no earlier result, or 5 minutes or more since the last full request (GH-43)
    Call --> Check : an earlier result, less than 5 minutes old (GH-42)
    Check --> Same : neither changed (GH-42)
    Check --> Full : one of them changed (GH-43)
    Full --> New : GitHub answers (GH-43)
    Same --> [*]
    New --> [*]
    Paused --> [*]
```

`branch-ci` asks for its one list conditionally and returns its earlier result where it did not change (GH-44).
