# The security model's model

`security-model.smt2` models SECURITY.md's Security model (SPEC-46): the principles the sandbox's
security rests on. It checks them together with area requirements that apply them, from sections that
have models of their own: VIRT-04, PERM-10, TOK-18, GH-22, NB-06, NB-14, SEC-79, VM-73, SEC-38, SET-07, SET-11
and DM-03. An area requirement that parts from a principle then fails the check as a contradiction. For
example, a key that is not short-lived handed to the container contradicts SEC-10. An area requirement
that only restates a principle for its own area is waived as a redundancy, with that reason.

A situation is one run seen through independent facets: a limit on the agent, a credential, code the
host might run, what comes out of the container, a git operation the web UI asks of the run, the agent's
home and data-mounts. The diagram follows each facet from the container to the host. Each transition is
labelled with its condition and the requirements whose clauses give it. The facts that hold for every
run are not drawn: the agent can be root in the container (SEC-02), the agent's version is pinned at build
time with its self-update off (SEC-07, SEC-22), and the managed settings, `/opt/plugins` and `/opt/agents`
are root-owned and read-only (SEC-05). Neither is that the credential proxy
serves a container its own run's routes alone (SEC-15), nor that a demo-only route is closed to the agent's
container (SEC-16).

```mermaid
stateDiagram-v2
    state "Container: everything in it is the agent's" as Container
    state "Guardrail, not relied on" as Guardrail
    state "Boundary, relied on" as Boundary
    state "Relied on, outside the sandbox" as Outside
    state "Credential in its own file in /run/credentials, read-only" as CredFile
    state "Credential kept in a host process" as CredHost
    state "Run stopped with an error message" as Stopped
    state "Host takes it as hostile input" as Hostile
    state "Host runs it" as Runs
    state "Host never runs it" as Never
    state "git runs in the container" as GitContainer
    state "Refused, git not run" as GitRefused
    state "Per-run home copy without credentials" as HomeCopy
    state "Project's data directory alone" as Data

    [*] --> Container
    Container --> Guardrail : branch guard, allowed or denied files, read-only files, sudo, briefing (SEC-01, SEC-03, SEC-04, SEC-05, SEC-25, SEC-31, VIRT-04, PERM-10)
    Guardrail --> Guardrail : git push --no-verify skips the branch guard (SEC-21, SEC-25, SEC-31)
    Container --> Boundary : the proxy's route rules, the Docker broker's checks, on the host (SEC-01)
    Container --> Outside : the forge's branch protection, what the token may do (SEC-06)
    Container --> CredFile : a short-lived credential, a run's token, the minted setup key, the agent's VM key (SEC-10, TOK-18, NB-14, VM-73)
    Container --> CredFile : the AnyConnect session cookie, the one exception to short-lived (SEC-10, SEC-79)
    Container --> CredHost : a long-lived key (an AnyConnect login among them), a host token (hostTokens), the broker's VM key (SEC-09, SEC-10, SEC-23, GH-22, VM-73)
    Container --> Stopped : a NetBird service's auth names a netbird-setup-key (NB-06)
    Container --> Stopped : a route names a provider (SEC-38)
    Container --> Stopped : data-mounts with a project name empty, dot, dot-dot or holding a slash or NUL, refused by the sandbox service (DM-04)
    Container --> Hostile : files it writes, its output, its requests to the services (SEC-08)
    Hostile --> Never : what the container wrote or names (SEC-11)
    Container --> GitContainer : the run's change list, a changed file's diff (SEC-12, SEC-26)
    Container --> GitRefused : the diff of a path not among the changes (SEC-27)
    [*] --> Runs : plugin.py or agent.py of the checkout, in the run's job (one per run, SBX-01) or, for the polling service, a catalog's or action's own job or a source's job worker, apart from every other plugin's (SEC-28, SEC-29, SEC-30)
    [*] --> Never : code an environment variable names (SEC-28)
    Container --> HomeCopy : homeMount on, nothing copied back (SEC-13, SEC-24, SET-07, SET-11)
    Container --> Data : data-mounts on, read-only or written as the user (SEC-18, DM-03), none while off (SEC-19)
    Guardrail --> [*]
    Boundary --> [*]
    Outside --> [*]
    CredFile --> [*]
    CredHost --> [*]
    Stopped --> [*]
    Never --> [*]
    Runs --> [*]
    GitContainer --> [*]
    GitRefused --> [*]
    HomeCopy --> [*]
    Data --> [*]
```

SEC-17 (the user who runs the sandboxes is not in the `docker` group) is a requirement on the host's
set-up, and SEC-20 is about what the documentation says. Neither is an outcome of a run, so both are
marked not modelled.
