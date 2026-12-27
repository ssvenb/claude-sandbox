**Feasibility:** no assumptions

# Plan: Google authentication without the host

Written 2026-12-27, before the research, on `claude-code/20261220-3a3118` at `dcf2c92b`; the stage 6 plan is read at
`cae07c70` (`origin/claude-code/20261227-317e0b`).

**Question.** How should the sandbox authenticate to Google Cloud once nothing of it may run on, or read from, the host?

**Decision it serves.** What step 6.2 builds for Google: which credentials the credentials service takes, how they are entered, and
whether the renewers (AUTH-31..AUTH-36, NET-12, SEC-139) are needed.

**Constraints.** No process and no file of the host. The credential is kept by the credentials service in the stack's volume, entered in
the web UI or by one command, refreshed inside the stack, and never enters an agent's container (SEC-09). The organisation's policies are unknown.

**Criteria**, in this order: (1) nothing of the host; (2) covers every use the code has; (3) likely to be allowed by an organisation;
(4) what a thief of the volume gets, and how it is revoked; (5) how often the user must act; (6) what has to be built.

**Method.** The uses from the code; Google's current documentation and google-auth's source for each option; counter-evidence for each;
then a recommendation, the facts only the user knows, and assumptions for a PoC engineer. No Google account is at hand, so
nothing is tried against Google.
