# Rules for editing the project documents

- Edit `CLAUDE.md` and `ARCHITECTURE.md` only when the user explicitly asks for it.
- Edit `REQUIREMENTS.md` and `SECURITY.md` only:
  - to add a new requirement (a request for new behaviour counts as asking for this), or
  - to resolve a contradiction between requirements, once the user has said how. When you find
    one, name both sides and ask the user which wins before changing anything.

# Rules for migrations

- Migration code does not go into the product: not into `install.sh`, `install-host.sh`, the services
  or the drivers.
- What a change needs to move an existing installation over (removing old systemd units, timers and
  launchers, ending what an earlier version left running, moving or removing old directories and
  files) goes into one migration script at the repository's root. It says in its head which versions
  it migrates from and to, is safe to run twice, and is deleted from the repository once the
  migration is done. Future migrations do the same.

# Rules for changes

- A change touches only the component it belongs to and no other, not even a comment there: a change
  in another component sets off CI runs that are not needed.
- KEEP IT SIMPLE. If a change adds more logic than agreed, ask before implementation.
- All existing requirements are not fixed and can be removed or simplified if they make a change
  more complex. Just ask and we will work it out together.
