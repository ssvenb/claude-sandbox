# The requirements' formal model

How the requirements are checked for consistency. What the sandbox must do is in [REQUIREMENTS.md](REQUIREMENTS.md)
and [SECURITY.md](SECURITY.md); what this check must do, in REQUIREMENTS.md's section
[The requirements' formal model](REQUIREMENTS.md#the-requirements-formal-model) (SPEC-01..SPEC-23); how
the sandbox is built, in [ARCHITECTURE.md](ARCHITECTURE.md).
[spec/test_spec.py](spec/test_spec.py) holds the models to the requirements' text.

## Rules

1. **The requirements' meaning lives in the model alone** (`spec/<area>/*.tla`, TLA+). The glue (`spec/*.py`) reads the markdown, hashes, runs TLC and reports; it decides nothing about what a requirement means. The model names no code of the sandbox, so it outlives a change of the languages the sandbox is written in.
2. **Every clause names its requirement as `ID@HASH`.** Every requirement in a modelled section has a clause or an `@unmodelled` mark with its reason.
3. **A requirement and its clause change in one pull request.** The hash fails CI otherwise. A contradiction the model finds is fixed in the text, with the user, never by bending the model.

## What it is

What the requirements in REQUIREMENTS.md and SECURITY.md say, for selected areas, as a model that
TLC checks for contradictions, unreachable triggers, gaps and redundancy (SPEC-01..SPEC-23). It
represents the specification, not the system: it tests no code. The markdown stays the source of
truth; the model follows it.

```
 REQUIREMENTS.md, SECURITY.md ─── text of each requirement ── normalized, hashed (SPEC-01..03)
                                                                    │ ID@HASH
 spec/<area>/<Module>.tla ─── @section, @req, @unmodelled, @waive, @assume ──► spec/test_spec.py
   clauses, outcomes, steps, bounds (spec/<area>/<Module>.cfg)                    │ drift checks
                                                                                  ▼
                                                    TLC (tla2tools.jar, pinned) ──► findings by ID
```

| Path | What |
|---|---|
| `spec/<area>/<Module>.tla` | an area's model: the sections it covers, a clause per requirement, the outcomes, the domain's assumptions, the steps |
| `spec/<area>/<Module>.cfg` | TLC's configuration: the constants that bound the model |
| `spec/requirements.py` | reads the markdown: each requirement's ID, text, normalized text and hash (SPEC-01..SPEC-03); step 2's test links reuse it |
| `spec/test_spec.py` | the glue: holds each model to the text (SPEC-05, SPEC-08, SPEC-12..SPEC-16, SPEC-22), runs TLC within its time limit (SPEC-23) and names its findings by ID (SPEC-17..SPEC-21) |

The installer's model, the pilot, is `spec/installer/Installer.tla` (SPEC-09).

## A requirement's hash

A requirement's text is the words after its ID on its bullet line, plus the content of a fenced code
block right after it (INST-39's JSON); an indented note under the bullet is not part of it. The
text is put in Unicode NFC, each run of whitespace becomes one space, none is left at either end, and
the hash is the first 12 lowercase hex digits of the SHA-256 of that, in UTF-8. Nothing else is
normalized: markup stays as written, so a changed link or backtick changes the hash (SPEC-02). A reference is `ID@HASH` (`INST-25@3f9a1c2b7d10`).

The definition is language-neutral on purpose: step 2 links tests to requirements the same way
(`@pytest.mark.req("INST-25@3f9a1c2b7d10")`, and a vitest helper taking the same string), and a link
whose hash is no longer its requirement's is suspect. A reader in another language implements the
three steps above; `spec/test_spec.py` keeps texts with their known hashes, which such a reader's
tests reuse, so the readers cannot drift apart.

## How a model is written

The glue reads annotations: TLA+ comments, one per line, in the module.

| Annotation | Means |
|---|---|
| `\* @section REQUIREMENTS.md: Installation and running › install-host.sh` | a modelled section, by file and heading path; every requirement under it, subsections included, needs a clause or a mark |
| `\* @req INST-25@3f9a1c2b7d10` | the definition right below, named after the ID (`INST_25 ==`), is that requirement's clause |
| `\* @unmodelled INST-76@<hash>: a standalone fact, cannot conflict` | the requirement is left out of the model, for that reason |
| `\* @waive redundant INST-62@<hash>: <reason>` | a redundancy that is meant (SPEC-21) |
| `\* @waive gap <Outcome>: <reason>` | situations where an outcome may stay undecided, above the condition that excludes them from `MustDecide` (SPEC-21) |
| `\* @assume <Name>: <reason>` | a fact about the domain, not a requirement, so with no ID (installing the Sysbox package restarts Docker); the glue lists every one on each run |

The model's parts:

- **The state** is a situation, in small finite domains: the host (containers running, systemd, a
  user session, polkit, python3, NAME's home, the build cache daemon.json keeps), the checkout (its
  directory, its content), install.sh's environment, what the installers left (the environment
  file's lines, the units and their commands, the launchers, daemon.json, Sysbox, project files),
  and the last step with the demands its clauses made.
- **The steps** (`Next`) are what happens to a host: a run of install.sh or install-host.sh with
  arguments from the bounded domain, a host service starting, and a change between runs (containers
  start or stop, the environment changes, the checkout moves or is pulled).
- **A clause** is a record: `applies`, its requirement's When (the step), While (a state), Where (an
  argument or feature) and If (an unwanted condition) as one predicate of the step; and `demands`,
  a set of `[outcome |-> o, value |-> v]`. Outcomes are abstract named values (`envFileWritten`,
  `unitRestarted`, `daemonJsonChanged`, `exitStatus`), never code. A step's outcome is the value its
  demands agree on.
- **The checks** are TLA+ definitions over the recorded demands: `NoContradiction` (no two applying
  clauses demand different values of an outcome, SPEC-17) and `Decided` (every outcome
  `MustDecide` names for the step is demanded, SPEC-19) are invariants. `Applies(id)` (SPEC-18) and
  `Adds(id)` (a demand of the clause no other applying clause makes, SPEC-20) are witnesses: for
  each clause the glue writes a wrapper module that asks TLC for the invariants `~Applies(id)` and
  `~Adds(id)`, and runs TLC with `-continue`. A clause whose invariant TLC never breaks is
  unreachable or redundant.
- **The bounds** are the `.cfg`'s constants and a state constraint on a behaviour's length (the
  pilot: a run, a change, a run again). TLC explores every state within them (SPEC-06).

On a finding the glue names its kind, the requirement IDs (taken from the demands TLC printed), the
outcome and the values first, then TLC's trace: the situation and the steps that reach it.

## In CI

The `spec` job of `.github/workflows/tests.yml` runs when REQUIREMENTS.md, SECURITY.md, `spec/**` or
the workflow changes (SPEC-10). It sets up Java, downloads `tla2tools.jar` of a pinned TLC release,
checks it against the SHA-256 pinned beside the version in the workflow, and runs
`uv run pytest -q -rs spec` with `TLA2TOOLS_JAR` pointing at it. The glue stops TLC after 10 minutes
and fails, asking for smaller bounds (SPEC-23). Without the jar the TLC tests fail
rather than skip, so the job cannot pass without checking. `spec/test_spec.py` is written like
`tests/test_architecture.py`: its docstring states the rules, each test names one in a sentence, and
a test shows that a break of each rule (a stale hash, an unknown ID, a missing clause, a seeded
contradiction) would be reported.

## Adding an area

1. Write `spec/<area>/<Module>.tla` and its `.cfg`, with an `@section` line for each heading it covers.
2. Give each requirement under those headings a clause, or an `@unmodelled` mark with its reason.
   Declare the outcomes, `MustDecide`, the assumptions and the bounds.
3. Add a requirement naming the area's sections, as SPEC-09 does for the installer.
4. Run the check. Every contradiction, unreachable trigger, gap or redundancy it finds is put to the
   user and fixed in the text; only a gap or redundancy that is meant gets a waiver.

The glue finds every `spec/*/*.tla` itself: neither it nor the workflow changes for a new area.
