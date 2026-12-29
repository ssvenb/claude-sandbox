# Examples

- `roles/`: example roles, one `*.json` per role (see `roles/README.md` for how to write a briefing).
- `groups/`, `projects/`, `settings.json`: example project groups, projects and settings. Paste one into the JSON view of its sheet in the web UI, or put them together into a file for `run.sh --import` ([its form](../src/interfaces/driver/README.md#the-settings)).

## The workflow of the example roles

End to end, per repository, from the requirements to the merge. The `lead` role runs it: it
narrows the task down with the user, starts each session in this order, hands each one's result to
the next, leaves the review cycle to the coder and the reviewer, and only reads (it files issues for
what lies outside the task). A task that changes no requirement (a bug fix) skips steps 1 and 2: the
coder works on a branch of its own. What such a task changes under `.github/` (outside `.github/spec/`) is the
quality engineer's all the same: it skips step 1 alone. Only where it needs a deeper technical analysis does the lead
also start a `researcher`, which writes an LLM wiki under research/ and takes its pull request
through the same review; only to test assumptions or concepts does it start a `poc-engineer`, which
builds the smallest experiment for each under lab/ and takes its pull request through the same review.
Before the first of either, and before the first session of work it splits into parts, the lead
creates an integration branch on the repository: every pull request of the task there goes into it,
and exactly one final pull request goes from it into the default branch. The roles' briefings in
`roles/` are binding; this overview only sums them up.

```
 1. REQUIREMENTS
+-----------------------+   discusses the task with the user, writes EARS requirements
| requirements-engineer |   (spec/REQUIREMENTS.md, SECURITY.md, models and their state diagrams under spec/models/<area>/;
+-----------------------+   ARCHITECTURE.md only when the user says so)
   |   ^
   |   +-- unclear, incomplete or conflicting --> asks the user (via the lead)
   |
   |  pushes the branch, names the requirement IDs it added or changed; no pull request
   v
 2. ACCEPTANCE TESTS  (on the requirements engineer's branch)
+------------------+   one test per added or changed requirement, through the interface it
| quality-engineer |   names, as a first draft; only **/acceptance/** and .github/**
+------------------+   without .github/spec/**. What is to change under .github/ it makes
   |                   whole: tests of every kind, then the implementation
   |
   |  pushes, hands on its head commit and the tests it wrote
   v
 3. CODE  (same branch)
+-------+   implements the branch's document changes, then the task; makes the
| coder |   acceptance tests pass; unit tests, integration tests only where unit tests
+-------+   cannot check it; never **/acceptance/** or .github/**: where all lies there,
   |        it only opens the pull request and sees it through
   |
   |  opens a DRAFT pull request; CI: unit tests (+ model check)
   |  waits until it is green
   v
 4. VALIDATION  (only where a quality engineer wrote acceptance tests in step 2)
+------------------+   runs its acceptance tests locally against the code; corrects those
| quality-engineer |   that are wrong, weakens none where the code misses the requirement
+------------------+
   |
   +-- the code misses a requirement --> coder fixes, pushes, CI green --> back to 4.
   |
   |  no miss: hands on its head commit and the tests' results
   v
 5. REVIEW  (on the draft; the lead starts the reviewer once the draft's CI is green and no miss is left)
+----------+   reads, never runs; holds the code to spec/; posts only blocking findings;
| reviewer |   stays with the pull request until it approves it
+----------+
   |
   +-- blocking findings --> request changes --> coder fixes, pushes, CI green
   |                                             --> the same reviewer reviews again (5.)
   |
   +-- none ---------------> comments "no blocking finding" (a draft is not approved)
   |                         hands non-blocking findings and architectural proposals
   |                         to the lead, which files them as issues
   v
 6. READY
   coder sees that comment and runs `gh pr ready`
   |
   v
+------------------------------------------------------------+
| CI, integration stage: integration and acceptance tests     |
+------------------------------------------------------------+
   |
   +-- red ---> coder: `gh pr ready --undo`, fixes, pushes --> back to 5.
   |            (counts as a round of requested changes)
   |
   +-- green -> 7. APPROVAL: the reviewer approves the ready pull request
   v
   after 2 rounds of requested changes, coder and reviewer stop:
   the lead asks the user how to go on (it steps in only where the cycle is stuck)
   v
 8. DONE
   with an integration branch: the lead merges the pull request into it; once nothing more is to
   come, a coder opens the one final pull request from it into the default branch, reviewed too
   lead: summary to the user, deletes its sessions
   a person, or the repository's own workflow on approval, merges the pull request into the
   default branch


 OPTIONAL, OUTSIDE THE STEPS ABOVE  (the lead starts them only where the task needs them,
 always on the integration branch, which it creates first: their pull requests go into it)

+------------+   only for a deeper technical analysis: researches the question, writes an
| researcher |   LLM wiki under research/ (its assumptions with ASM IDs in
+------------+   research/assumptions.md); nothing outside research/
   |
   |  opens a DRAFT pull request --> the same review (5. to 7.), by a reviewer of its own
   v
   approved, CI green: the lead merges it into the integration branch and uses its results
   |
   |  assumptions to test (or ones from the user, a task, a design discussion)
   v
+--------------+   once the research it tests is merged there: builds the smallest experiment
| poc-engineer |   per assumption under lab/<NNN>-<slug>/, gives each a verdict:
+--------------+   confirmed, refuted or inconclusive; nothing outside lab/
   |
   |  opens a DRAFT pull request --> the same review (5. to 7.), by a reviewer of its own
   v
   approved, CI green: the lead merges it into the integration branch and hands on its verdicts
   |
   +-- on research/ assumptions --> a researcher (on the integration branch)
   |                                sets their statuses and its pages' Feasibility flags
   |
   +-- confirmed experiments -----> the requirements engineer (1.), on the integration
                                    branch: a requirement that rests on one cites it,
                                    `(PoC: lab/NNN-slug)`
```

## Questions along the way

```
coder ---- question about an acceptance test or .github/ ------> lead ----> quality-engineer
  ^        (a fix or a requested change there too)                                |
  +-------------- answer (and its new head commit, if it changed them) -----------+
                (that commit to the reviewer too, once there is one)

any session ---- other question ----> lead: answers from the task and the documents,
                                      or asks the user and passes the answer on unchanged
```

## What CI runs

Every push runs its stage, whether or not its branch has a pull request; a pull request adds its
own on top.

```
                          every push         pull request,     pull request, ready
                                             draft             (and on `gh pr ready`)
unit tests                changed comps.     -                 changed + dependent comps.
integration tests         -                  -                 changed + dependent comps.
acceptance tests          -                  -                 changed + dependent comps.
model check (spec/)       -                  if spec changed   if spec changed
```
