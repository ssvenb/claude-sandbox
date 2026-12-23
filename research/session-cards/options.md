**Feasibility:** not doable (ASM-39 refuted as worded: the no-JS `interestfor` way works only in Chromium; the `showPopover()` JS hook, [lab/039-popover-hint](../../lab/039-popover-hint/) works in Chromium, Firefox and WebKit, so option B stays feasible with that hook)

# Options and recommendation

| Option | At rest on the card | Moves away | Requirements to change | Text at rest |
|---|---|---|---|---|
| **A. Keep PR #497** | Chips, 2-line title, 2-line "doing", 140 px | Nothing | none | most (rejected by the user) |
| **B. Two lines + icons + hover card** (recommended) | Status dot, **1-line title**, Stop/Delete icons; **1 muted line of "doing"**; a row of icon badges (PR icon with count, server lamp, VM icon, orchestrator icon), and on group runs `project · branch` in one muted mono line; about 80–90 px | Role, "by orchestrator N", full title, full "doing", item names → a hover/focus card (popover) | **WEB-310** (show the whole text in a hover card on pointer *or focus*, not "when the pointer rests"); **VM-72** (a VM icon badge, its label in the hover card); a new requirement for the hover card and icon badges. WEB-32, 308, 309, 311 and 168 stay as they are. | about 1/3 |
| **C. Title only** | Status dot and 1-line title | "doing" → hover card or chat | **WEB-32** (no longer says what it is doing), VM-72, WEB-310 | least |
| **D. Expand on hover** | as B | The card grows over its neighbours on hover/focus | WEB-310, VM-72, and WEB-309 (wording, since the height still changes visibly). Overlap in the sideways-scrolling band (WEB-170) is awkward. | as B |
| **E. User-chosen properties (as Linear)** | as B by default, with a menu to switch properties on | — | as B, plus a new setting requirement | variable |

## Recommendation: B

- **Why:** it cuts the text at rest by about two thirds and keeps WEB-32's two facts and WEB-308. It drops the `title` tooltips that keyboard and touch users cannot reach (S5). It needs no new dependency: the web UI already uses the Popover API (S2).
- **Trade-offs:** icon badges need learning, so each has an `aria-label` and its name in the hover card. A one-line "doing" hides more, but the hover card and the chat (WEB-311) show it in full. Two requirements need rewording, by the user's decision.
- **Feasibility of B:** ASM-39 was refuted as worded (lab/039-popover-hint): `interestfor` works only in Chromium, so B needs the small `showPopover()` JS hook, which passed in Chromium, Firefox and WebKit. B stays feasible with it.
- **Open:** touch, screen readers, hover delay and outside-click/Escape for the hook are untested; the card does not follow a row scrolled while it is open (anchor positioning or re-placing on scroll); whether the role should stay visible (it tells orchestrators from workers at a glance; one small icon could keep it); screenshots of the PR and of a mock-up of B were not taken.
