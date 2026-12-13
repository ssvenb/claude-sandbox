# Examples

- `roles/`: example roles, one `*.json` per role (see `roles/README.md` for how to write a briefing).
- `groups/`, `projects/`, `settings.json`: example project groups, projects and settings.

## The workflow of the example roles

The `lead` role orchestrates one task. Per repository, it starts the other roles' sessions in this
order and hands each one's result to the next. The roles' briefings in `roles/` are binding; this
overview only sums them up.

```
  user
   |  task
   v
+------+   narrows the task down with the user, starts and steers the sessions,
| lead |   only reads; files issues for what lies outside the task
+------+
   |
   | 1. Requirements
   v
+-----------------------+   spec/REQUIREMENTS.md, SECURITY.md, ARCHITECTURE.md (the last only
| requirements-engineer |   when the user says so), models under spec/models/
+-----------------------+   -> pushes a branch, names the requirement IDs; no pull request
   |
   | 2. Acceptance tests (on the requirements engineer's branch)
   v
+-------------------+   **/acceptance/** and .github/workflows/** only
| quality-engineer  |   -> pushes tests that fail on the code as it is;
+-------------------+      hands on its head commit, its CI run and the failing tests
   |
   | 3. Code (same branch)
   v
+-------+   code, unit tests, integration tests only where unit tests cannot check it;
| coder |   never **/acceptance/** or .github/**
+-------+   -> opens a DRAFT pull request; CI: unit tests (+ model check)
   |
   | 4. Review, once the draft's CI is green
   v
+----------+   reads, never runs; posts only blocking findings
| reviewer |
+----------+
   |
   +-- blocking findings ----> request changes --> coder fixes, pushes --> back to 4.
   |                                               (after 2 rounds: lead asks the user)
   |
   +-- none ------------------> comment "no blocking finding" (a draft is not approved)
   |
   | 5. Ready: lead tells the coder; coder runs `gh pr ready`
   v
+--------------------------------------------------------------+
| CI, integration stage: integration and acceptance tests      |
+--------------------------------------------------------------+
   |
   +-- red ---> coder: `gh pr ready --undo`, fixes, pushes --> back to 4.
   |            (counts as a round of requested changes)
   |
   +-- green -> reviewer approves the ready pull request
   v
 lead: summary to the user, deletes its sessions
   |
   v
 a person merges the pull request
```

## Questions along the way

```
coder ---- question about an acceptance test or a workflow ----> lead ----> quality-engineer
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
