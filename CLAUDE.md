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
  `<Notices />`).

# Rules for migrations

- Migration code does not go into the product: not into `install.sh`, `install-host.sh`, the services
  or the drivers.
- What a change needs to move an existing installation over (removing old systemd units, timers and
  launchers, ending what an earlier version left running, moving or removing old directories and
  files) goes into one migration script at the repository's root. It says in its head which versions
  it migrates from and to, is safe to run twice, and is deleted from the repository once the
  migration is done. Future migrations do the same.
