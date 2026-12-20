**Feasibility:** open

# How compact cards are done elsewhere, and what the browser offers

- **Fact (S3):** Linear board cards show the title and a few icon-sized properties. Which properties show is the user's choice, and everything else stays on the issue itself. Confidence: high.
- **Fact (S6):** GitHub's Primer truncates with an ellipsis and keeps the full text available, by default as `title`. Confidence: high.
- **Fact (S5):** a `title` tooltip cannot be reached by touch or keyboard. The PR's WEB-310 relies on it (S1). Confidence: high.
- **Fact (S4, S2):** the Popover API is Baseline 2025, and the web UI already uses it for the board menu. `popover="hint"` with `interestfor` opens a hover/focus card without JS, but its browser support was not confirmed (S4 gives none). Confidence: medium.
- **Inference:** a common pattern, seen in GitHub Actions run lists and Vercel deployment lists from general product knowledge (not re-checked against a source here), is one row per item: a status icon, one line of title, one muted line of meta, and details one click away. Confidence: medium.
- **Inference:** a hover card (a popover holding the full title, what it is doing, role, parent and items) that also opens on keyboard focus can replace the `title` tooltips and the cut-off text at once. It needs no library. A small React hook with `showPopover()` on pointerenter/focus is the fallback if `interestfor` is missing (ASM-25). It is not a native popup in the sense of `CLAUDE.md` (alert/confirm/prompt). Confidence: medium.
