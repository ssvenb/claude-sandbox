# The web UI's pages

One React app, built by Vite into `dist/`: the dashboard, a session's chat, the settings, and a page of a plugin's in a tab of its own. Who hands it out, and where it is reached: [drivers/web](../drivers/web/README.md).

```bash
npm ci                 # once; it installs what the plugins' page parts bring of their own too
npm run dev            # the pages with hot reload, on a server of drivers/web at 127.0.0.1:8787 (drivers/web/serve.sh)
npm run build          # into dist/, which that server hands out
npm run typecheck      # the pages, the plugins' and the agents' page parts, and their tests
npm test -- <files>    # the page tests (vitest), of a plugin or an agent too
npm run api-types      # src/api/schema.ts anew, after a change of drivers/web/api/models.py
```

- **What a plugin or an agent draws** is in its own `web/index.tsx`, bundled at build time; the app knows none of them, only the places they may fill (`src/plugins.ts`). Libraries of its own it brings in a `package.json` with its lock file beside that.
- **Messages and questions** are shown in the page (`ask()` and `notify()` of `src/lib/notices.ts`), never by the browser's own popups.
- **Tests**: `tests/unit` for the components, `tests/e2e` in a real browser on a server of the test's own (Playwright: `uv run playwright install chromium`).
