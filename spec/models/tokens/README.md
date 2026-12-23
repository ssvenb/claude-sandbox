# The tokens' model

`tokens.smt2` models REQUIREMENTS.md's Plugins › The plugin interface › The token interface,
Plugins › token-auth, › token-auth › Choosing a role's GitHub permissions and Plugins › github, and
SECURITY.md's Plugins › token-auth and Plugins › github (SPEC-32). It covers the short-lived tokens of
one configuration as token-auth mints them and the token interface hands them out, what the github
plugin does with them, and the settings form where a github-app token's permissions are chosen.

The first diagram shows one configuration: the sandbox's run, whichever driver started it, or a
project's configuration without a role (the project's view, POLL-04). Each transition is labelled
with its condition and the requirements whose clauses give it. token-auth is the only token provider
in the model, and the github plugin is the consumer.

```mermaid
stateDiagram-v2
    state "Configuration starts" as Start
    state "token-auth off, no token of any kind" as Off
    state "Run takes its role's tokens for its group" as RunEntries
    state "View takes its group's hostTokens" as ViewEntries
    state "Run stopped with an error message" as Stopped
    state "token-auth's host stage" as HostStage
    state "First mint, once every host stage is done" as FirstMint
    state "Container running, no GitHub token" as NoGitHub
    state "Container running with the GitHub tokens" as Mounted
    state "Token file replaced" as Replaced
    state "Previous token kept, retried a minute later" as Kept
    state "Asking for the view's github-token" as ViewAsk
    state "Pull requests, issues and branches listed" as Listed
    state "Call failed, GitHub not asked: last result kept with why there is no token as a note, without one the branches not listed" as NoToken
    state "Call failed: last result kept with GitHub's answer as a note, without one the branches not listed" as ApiError
    state "Paused: nothing asked, last result kept with a note until when" as RatePaused
    state "Nothing listed, no note" as NoRepo
    state "Entry named in the view, no token from it, polling goes on" as PollWrong

    [*] --> Start
    Start --> Off : no token entry in the configuration (TOK-01, TOK-06, PLG-35)
    Start --> RunEntries : a run of a project group (TOK-04, TOK-55)
    Start --> ViewEntries : no role, a project group (TOK-54, TOK-55)
    Start --> NoRepo : view, github on, no repo (GH-24)
    RunEntries --> Stopped : second entry of a kind, unknown kind or authentication (TOK-66)
    RunEntries --> HostStage : entries well formed, --set replaces a kind's authentication (TOK-08)
    HostStage --> Stopped : App key missing or unreadable (TOK-67)
    HostStage --> Stopped : access or permissions wrong (TOK-38)
    HostStage --> Stopped : gcp authentication wrong (TOK-68)
    HostStage --> FirstMint : PUSH_PATHS and PUSH_DENIED_PATHS where contents is written (TOK-40, TOK-61), gcloud only for gcp (TOK-05, TOK-27)
    FirstMint --> Stopped : a first mint fails or prints no token (TOK-11, PLG-36)
    FirstMint --> Mounted : github on, github-app tokens mounted read-only (GH-03, GH-22, TOK-21, TOK-33, TOK-69)
    FirstMint --> NoGitHub : github on, no github-app token (GH-11)
    Mounted --> Mounted : gh and git logged in, agent briefed (GH-04, GH-06, GH-07, GH-09, GH-10, GH-23)
    Mounted --> Replaced : refresh succeeds (TOK-19)
    Mounted --> Kept : refresh fails (TOK-16)
    Replaced --> Mounted
    Kept --> Mounted
    ViewEntries --> PollWrong : a hostTokens entry not of a role's tokens entry's shape (TOK-63)
    ViewEntries --> ViewAsk : github on, the project has a repo
    ViewAsk --> Listed : token kept under 40 minutes or minted, GitHub answers (TOK-58, TOK-56, GH-12, GH-13, GH-15, GH-33: the default branch named)
    ViewAsk --> NoToken : no github-app entry, or its mint fails (GH-21, PLG-35, PLG-36, POLL-12)
    ViewAsk --> ApiError : GitHub answers with an error or not at all (GH-25, POLL-12)
    ViewAsk --> RatePaused : GitHub says a rate limit is exceeded (GH-45, GH-46)
    RatePaused --> RatePaused : called before the time GitHub gave, else 60 s (GH-45, GH-46)
    RatePaused --> ViewAsk : called after it, or in a new job worker (GH-45)
    Stopped --> [*]
    Off --> [*]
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

The github-app token's permissions are what the minter asks for: an entry's `permissions`, as given
(TOK-35), or else those its `access` names (TOK-36), always with `metadata: read` (TOK-37), except in a
configuration with no repo or a project group's run (an orchestrator): there the minter asks for what `github-token-all` gets, on every
repo of one installation (TOK-69), the one that owns the run's repo where it was started on a project
(ORC-231, TOK-10), else the App's first installation. A project's run's token is scoped to its repo
(TOK-21) and comes from the installation that owns the repo (TOK-10). Where that installation grants less, the token is capped and a warning names what is
missing (TOK-13, TOK-12).

The second diagram shows a sheet of the settings form with a github-app token on it, and one
permission's boxes. `metadata` stays at Read and cannot be changed (TOK-48).

```mermaid
stateDiagram-v2
    state "Role's sheet, GitHub asked for the accepted permissions" as RoleSheet
    state "Group's sheet, hostTokens, GitHub not asked" as GroupSheet
    state "Union of accepted, token's and metadata listed" as Union
    state "Says why, token's permissions still listed" as Why
    state "Token's permissions and metadata alone listed" as Own
    state "Permission unset" as Unset
    state "Read" as Read
    state "Write" as Write

    [*] --> RoleSheet : a role's github-app token for a project group (TOK-41)
    [*] --> GroupSheet : a group's hostTokens github-app entry (TOK-70)
    RoleSheet --> Union : fetched (TOK-42, TOK-44 marks the repos lacking one)
    RoleSheet --> Why : some or all repos cannot be fetched (TOK-49)
    GroupSheet --> Own : says the accepted ones are listed on a role's sheet (TOK-70)
    Union --> Unset : boxes as saved, or as its access names while unset (TOK-43, TOK-52)
    Own --> Unset
    Why --> Unset
    Unset --> Read : Read ticked (TOK-71)
    Unset --> Write : Write ticked, Read ticked too (TOK-45)
    Read --> Write : Write ticked (TOK-45)
    Write --> Read : Write unticked (TOK-71)
    Read --> Unset : Read unticked (TOK-46)
    Write --> Unset : Read unticked, Write unticked too (TOK-46)
```

While the token's permissions are unset, the first change of a box saves all the boxes as its
`permissions` (TOK-52). While the contents permission is Write, the allowed and denied files are
shown (TOK-51, TOK-62). While contents, pull requests, checks or statuses are below read, a warning
is shown (TOK-50). On a group's sheet, the allowed and denied files carry a note that they have no
effect without a role (TOK-64). Saving a group's settings with a wrongly shaped `hostTokens` entry is
refused (TOK-57), and so is saving a role's settings with a wrongly shaped `tokens` entry (TOK-65).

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
