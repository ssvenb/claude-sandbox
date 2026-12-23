**Feasibility:** no assumptions

# What the requirements fix on a card

| ID | Says (abridged) | Room it leaves |
|---|---|---|
| WEB-31 | A window for each running session, under its group, project and branch | The headings already say project and branch, so the card need not repeat them. |
| WEB-32 | The window says what it was asked and what it is doing, with a stop button at the top right | Both must stay visible. Nothing fixes how many lines either takes. |
| WEB-308 | The orchestrators band shows the project and branch on a group run's window | Must stay on the card itself, but could be one muted line instead of two pills. |
| WEB-168 | An ended run is greyed out, with **Resume** in place of Stop | No constraint on text. |
| WEB-170 | The orchestrators band is one row that scrolls sideways | No constraint on text. |
| VM-72 | A **VM** chip with a server icon on the session card | Fixes a *chip* with a label. An icon alone needs VM-72 reworded. |
| WEB-309 (PR) | Every window has one and the same height | A smaller fixed height is fine. |
| WEB-310 (PR) | Cut-off text gets an ellipsis, with the whole text "when the pointer rests on it" | Mouse only, which in the PR means `title` (S1). MDN calls `title` inaccessible to keyboard and touch users (S5). |
| WEB-311 (PR) | A click anywhere on the window opens the session | No constraint on text. |

**Fact:** the PR's card stacks a chip row (role, "by orchestrator N", project, branch, items), the title (up to 2 lines) and "doing" (up to 2 lines) in 140 px (S1). Confidence: high.

**Inference:** "by orchestrator N" and the role are the chips no requirement asks for on the card. Of the chips, only VM-72 and WEB-308 are required. Confidence: high.
