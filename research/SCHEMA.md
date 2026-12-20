**Feasibility:** no assumptions

# Schema of this research wiki

This directory is an LLM wiki in the sense of Andrej Karpathy's "LLM Wiki" pattern
(https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f, accessed 2026-12-20). An agent
writes and maintains it, and people read it. It holds research only. Nothing here is a requirement
or an architecture rule: those live in `spec/`, and change only as `CLAUDE.md` says.

## Layers

- **Raw sources**: the repository's own code and spec at a named commit, the web pages listed in
  each topic's `sources.md` (URL and date accessed), and the experiments' scripts and their verbatim
  output (`<topic>/experiments/`). Never edited after they are recorded. A re-run is a new page or a
  new dated section.
- **The wiki**: the pages under `<topic>/`. They summarise, compare and conclude, and cite the raw
  sources.
- **The schema**: this file.

## Conventions

- One directory per research question (`docker-stack/`, …), each with `index.md` (its catalogue),
  `plan.md` (question, decision, constraints, criteria, method; written before the research),
  `sources.md`, and pages under `findings/` and `experiments/`.
- [index.md](index.md) at the top lists the topics. [log.md](log.md) is append-only, one entry per
  ingest, query or lint, headed `## [YYYY-MM-DD] <kind> | <title>`.
- Every claim cites its source: a repository path (`file:line` at the commit named on the page),
  a requirement or rule ID, an experiment page, or a URL with the date accessed.
- Facts and inference are kept apart: **Fact** (checked against its source), **Inference** (our
  reasoning), and a **Confidence** of high, medium or low on each finding. Open questions and
  contradictions between sources are named as such.
- Every assumption that needs proving has an ID, `ASM-nn`, unique across `research/`, never changed
  or reused, a new one taking the next number not yet used. Each is one row of
  [assumptions.md](assumptions.md) (`| ID | Page | Assumption | Status | Experiment |`), worded so
  that one small experiment can confirm or refute it. Its status (`untested`, `doable`,
  `not doable`, `inconclusive`) changes only on a PoC engineer's verdict under `lab/`, which the row
  links. A topic's own experiments may already settle one; its page says so, and the row stays
  `untested`.
- Every page but `assumptions.md` starts with `**Feasibility:** <flag>`: `no assumptions` where no
  row belongs to it, `doable` where all its rows are `doable`, `not doable` where any is, and `open`
  otherwise.
- Code is quoted in fenced blocks only, never kept as files: the repository's architecture test
  refuses host shell scripts outside the installation (rule 32, INST-100).

## Operations

- **Ingest**: read a source, write or update its pages, update the topic's `index.md`, append to `log.md`.
- **Query**: answer from the pages, and file a good answer back as a page.
- **Lint**: look for contradictions, stale claims (code changed since the commit named),
  orphan pages and missing cross-links, and note each in `log.md`.
