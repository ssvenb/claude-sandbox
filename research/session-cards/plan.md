**Feasibility:** no assumptions

# Plan: compact session cards

- **Question:** how should the dashboard's session windows ("cards") be designed so they stay clean and show much less text, while still meeting the requirements?
- **Decision it serves:** what to build in place of the redesign of pull request #497 (branch `claude-code/20261220-b49175`, commit `ce566bb3`), which the user rejected: "It displays too much text on the cards."
- **Constraints:** React 19 and plain CSS, no UI library (`web/package.json` at `10a72b62`); no native browser popups (`CLAUDE.md`); requirements in `spec/REQUIREMENTS.md` (main at `10a72b62`, plus WEB-309..311 from `ce566bb3`), which this research does not change.
- **Criteria:** (1) text visible at rest per card, (2) requirements met or the change named, (3) reachable by keyboard and touch, not only by mouse, (4) no new dependency, (5) effort.
- **Method:** read the PR's code and the requirements; read how established boards keep cards compact; check the browser primitives available; compare options; recommend.
- **Not done:** screenshots of the PR branch were not taken (no running server for that branch in this run).
