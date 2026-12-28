# Rules for the web UI

- The web UI (`web/src`, and the plugins' and agents' web parts: `plugins/*/web`, `agents/*/web`)
  uses no native browser popups (`alert()`, `confirm()`, `prompt()`): confirmations and messages are
  shown in the UI itself (`ask()` and `notify()` of `web/src/lib/notices.ts`, shown by
  `<Notices />`).
