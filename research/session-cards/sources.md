**Feasibility:** no assumptions

# Sources (accessed 2026-12-20)

- S1 Repository, branch `claude-code/20261220-b49175` at `ce566bb3`: `web/src/components/dashboard/SessionWindow.tsx`, `web/src/styles/dashboard.css`, `spec/REQUIREMENTS.md` (WEB-309..311).
- S2 Repository main at `10a72b62`: `spec/REQUIREMENTS.md`, `web/package.json`, `web/src/components/dashboard/BoardMenu.tsx` (already uses `popoverTarget`), `CLAUDE.md`.
- S3 Linear, Display options: https://linear.app/docs/display-options. Board cards show only the properties the user switches on; the others stay on the issue.
- S4 MDN, Popover API: https://developer.mozilla.org/en-US/docs/Web/API/Popover_API. Baseline 2025. It has the values `auto`, `hint` and `manual`, and interest invokers (`interestfor`) open a popover on hover or focus without JS. The page gives no support status for `hint` or `interestfor`.
- S5 MDN, `title` attribute: https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Global_attributes/title. The `title` tooltip is "highly problematic" for touch, keyboard and assistive-technology users.
- S6 Primer, Truncate: https://primer.style/product/components/truncate/. It shortens text with an ellipsis and keeps the full text in `title`, with optional expand-on-hover.
