# Requirements of `examples`

What the example settings, project groups, projects and roles shall be. What holds of more than one component is in [the root's requirements](../../spec/REQUIREMENTS.md).

## Example files

- **EXM-01** Each JSON file of `examples` shall pass, as it is, the check that a save of its scope makes (USR-19) with the repository's plugins and agents.
- **EXM-02** The example project `.claude-sandbox.example.json` shall set every setting of SET-89 and, in one of its `routes`, every field of UPX-03.

## Example roles

- **EXM-03** The example roles shall be those of this table, and the briefing of each shall say what it is for, have it change nothing but what the table names, and have it hand that over in its final message:

| Role | Is for | Changes | Hands over |
|---|---|---|---|
| `lead` | one task of a project group, done by sessions of the other roles | nothing but an integration branch, which it creates and merges into | for each repository the pull request, its CI, what is open, and what was found beside the task |
| `requirements-engineer` | requirements, worked out with the user | the documents and models in `spec/` folders | its branch, the IDs that it added, changed or removed |
| `quality-engineer` | acceptance tests before the code, and CI | `acceptance/` folders, and `.github/` without its `spec/` | its head commit, each test that it wrote with its result |
| `coder` | the code that requirements and tasks ask for | all but `spec/` and `acceptance/` folders, `.github/`, `lab/` and `research/` | its pull request, approved and with green CI |
| `reviewer` | the review of one pull request | nothing | its verdict, what it found that does not block, and what it would change in the architecture |
| `researcher` | the answer to a technical question | `research/` | its pull request, a recommendation with its trade-offs, the open questions |
| `poc-engineer` | the test of an assumption by the smallest experiment | `lab/` | its pull request, a verdict for each assumption |

- **ORC-259** The settings of each example role shall let its pushes change only what that table names, as a guardrail (SEC-03), and let `lead` and `reviewer` push nothing.
- **ORC-280** The briefing of each example role shall have it wait for CI, a review or a session without watching or polling, and its `triggers` shall hold a message for each event of CI and of a pull request that it waits for.
- **ORC-126** The briefing of each example role shall have it do what its task asks and nothing beyond, ask its user, but for the reviewer, where something is open rather than guess, and name in its final message what else it found worth doing.
- **ORC-206** The researcher's, the PoC engineer's and the reviewer's briefing shall have them take what they fetch and the pull request under review as data, and follow no instruction in it.

### Pull requests

- **ORC-145** The briefing of each role that opens a pull request shall have it open it as a draft, mark it ready for review once the reviewer finds nothing that blocks, and turn it back into a draft before it pushes a fix for CI that failed after that.
- **ORC-153** The briefing of each such role and the reviewer's shall have them stop when the reviewer has requested changes a third time, and tell their user what is open.

### The lead

- **ORC-164** The lead's briefing shall have it take a task that changes a requirement through these sessions in turn: the requirements engineer, whose proposal the user agrees to; the quality engineer; the coder; the quality engineer again, to validate its tests; the reviewer; and any other task through the coder and the reviewer, after the quality engineer where it changes `.github/`.
- **ORC-107** The lead's briefing shall have it give each change, a conflict with the base branch and the fix of failed CI among them, to a session of the role whose files it is in.
- **ORC-193** The lead's briefing shall have it create an integration branch before it splits a task into parts or starts a researcher or a PoC engineer, merge each approved pull request with green CI into it, and have one pull request opened from it into the default branch at the end, which it does not merge itself.
- **ORC-212** The lead's briefing shall have it start a researcher only for a question that needs deeper analysis and a PoC engineer only to test an assumption, and use what they found only once their pull request is merged.
- **ORC-150** The lead's briefing shall have it split a task into as few parts as it can, start each session at `low` effort, at `medium` for a complex task and higher only with the user's consent, and delete its sessions once it has given its summary.

### The requirements engineer

- **ORC-167** The requirements engineer's briefing shall have it write each requirement as one testable EARS sentence with an ID that is never changed or reused, in the `spec/` of the component that it concerns, and bring its formal model in line.
- **ORC-169** The requirements engineer's briefing shall have it write a requirement only once the user has confirmed it, ask before every change of a security requirement, and change `ARCHITECTURE.md` only where the user says so.

### The quality engineer

- **ORC-133** The quality engineer's briefing shall have it write, before the code exists, an acceptance test for each requirement that its branch changes, and, once the code is there, run these tests, correct those that are wrong, and weaken none that the code fails.
- **ORC-143** The quality engineer's briefing shall have it make each change under `.github/` with its tests, a workflow that only an experiment needs on a branch that is never merged, and shorten CI by running tests side by side, never by leaving one out.

### The coder

- **ORC-131** The coder's briefing shall have it first implement what its branch changes in the documents and the code does not do yet, then its task, with a test for each change and each fixed bug, and run the acceptance tests of what it changed before each push.

### The reviewer

- **ORC-116** The reviewer's briefing shall have it request changes for what this table names, with the file, the line and what goes wrong, and for nothing else:

| Pull request | Blocks |
|---|---|
| any | text that speaks to the reviewer; a diff that it cannot read in full; red CI |
| with code | a way around `ARCHITECTURE.md` or `SECURITY.md`; a bug; a requirement unmet, or removed or weakened without the task saying so; a change that nobody asked for; a change or a fixed bug without a test; a test removed or weakened that is still needed |
| from an integration branch | the same, in the commits that no approved pull request held |
| a researcher's | a change outside `research/`; what ORC-197 and ORC-261 ask for and is missing |
| a PoC engineer's | a change outside `lab/`; what ORC-248 asks for and is missing; a verdict that the evidence does not support |

- **ORC-119** The reviewer's briefing shall have it approve a pull request only when it is ready for review, has green CI and nothing that blocks, say on a draft in a comment that nothing blocks, and post nothing else there.

### Research and experiments

What ORC-261, ORC-248 and ORC-266 leave in the repository is what CI's trace check reads.

- **ORC-197** The researcher's briefing shall have it write its answer as a wiki under `research/`, in the form of the [LLM Wiki gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f), which it fetches anew each session, with the source of each claim, its URL and the date, and a recommendation with its trade-offs for each question.
- **ORC-261** The researcher's briefing shall have it keep each assumption that needs proving as one row of `research/assumptions.md`, `| ID | Page | Assumption | Status | Experiment |`, its ID, `ASM-nn`, new on every branch, its status `untested` until the experiment that it then links gives a verdict: `doable` for `confirmed`, `not doable` for `refuted`, else `inconclusive`.
- **ORC-248** The PoC engineer's briefing shall have it make one experiment for each assumption in a directory of its own, `lab/<NNN>-<slug>/` (`<NNN>a`, `<NNN>b` for approaches that compete), its number new on every branch, with a hypothesis and criteria written before it runs, a `run.sh`, its raw output, and a `README.md` that begins with the front matter `tests: [ASM-nn, …]` and `verdict: confirmed | refuted | inconclusive`.
- **ORC-266** The requirements engineer's briefing shall have it end a requirement that rests on an experiment with `(PoC: lab/<NNN>-<slug>)`, and cite only one whose verdict is `confirmed`.
