# The web UI's sessions' model

`web-sessions.smt2` models REQUIREMENTS.md's Web UI › Dashboard: starting a session, › Dashboard:
running sessions and projects, › Dashboard: plugin-provided project content, › Session chat, › Session
start-up, › Side chats, › Layout and appearance and › Session lifecycle (SPEC-41). A situation is one
event of the web UI: the start box used, an issue's **Resolve**, a pull request placed on the
dashboard, a file's diff opened in a tab of its own, a panel laid out, a model picked in the composer, the WebSocket of a session's events closed, or a session opened, stopped,
deleted, resumed or found when the server starts.

Each transition is labelled with its trigger and the requirements whose clauses give it.

## Starting a session

```mermaid
stateDiagram-v2
    state "Start box" as Box
    state "Repo pick: All and the group's projects, the project picked before else All" as Repo
    state "Group run starts on no project, no branch pick" as GroupRun
    state "Group run starts on the project, branch pick with New branch, default branch left out" as GroupRunRepo
    state "Project session starts, branch pick with New branch, default branch left out" as ProjectSession
    state "Branches error said, New branch still offered" as NoBranches
    state "Resolve clicked" as Resolve
    state "Role prompt" as Prompt
    state "Nothing starts" as Nothing

    [*] --> Box : the user writes a first message, or a panel's + opens it (WEB-34)
    Box --> Box : opened by a project's +, several roles: defaultRole preselected where it names a role of roles.json, else the first role (WEB-29, WEB-310, WEB-311)
    Box --> Repo : the picked role orchestrates the group, as the server's RoleInfo says (WEB-207, WEB-307, WEB-292)
    Repo --> GroupRun : All picked (WEB-207)
    Repo --> GroupRunRepo : a project picked (WEB-207, WEB-30)
    Box --> ProjectSession : any other role (WEB-123, WEB-30)
    ProjectSession --> NoBranches : branches cannot be listed (WEB-152), the failed branches source's reason where its last call failed (WEB-329)
    GroupRunRepo --> NoBranches : branches cannot be listed (WEB-152), the failed branches source's reason where its last call failed (WEB-329)
    [*] --> Resolve : an issue's Resolve
    Resolve --> Nothing : the role that the plugin names is not there, error names it (WEB-180)
    Resolve --> Prompt : no role named by the plugin, several roles (WEB-177)
    Prompt --> Nothing : cancelled (WEB-178)
    Resolve --> GroupRunRepo : a role named by the plugin, or one role or none, and it orchestrates the group: on the issue's project, New branch (WEB-176, WEB-179, WEB-181, WEB-182)
    Prompt --> GroupRunRepo : picked role orchestrates the group: on the issue's project, New branch (WEB-181, WEB-182)
    Resolve --> ProjectSession : a role named by the plugin, or one role or none, and it does not (WEB-176, WEB-179, WEB-183, WEB-45)
    Prompt --> ProjectSession : picked role does not (WEB-183, WEB-45)
    GroupRun --> [*]
    GroupRunRepo --> [*]
    ProjectSession --> [*]
    NoBranches --> [*]
    Nothing --> [*]
```

## The orchestrators band

```mermaid
stateDiagram-v2
    state "Dashboard drawn" as Board
    state "Band shown" as Band
    state "Band omitted" as NoBand
    state "Window shows the run's project and branch" as RepoShown

    [*] --> Board
    Board --> Band : a project group's run is listed (WEB-167)
    Board --> NoBand : none is listed (WEB-171)
    Band --> RepoShown : the run was started on a project (WEB-308)
    Band --> [*]
    NoBand --> [*]
    RepoShown --> [*]
```

## A pull request on the dashboard

Which run works on a branch is what the runs' records on this machine keep (SET-82), not a plugin's tie.

```mermaid
stateDiagram-v2
    state "Pull request in the project's view" as Pull
    state "On the branch's heading in running now" as Heading
    state "On the ended run's row" as Row
    state "Under the project's pull requests" as Listed
    state "Resume button" as Resume
    state "Continue on this branch button" as Continue
    state "Start from this branch button too" as StartFrom
    state "Top orchestrator run resumed" as Top
    state "The run itself resumed" as Itself
    state "Last run with a record resumed" as LastKnown
    state "Its running session's chat opened" as OpenChat

    [*] --> Pull
    Pull --> Heading : a running session's record keeps its branch, Merged chip or CI status (WEB-163)
    Pull --> Row : an ended listed run's record keeps its branch, Merged chip or CI status (WEB-161)
    Pull --> Listed : open, no listed run's record keeps its branch (WEB-162)
    Listed --> Resume : a run's record on this machine keeps its branch and its own branch name (WEB-44, WEB-314)
    Listed --> Continue : no such record, or it keeps no own branch name (WEB-316)
    Listed --> StartFrom : not on a per-run branch (WEB-274)
    Resume --> Top : clicked, the run has a parent with a record (WEB-312)
    Resume --> Itself : clicked, the run has no parent (WEB-312)
    Resume --> LastKnown : clicked, a parent has no record here (WEB-313)
    Resume --> OpenChat : clicked, the run to resume has a running session (WEB-315)
    Heading --> [*]
    Row --> [*]
    Top --> [*]
    Itself --> [*]
    LastKnown --> [*]
    OpenChat --> [*]
    Continue --> [*]
    StartFrom --> [*]
```

