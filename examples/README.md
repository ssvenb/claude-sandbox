# Examples

- `roles/`: example roles, one `*.json` per role (see `roles/README.md` for how to write a briefing).
- `groups/`, `projects/`, `settings.json`: example project groups, projects and settings.

## The workflow of the example roles

End to end, per repository, from the requirements to the merge. The `lead` role runs it: it
narrows the task down with the user, starts each session in this order, hands each one's result to
the next, leaves the review cycle to the coder and the reviewer, and only reads (it files issues for
what lies outside the task). A task that changes no requirement (a bug fix) skips steps 1 and 2: the
coder works on a branch of its own. Only where it needs a deeper technical analysis does the lead
also start a `researcher`, which writes an LLM wiki under research/ and takes its pull request
through the same review; only to test assumptions or concepts does it start a `poc-engineer`, which
builds the smallest experiment for each under lab/ and takes its pull request through the same review. The roles' briefings in `roles/` are binding; this overview only
sums them up.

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
| quality-engineer |   names; only **/acceptance/** and .github/**
+------------------+
   |
   |  pushes; CI runs the changed acceptance folders: each test must fail, on an assertion
   |  hands on its head commit, its CI run and the failing tests
   v
 3. CODE  (same branch)
+-------+   implements the branch's document changes, then the task; makes the failing
| coder |   acceptance tests pass; unit tests, integration tests only where unit tests
+-------+   cannot check it; never **/acceptance/** or .github/**
   |
   |  opens a DRAFT pull request; CI: unit tests (+ model check)
   |  waits until it is green
   v
 4. REVIEW  (on the draft; the lead starts the reviewer once the draft's CI is green)
+----------+   reads, never runs; holds the code to spec/; posts only blocking findings;
| reviewer |   stays with the pull request until it approves it
+----------+
   |
   +-- blocking findings --> request changes --> coder fixes, pushes, CI green
   |                                             --> the same reviewer reviews again (4.)
   |
   +-- none ---------------> comments "no blocking finding" (a draft is not approved)
   |                         hands non-blocking findings and architectural proposals
   |                         to the lead, which files them as issues
   v
 5. READY
   coder sees that comment and runs `gh pr ready`
   |
   v
+------------------------------------------------------------+
| CI, integration stage: integration and acceptance tests     |
+------------------------------------------------------------+
   |
   +-- red ---> coder: `gh pr ready --undo`, fixes, pushes --> back to 4.
   |            (counts as a round of requested changes)
   |
   +-- green -> 6. APPROVAL: the reviewer approves the ready pull request
   v
   after 2 rounds of requested changes, coder and reviewer stop:
   the lead asks the user how to go on (it steps in only where the cycle is stuck)
   v
 7. DONE
   lead: summary to the user, deletes its sessions
   a person merges the pull request
```

## Questions along the way

```
coder ---- question about an acceptance test or .github/ ------> lead ----> quality-engineer
  ^                                                                               |
  +-------------- answer (and its new head commit, if it changed them) -----------+

any session ---- other question ----> lead: answers from the task and the documents,
                                      or asks the user and passes the answer on unchanged
```

## What CI runs

Every push runs its stage, whether or not its branch has a pull request; a pull request adds its
own on top.

```
                          every push         pull request,     pull request, ready
                                             draft             (and on `gh pr ready`)
unit tests                changed comps.     -                 -
changed acceptance/       yes                -                 -
integration tests         -                  -                 changed + dependent comps.
acceptance tests          -                  -                 changed + dependent comps.
model check (spec/)       -                  if spec changed   if spec changed
```
