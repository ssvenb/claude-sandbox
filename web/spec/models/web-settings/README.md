# The web UI's settings' model

`web-settings.smt2` models REQUIREMENTS.md's Web UI › Project settings form, › Settings menu and its
› General, › Projects, › Agents and › Roles, and SECURITY.md's Web UI › Settings menu › Roles
(SPEC-42). A situation is one action in the settings: a file saved, a project, project group,
profile or role deleted, the General sheet opened, or a role form's section for a project group drawn and saved.

Each transition is labelled with its trigger and the requirements whose clauses give it.

## Saving and deleting

```mermaid
stateDiagram-v2
    state "Settings saved" as Save
    state "Refused" as Refused
    state "Written, unknown keys kept, next session reads it" as Written
    state "Delete asked" as Delete
    state "Project file alone deleted" as ProjectGone
    state "Group and its settings deleted" as GroupGone
    state "Deletion refused" as Kept
    state "Role deleted, the roles naming it left as they are" as RoleGone

    [*] --> Save
    Save --> Refused : a value not of its type (WEB-55)
    Save --> Refused : a role setting or a list of roles names no role of roles.json, named (WEB-185)
    Save --> Refused : a role's model for a group the agent's readable list lacks and roles.json does not already hold, named (WEB-281)
    Save --> Refused : a role's triggers not a list of exactly a non-empty event and message each, the setting and entries named (WEB-327)
    Save --> Written : otherwise (WEB-56, WEB-57)
    [*] --> Delete
    Delete --> ProjectGone : a project with no sessions (WEB-66)
    Delete --> Kept : a project with sessions (WEB-67)
    Delete --> GroupGone : a group no project or role uses (WEB-68)
    Delete --> Kept : a group still used (WEB-69)
    Delete --> Kept : a profile a group's agentProfile names, groups listed (WEB-160)
    Delete --> RoleGone : a role another role's role setting or list of roles names (WEB-279)
    Refused --> [*]
    Written --> [*]
    ProjectGone --> [*]
    GroupGone --> [*]
    Kept --> [*]
    RoleGone --> [*]
```

## The General sheet's Server part

```mermaid
stateDiagram-v2
    state "Version and update commands shown, no button" as Shown

    [*] --> Shown : the General sheet opened (WEB-335)
    Shown --> [*]
```

## A role's model for a project group

```mermaid
stateDiagram-v2
    state "Role form section, the agent takes a model" as Section
    state "Dropdown of the listed models" as Dropdown
    state "Reason said, model left as is" as NoList
    state "No model selected, note" as Unlisted
    state "Saved without the group's model" as Removed

    [*] --> Section : effort dropdown too where the agent takes one (WEB-186)
    Section --> Dropdown : the models are listed (WEB-187)
    Section --> NoList : no credential, no answer, an error (WEB-189)
    Section --> NoList : a 3xx answer, its Location never asked (WEB-188, WEB-189)
    Dropdown --> Unlisted : the saved model is not listed (WEB-190)
    Unlisted --> Removed : the form saved (WEB-191)
    Dropdown --> [*]
    NoList --> [*]
    Removed --> [*]
```