## A file's diff

```mermaid
stateDiagram-v2
    state "Changed files listed, container runs" as Listed
    state "Diff in a tab of its own, chat left as it was" as Over
    state "Binary note" as Binary
    state "Too large note" as Large
    state "Could not be fetched" as Failed
    state "First 1000 rows" as Rows

    [*] --> Listed : a plugin's part lists them
    Listed --> Over : a file clicked (WEB-195, WEB-283)
    Over --> Over : the same file clicked again, its tab to the front and drawn anew as it is now (WEB-284, WEB-201)
    Over --> Binary : marked binary, no request (WEB-204)
    Over --> Large : over 10,000 lines, no request (WEB-205)
    Over --> Failed : the request fails (WEB-175)
    Over --> Rows : fetched, side by side from 1200 px, else one column (WEB-202, WEB-199, WEB-200)
    Binary --> [*]
    Large --> [*]
    Failed --> [*]
    Rows --> [*]
```

## Panels in a narrow window

```mermaid
stateDiagram-v2
    state "Chat, panels beside it" as Beside
    state "Chat alone, panel buttons in the header" as Narrow
    state "Panel in a tab of its own, full width" as PanelTab
    state "No such session said" as NoSession

    [*] --> Beside : window at least 1200 px (WEB-93)
    [*] --> Narrow : window narrower than 1200 px (WEB-97)
    Narrow --> PanelTab : a panel's button clicked, its tab opened or brought to the front, chat left as it was (WEB-97, WEB-287)
    PanelTab --> NoSession : opened for a session the server does not have (WEB-285)
    PanelTab --> [*]
    Beside --> [*]
    NoSession --> [*]
```

## A session's events in its tab

```mermaid
stateDiagram-v2
    state "WebSocket open, snapshot then events" as Open
    state "WebSocket lost" as Lost
    state "No further WebSocket, Session ended shown" as Over
    state "No such session said, or the tab closed" as Gone
    state "Tab goes on to the resumed session" as Next

    [*] --> Open : the tab opened, the server has the session (WEB-346)
    [*] --> Gone : the server does not have it, code 4404 (WEB-349, WEB-352)
    Open --> Open : an event, or a keepalive every 15 s (WEB-346, WEB-347)
    Open --> Lost : closed with another code than 4404 (WEB-351)
    Lost --> Lost : a try fails, the next within 5 s (WEB-351)
    Lost --> Open : opened anew, drawn from its snapshot (WEB-351, WEB-346)
    Lost --> Gone : opened anew, code 4404 (WEB-349, WEB-352)
    Lost --> Next : opened anew, code 4404, the tab has just resumed the session (WEB-352)
    Open --> Over : the session has ended (WEB-139, WEB-351)
    Open --> [*] : the tab closed, the server lets go of the events within 15 s (WEB-348)
    Over --> [*]
    Gone --> [*]
    Next --> [*]
```

## A session's lifecycle

```mermaid
stateDiagram-v2
    state "Running" as Running
    state "Ended, listed, container removed" as Ended
    state "Removed from the list, tabs closed" as Removed
    state "Resumed, branch back" as Resumed
    state "Conversation restored" as Restored
    state "New conversation" as Fresh

    [*] --> Running : started, early input reaches the agent once ready (WEB-88)
    Running --> Running : tab closed (WEB-101), opened again with its conversation (WEB-138)
    Running --> Ended : Stop (WEB-102)
    Running --> Removed : Close Session or an offer's option in the delete dialog (WEB-294, WEB-104)
    Ended --> Removed : Close Session or an offer's option in the delete dialog (WEB-294, WEB-104)
    Ended --> Resumed : Resume where its run's record keeps its own branch name (WEB-127), tag if stopped mid-turn, early input kept (WEB-105, WEB-140, WEB-141)
    Resumed --> Restored : the run's home copy holds the conversation (WEB-105, WEB-106)
    Resumed --> Fresh : it does not (WEB-107)
    Restored --> Running
    Fresh --> Running
    Running --> Resumed : server start after a reboot, holder silent (WEB-37)
    Running --> Ended : server start, exit file empty or unreadable, status -1 (WEB-240)
    Removed --> [*] : its run deleted for good, or kept while an open item is on its branch (SVC-53..SVC-56)
```

A model or effort picked in the composer is applied from the next turn when the agent lists it, else
refused with 400, and never written to `roles.json` (WEB-216, WEB-217, WEB-218). A resumed session
whose model is no longer offered warns and runs on the role's model, else the agent's default
(WEB-219). A terminal session's tab shows only how to attach to it (WEB-272).
