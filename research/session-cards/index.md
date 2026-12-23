**Feasibility:** not doable (ASM-39 refuted as worded: the no-JS `interestfor` way works only in Chromium; the `showPopover()` JS hook, [lab/039-popover-hint](../../lab/039-popover-hint/) works in Chromium, Firefox and WebKit, so option B stays feasible with that hook)

# Session cards: compact design

Question: how to keep the dashboard's session windows clean with much less text, within the requirements. Status: analysis done (2026-12-20). Recommendation: option B. Nothing in `spec/` was changed.

- [plan.md](plan.md): question, constraints, criteria
- [findings/01-requirements.md](findings/01-requirements.md): what each requirement fixes on a card
- [findings/02-patterns.md](findings/02-patterns.md): how other boards keep cards compact, and what the browser offers
- [options.md](options.md): options A–E, the requirements each touches, and the recommendation
- [sources.md](sources.md)
