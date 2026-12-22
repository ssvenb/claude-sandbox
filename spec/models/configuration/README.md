# The configuration's model

`configuration.smt2` models REQUIREMENTS.md's Configuration › Project file and › Plugin access to
configuration, Settings › Target branch, › Run branch, › Plugin settings and › Environment, and Plugins › Enabling
plugins and › permissions, and SECURITY.md's Plugins › permissions (SPEC-28). It covers which project
file a run takes, or why the run is refused; whether a plugin runs, is skipped or aborts the run, and
whether it goes into the image; the run's own branch name and `RUN_BRANCH`; the branch the run's branch is cut from and the one its pull requests
target; and what the permissions plugin grants.

The diagram shows one start of the sandbox's run, whichever driver started it. Each transition is
labelled with its condition and the requirements whose clauses give it. The model looks at one plugin
at a time. The refusals of a run's configuration (CFG-08, CFG-18, CFG-19) and the aborts of a
plugin's settings (PLG-03, PLG-43, PERM-12) end the run in the same way as the refusals shown.

```mermaid
stateDiagram-v2
    state "Arguments read" as Args
    state "Run refused with an error message, exit status 1" as Refused
    state "The project file of --project" as Named
    state "The project file PROJECT_CONFIG_FILE names" as EnvFile
    state "The project group's own run, no project file, no repo" as GroupRun
    state "Configuration laid side by side" as Config
    state "Plugin off" as Off
    state "Plugin skipped, settings kept" as Skipped
    state "Plugin runs, in the image" as Runs
    state "Run's branch settled (own name, RUN_BRANCH)" as Branch
    state "Target branch settled" as Target
    state "Run's branch cut" as Cut
    state "Agent running" as Running

    [*] --> Args
    Args --> Named : --project, its file exists (CFG-03)
    Args --> Refused : --project, no such file (CFG-21)
    Args --> GroupRun : --group without --project, one of the system's groups (CFG-22)
    Args --> Named : --project and --group, the role orchestrates the group, the group one of the system's and the project's file exists: the orchestrator's run on that project (CFG-03, ORC-231)
    Args --> Refused : --group, no such group (CFG-23), or --project and --group with no role or one that does not orchestrate the group (CFG-24), or --project and --group, no such project file (CFG-21)
    Args --> EnvFile : neither, PROJECT_CONFIG_FILE a file (CFG-11)
    Args --> Refused : neither, PROJECT_CONFIG_FILE unset (CFG-20) or no file (CFG-25)
    Named --> Config : its group one of the system's (CFG-19)
    EnvFile --> Config : its group one of the system's (CFG-19)
    Named --> Refused : no group or an unknown one (CFG-19), a key in the wrong file (CFG-18), one no owner declares outside the project file (CFG-26), a repo that is no git URL (CFG-08)
    EnvFile --> Refused : as for --project's file (CFG-19, CFG-18, CFG-26, CFG-08)
    GroupRun --> Refused : a key in the wrong file (CFG-18), or one no owner declares (CFG-26)
    GroupRun --> Config : group, role and settings.json only (CFG-22)
    Config --> Off : neither switched on nor enabled by its settings (PLG-01)
    Config --> Refused : a switch other than on or off (PLG-03), enabled given to a settings-enabled plugin (PLG-43), permissions tools not allowed (PERM-12)
    Config --> Skipped : on, but its requiredAgent is another agent (PLG-08, PLG-13)
    Config --> Runs : switch on (PLG-02 — git-workspace among the switched, PLG-05), or a setting set (PLG-04, PLG-05), so it goes in the image (PLG-09)
    Off --> Branch : own name <prefix>/<yyyymmdd>-<RUN_ID> worked out on creation, prefix the group's branchPrefix, else the manifest's, else the agent's directory (SET-78, SET-23), or the kept one on resume (SET-79) — RUN_BRANCH is --branch's, else the own name (SET-80)
    Skipped --> Branch : as from Plugin off (SET-78, SET-79, SET-80)
    Runs --> Branch : as from Plugin off (SET-78, SET-79, SET-80)
    Branch --> Refused : resumed, no own branch name kept with it (SET-81)
    Branch --> Branch : created: the record keeps the project and RUN_BRANCH (SET-82, an older record's read as SET-86 says), the role and the parent run (SET-83), the target branch as resolved, {branch} expanded, else the default-branch mark (SET-88), started or resumed: the time (SET-87)
    Branch --> Branch : resumed: the record's target branch left as it is, none added (SET-88)
    Branch --> Branch : resumed, the record keeps a role: that role and parent, whatever role is given (SET-84), else the role given, else roles.json's first (SET-85)
    Branch --> Target : run.sh --target given, that branch as TARGET_BRANCH, whatever roleTargetBranch says (SET-76, SET-37)
    Branch --> Target : no --target, role's targetBranch, roleTargetBranch on, as TARGET_BRANCH (SET-13, SET-37)
    Branch --> Target : no --target, no role's targetBranch or roleTargetBranch false, the repo's default branch (SET-13, SET-17)
    Target --> Cut : git-workspace on, a repo, origin lacks RUN_BRANCH: cut from the run's given base, else baseBranch, else the given target or the role's unless it names the run's branch, else origin/HEAD (SET-20)
    Target --> Running : no repo, an empty repo (CFG-05)
    Target --> Running : a repo, git-workspace switched on, origin has RUN_BRANCH: cloned (CFG-16)
    Target --> Running : a repo, git-workspace off: nothing cloned, nothing refused (CFG-28)
    Cut --> Running : a target naming the run's branch expanded in the container (SET-16), pull requests aimed at the target (SET-15)
    Running --> [*]
    Refused --> [*]
```
