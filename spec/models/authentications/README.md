# The authentications' model

`authentications.smt2` models REQUIREMENTS.md's Authentications › The authentication file, ›
Authentication types and › Authentication settings, and SECURITY.md's Authentications › The
authentication file and › Authentication types (SPEC-30): where the sandbox finds the authentication
file, when the sandbox's run (whichever driver started it) refuses it or the entry a setting names, what
the setting's variables are filled with, and what the web UI's settings form and its menu General send
the page.

The diagram shows one run with one authentication setting that names an entry, and the web UI's two
places that read the file. Each transition is labelled with its condition and the requirements whose
clauses give it. Where the file is (AUTH-01, AUTH-02: `auth.json` in `SANDBOX_SETTINGS_DIR`, default
`~/.config/claude-sandbox`), where the types come from (AUTH-12, AUTH-14), whose settings
directory every host stage (its run's plan's) and every plugin's `suggest` program (the user's) is handed (AUTH-24) and what reaches the container (AUTH-09: what a
plugin hands over, nothing else) hold wherever the run goes on, and are not drawn. `--set` is the CLI driver's (`run.sh`).

```mermaid
stateDiagram-v2
    state "Run resolves its settings" as Settings
    state "Run stopped with an error message" as Stopped
    state "Entry named by a setting" as Named
    state "No setting names an entry" as NoEntry
    state "Owner reads the entry itself" as Owner
    state "Checking the file, the types and the entry" as Checking
    state "Filling the setting's variables" as Filling
    state "Host stages run" as Stages
    state "Settings form" as Form
    state "Choice of the names of that type" as Names
    state "No authentication offered" as NoneOffered
    state "Menu General" as General
    state "Entries shown, secrets masked" as Shown
    state "Error naming the file" as GeneralError
    state "Saved, mode 0600" as Saved
    state "Save refused" as SaveRefused

    [*] --> Settings : a run, whichever driver started it
    Settings --> Stopped : run.sh given --set for a variable an entry fills (AUTH-26)
    Settings --> Named : a setting's variable set, from the configuration, a kinds list (AUTH-18) or --set for this run alone (AUTH-08)
    Settings --> NoEntry : no setting names an entry, the file is not read
    NoEntry --> Stages
    Named --> Owner : the setting takes several types or is a route's credential (AUTH-19)
    Named --> Checking : the setting takes one type and has a variable of its own
    Owner --> Stopped : the file open to its group or others (AUTH-05)
    Owner --> Stages : the owner reads the file itself (AUTH-19)
    Checking --> Stopped : the file open to its group or others (AUTH-05)
    Checking --> Stopped : the file not an object of entries (AUTH-28)
    Checking --> Stopped : authTypes malformed (AUTH-29) or a type declared differently (AUTH-15)
    Checking --> Stopped : entry missing, of another type, lacking a required field, or its type undeclared (AUTH-27)
    Checking --> Filling : the entry is complete
    Filling --> Stages : a field's value or unset (AUTH-23), a required file's path (AUTH-25), an optional file's path where it is in place (AUTH-03, AUTH-04)
    Stages --> [*]
    Stopped --> [*]

    [*] --> Form : the web UI's settings form
    Form --> NoneOffered : the file open to others (AUTH-05) or malformed (AUTH-28)
    Form --> Names : the file can be read, names only (AUTH-07, AUTH-22)
    Names --> [*]
    NoneOffered --> [*]

    [*] --> General : the web UI's menu General
    General --> GeneralError : the file open to its group or others (AUTH-05)
    General --> Shown : the file can be read, a set secret as (saved, not shown) (AUTH-13), files in place or not (AUTH-21)
    Shown --> Saved : a save, the masked secret kept (SEC-48, SEC-47), an upload stored for the user alone (AUTH-20)
    Shown --> SaveRefused : the masked secret has no value saved under that name (SEC-48)
    Saved --> [*]
    SaveRefused --> [*]
    GeneralError --> [*]
```
