# Rules for editing the project documents

- Edit `CLAUDE.md` and `ARCHITECTURE.md` only when the user explicitly asks for it.
- Edit `REQUIREMENTS.md` and `SECURITY.md` only:
  - to add a new requirement (a request for new behaviour counts as asking for this), or
  - to resolve a contradiction between requirements, once the user has said how. When you find
    one, name both sides and ask the user which wins before changing anything.

# Rules for the web UI

- The web UI (`web/src`, and the plugins' and agents' web parts: `plugins/*/web`, `agents/*/web`)
  uses no native browser popups (`alert()`, `confirm()`, `prompt()`): confirmations and messages are
  shown in the UI itself (`ask()` and `notify()` of `web/src/lib/notices.ts`, shown by
  `<Notices />`). The sole exception is the information shown after a server update
  (`SyncButton.tsx`, after `syncServer()`), which may stay a native popup.
