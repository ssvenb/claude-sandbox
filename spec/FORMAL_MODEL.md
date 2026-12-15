# The requirements' formal model

Selected areas of [REQUIREMENTS.md](REQUIREMENTS.md) and [SECURITY.md](SECURITY.md) have a formal
model beside them. It is an abstract representation of what the requirements say, written in SMT-LIB 2.
The model check asks the [Z3](https://github.com/Z3Prover/z3) solver whether two requirements contradict
each other, whether one can never apply, where none decides an outcome, and whether one adds nothing. It
does not test the system: the markdown stays the source of truth, and the model follows it. The model
check's own requirements are SPEC-01..SPEC-39 and SPEC-41..SPEC-49 in REQUIREMENTS.md, "The requirements' formal model".

## Layout

| Path | What it is |
|------|------------|
| `spec/models/<area>/<area>.smt2` | One area's model: SMT-LIB 2 plus the directives below. `installer/installer.smt2` models the installers (SPEC-09); `sessions/sessions.smt2` run.sh's sessions and the host prerequisites (SPEC-26); `image/image.smt2` the image build (SPEC-27); `configuration/configuration.smt2` the project file, plugin access to configuration, target branch, plugin settings, environment, enabling plugins and permissions (SPEC-28); `agent-settings/agent-settings.smt2` the agent settings (SPEC-29); `authentications/authentications.smt2` the authentication file, types and settings (SPEC-30); `polling/polling.smt2` the workspace mirror, the polling service and the plugin interface (SPEC-31); `tokens/tokens.smt2` the token interface, token-auth and github (SPEC-32); `upstream-proxy/upstream-proxy.smt2` the upstream-proxy plugin (SPEC-33); `agents/agents.smt2` the agents, their interface, and the claude, copilot and deepseek agents with claude's MCP servers (SPEC-34); `chat-bridge/chat-bridge.smt2` the claude agent's chat bridge (SPEC-35); `orchestrator/orchestrator.smt2` the orchestrator plugin, its runs, its tools, the delegation service and the sessions it starts (SPEC-36); `example-roles/example-roles.smt2` the example roles' briefings (SPEC-37); `gcp-vm/gcp-vm.smt2` the gcp-vm plugin (SPEC-38); `web-access/web-access.smt2` the web UI's installation and launch, network exposure, Google sign-in, demo servers behind sign-in, Claude sign-in state, VS Code and development server (SPEC-39); `web-sessions/web-sessions.smt2` the web UI's dashboard, session chat, start-up, side chats, layout and session lifecycle (SPEC-41); `web-settings/web-settings.smt2` the web UI's project settings form and settings menu (SPEC-42); `dev-server/dev-server.smt2` the dev-server plugin (SPEC-43); `workspace/workspace.smt2` the workspace plugins: git-workspace, vs-code and project-setup (SPEC-44); `small-plugins/small-plugins.smt2` the small plugins: ca-certs, netbird, agent-status, data-mounts and virtualization (SPEC-45); `security-model/security-model.smt2` SECURITY.md's Security model, the principles the sandbox's security rests on (SPEC-46); `ci/ci.smt2` the tests in CI (SPEC-47). |
| `spec/models/exempt.txt` | The exempt list: the headings of REQUIREMENTS.md and SECURITY.md that directly hold requirements and that no model needs to name, one `(exempt "FILE: Heading › Subheading" "reason")` each (SPEC-48, SPEC-49). |
| `spec/models/<area>/README.md` | The model's Mermaid state diagram, drawn by the requirements engineer and kept in step with the model. |
| `spec/check.py` | The model check: a thin glue that reads the markdown, hashes the requirements, holds each model's references to the text, runs Z3 on each query and reports. The standard library alone. |
| `spec/tests/` | The check's tests: each SPEC requirement on small models of its own, and the installer's, the sessions', the image build's, the configuration's, the agent settings', the authentications', the polling model's, the tokens', the upstream-proxy's, the agents', the chat bridge's, the orchestrator's, the example roles', the gcp-vm plugin's, the web UI access's, the web UI sessions', the web UI settings', the dev-server plugin's, the workspace plugins', the small plugins', the security model's and the CI models, and the coverage rule on the repository's requirements. |
| `pyproject.toml`, `uv.lock` | The `spec` dependency group pins the Z3 version (`z3-solver==…`); `uv.lock` holds its checksums. The check runs the wheel's `z3` binary on SMT-LIB text, so all the semantics are in the models. |

Run it as CI does:

```sh
uv run --frozen --only-group spec python -I spec/check.py          # every model under spec/models
uv run --frozen --only-group spec python -I spec/check.py --hash INST-25 INST-107   # current references
uv run --frozen --group spec pytest -q spec                          # the check's own tests
```

## A requirement's text and its hash

A requirement's text is the rest of its bullet line after `**ID**`. A fenced code block right after the
bullet, with only blank lines between, is part of it too; lines indented under the bullet (a note) are
not (SPEC-01). The text is normalized to Unicode NFC, with each run of whitespace made one space and none
at either end; markup (backticks, links, emphasis) stays as written, so a change of markup alone changes
the hash (SPEC-02). The hash is the first 12 hexadecimal digits of the SHA-256 of the normalized text,
in UTF-8 (SPEC-03).

A model refers to a requirement as `ID@HASH`, such as `INST-25@eeda4539720e` (SPEC-04). When a
requirement's text changes, the reference's hash no longer matches and the check fails, naming the ID
and both hashes (SPEC-13). Read the new text, bring the requirement's clause in line with it, and only
then put the new hash in (`--hash ID` prints it).

## A model

A model is SMT-LIB 2: `declare-const`, `declare-fun`, `define-fun`, `declare-datatype(s)`,
`define-sort`, `declare-sort` and `assert`. These describe the **situations**: the variables of one run
(what the script is given, what the host is like before it, and, for a re-run, what the previous run
left) and the constraints between them. A re-run is modelled as the previous run's facts plus this
run's. Every `declare-const` (and nullary `declare-fun`) is a situation variable, given in an example
situation. The check passes these forms to Z3 as written. It adds five directives of its own, which it
reads and does not pass on:

```smt2
(sections "REQUIREMENTS.md: Installation and running › install.sh" …)   ; the modelled sections (SPEC-07)
(outcome NAME (VALUE …) DECIDED-WHEN)          ; what a run does to one thing, and where it must be decided
(clause ID@HASH CONDITION (OUTCOME VALUE) …)   ; a requirement: its condition implies those values
(not-modelled ID@HASH "reason")                ; a requirement left out of the model, and why (SPEC-15)
(waive gap OUTCOME WHERE "reason")             ; a gap the model accepts, only where WHERE holds (SPEC-21)
(waive redundancy ID@HASH "reason")            ; a clause the model keeps though others cover it (SPEC-21)
```

- A **section** is a heading path, `FILE: Heading › Subheading`, from the level-2 heading down. Every
  requirement directly under a modelled section has one or more clauses or a `not-modelled` mark, never
  both (SPEC-14, SPEC-16).
- A **clause** is a condition over the situation variables (any SMT-LIB Boolean term, usually naming
  `define-fun` helpers) and the outcome values it demands. A requirement with two behaviours (a stop,
  and an exception to it) has a clause for each, with the same reference.
- An **outcome**'s values are symbols; two clauses conflict only where they demand different values of
  the same outcome. `DECIDED-WHEN` is where the requirements must say what happens to it: `false` where
  they make no such claim (an outcome only some requirements speak of, such as what a run says).
- A `not-modelled` mark gives a reason such as "a standalone fact, cannot conflict": what the
  requirement constrains is no outcome of the model (a file's contents, how a service starts).

Conventions the installer's model follows:

- A requirement whose response is an action ("install", "register") has a clause that applies where the
  action changes something: installing what is installed already is meeting it, not a change. The
  model's `…-changes` outcomes let "change nothing" (INST-18, INST-25, INST-103) meet the clauses that
  change something.
- The order of a script's steps is the one the requirements give. A requirement that applies "in a run
  that none of INST-a, INST-b has stopped" says those stops come before it. Where a requirement says
  "up to the first error that stops it" and the requirements give no order, its clause excludes every
  stop the order leaves open.
- "And go on" says that the requirement's own trigger stops nothing. The clause demands no outcome of
  the run's end, since another requirement's stop may still follow.
- A re-run's premise (same arguments, host unchanged since a run with status 0) is a constraint: the
  previous run met the requirements and none of its stops applied.

Encode a requirement as strongly as its text says. A weaker clause (a narrower condition, fewer outcomes)
hides exactly the conflicts the check is for.

## The queries

Each is one Z3 process on the model's SMT-LIB plus the query, stopped after 60 seconds (SPEC-23). The
whole check stops after 10 minutes (SPEC-25). An answer of `unknown` fails the check with the solver's
reason (SPEC-24).

| Finding | Query | Fails with |
|---------|-------|------------|
| Contradiction (SPEC-17) | for each two clauses demanding different values of one outcome: `assert` both conditions; `sat` is a contradiction | both IDs, the outcome, both values, and the situation (`get-value` of every situation variable) |
| Unreachable trigger (SPEC-18) | for each clause: `assert` its condition; `unsat` means no situation satisfies it | the ID |
| Gap (SPEC-19) | for each outcome: `assert` `DECIDED-WHEN` and the negation of every condition of a clause deciding it (and of each waiver's `WHERE`); `sat` is a gap | the outcome and the situation |
| Redundancy (SPEC-20) | for each clause: `assert` its condition and that, for one of its demands, no other clause demanding the same value applies; `unsat` means the others cover it everywhere. Each other clause's condition sits behind a named assertion, so the unsat core names the clauses needed. | the ID and the IDs in the unsat core |

Waivers are allowed for gaps and redundancies only, each with a reason (SPEC-21, SPEC-22), and the check
lists them in its output. A contradiction or an unreachable trigger is fixed in the text (or in a model
that misread it), never waived.

## CI

The `spec` job of `.github/workflows/tests.yml` runs the check's tests and then the check. The `changes`
job (dorny/paths-filter) gates it on a pull request, draft or not, that changes a file under `spec/**` (the requirements, the
models, the check's code and its tests), `pyproject.toml` or `uv.lock` (which pin the solver), or the
workflow itself, and on no other pull request and on no push (SPEC-10). A job
skipped that way counts as passed. A failing check fails the job, and with it the pull request's checks
(SPEC-11).

## Adding an area

1. Name the area's sections in REQUIREMENTS.md's SPEC requirements, as SPEC-09 does for the installer,
   so that what is modelled is itself a requirement.
2. Create the directory `spec/models/<area>/`, with `<area>.smt2` holding its `sections`, its situation variables and constraints, and its
   outcomes, each with where it must be decided, and a `README.md` holding the model's Mermaid state
   diagram.
3. For each requirement of those sections, write its clause(s) or a `not-modelled` mark with a reason;
   `python3 -I spec/check.py --hash ID…` gives the references.
4. Run the check. For each finding, decide whether the model misreads the text (fix the model) or the
   text really has it. A real finding goes to whoever owns the requirements, with the IDs, the example
   situation and the options for rewording. Waive a gap or redundancy only with their agreement and a
   reason.
5. The check picks up every `spec/models/<area>/<area>.smt2` by itself; add a test in `spec/tests/` for the area's
   model as the installer's has.

Every heading of REQUIREMENTS.md and SECURITY.md that directly holds a requirement must be named by a
model or be on the exempt list, `spec/models/exempt.txt`, with a reason; else the check fails, naming
the heading (SPEC-48). An exempt entry for a heading its file does not have, for one a model names, or
with no reason fails the check, naming the entry (SPEC-49): when a model comes to name a heading, remove
its entry. The rule runs when the check runs on every model (no model given on the command line).
