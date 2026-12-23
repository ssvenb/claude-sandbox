---
tests: [ASM-39]
verdict: refuted
---
# 039 — `popover="hint"` + `interestfor` without JS in three engines

**Assumption (ASM-39)**, from [research/assumptions.md](../../research/assumptions.md) /
[session-cards/findings/02-patterns.md](../../research/session-cards/findings/02-patterns.md):
"A `popover="hint"` card opened by `interestfor` on a session window shows on pointer hover and on keyboard
focus in current Chrome, Firefox and Safari without JS; where not, `showPopover()` on pointerenter/focus does."

**Hypothesis (can fail):** in Chromium, Firefox and WebKit, a `<button interestfor=p>` opens `<div id=p popover=hint>`
on hover and on keyboard focus, closes on leave/blur, shifts no layout, and is not clipped by an
`overflow-x:auto` row. Fallback part: `showPopover()`/`hidePopover()` on pointerenter/focusin (pointerleave/focusout) does all that in all three.

**Confirmed** if the declarative way passes every check in all three engines; **refuted** if it fails in any
(then the fallback part is judged separately). **Timebox:** 1 h.

## Setup
`page.html`: a 300 px row with `overflow-x:auto` holding three compact `<button>` cards (ellipsis), each with
`interestfor`; three `popover=hint` cards placed with `position-area` (anchor positioning). `?js=1` removes
`interestfor` and wires the JS fallback (which places the card with `position:fixed` from `getBoundingClientRect()`).
`test.mjs` (Playwright 1.66.1) scrolls the row, hovers card 2, moves away, Shift+Tabs onto card 3, Tabs away,
waiting 1.2 s after each step (beyond the default interest delays); "not clipped" = the popover is the topmost
element at its centre, at full width, and reaches below the row's bottom edge. Dialogs are logged as errors (none).
Ran in `mcr.microsoft.com/playwright:v1.66.1-noble` (digest pinned in `run.sh`), headless, 2026-12-20:
Chromium 161.0.8219.4, Firefox 162.0.1, WebKit 27.2. Run: `./run.sh` (needs Docker).

## Results (observed, `results/*.json`)
| engine | mode | hover opens | leave closes | focus opens | blur closes | no layout shift | not clipped |
|---|---|---|---|---|---|---|---|
| Chromium 161 | declarative | yes | yes | yes | yes | yes | yes |
| Chromium 161 | JS | yes | yes | yes | yes | yes | yes |
| Firefox 162 | declarative | **no** | (never opened) | **no** | — | yes | — |
| Firefox 162 | JS | yes | yes | yes | yes | yes | yes |
| WebKit 27.2 | declarative | **no** | (never opened) | **no** | — | yes | — |
| WebKit 27.2 | JS | yes | yes | yes | yes | yes | yes |

Feature probe: all three support `popover` and `popover="hint"`; only Chromium has `interestForElement`
(i.e. `interestfor`).

## Verdict
**Refuted** for the no-JS part: confirmed in Chromium, refuted in Firefox and WebKit (`interestfor` absent).
The fallback part holds: `showPopover()` on pointerenter/focusin opens and closes the card in all three,
without layout shift, and the top-layer card escapes the `overflow-x:auto` row.

## Limits
Headless Playwright builds, not branded Chrome/Firefox/Safari; Playwright's WebKit is close to, not equal to, Safari.
Synthetic mouse and keyboard. Hint stacking/light-dismiss, touch, screen readers and hover delay feel were not tested.
Fallback positioning used fixed coordinates computed once on open (it does not follow a scroll while open).

## Implications (inference)
Option B stays viable without a dependency, but it needs the small JS hook in every browser in use, not as an
edge case: `popover="hint"` + `showPopover()`/`hidePopover()` on pointerenter/focusin and pointerleave/focusout,
placed from `getBoundingClientRect()` (or CSS anchor positioning where supported). `interestfor` can be kept as
progressive enhancement only if the hook skips when `'interestForElement' in HTMLButtonElement.prototype`;
simpler is to use the hook everywhere, which behaved identically in Chromium.
