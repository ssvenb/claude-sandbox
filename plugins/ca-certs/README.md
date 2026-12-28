# CA certificates

Installs extra CA certificates into the container's trust store, such as the root of a corporate proxy that opens TLS, so that HTTPS from inside the sandbox verifies as it does on this machine.

Switched on per project (`"plugins": {"ca-certs": {"enabled": true}}` in the project's file). Which directory the certificates are in is this machine's setting, for every project
(`settings.json`): `dir`, with PEM or DER files; by default the system's store. A file that is no certificate is left out, with one warning that names each.

- After changing `dir`, run `./install.sh` again: the sandbox sees of your home only what that mounted, and a run that needs the directory is refused until then.
- An agent's first sign-in in the web UI builds the agent's image without any plugin, and so without these certificates. Behind such a proxy sign in with the agent's own program on this
  machine, or start a first session with a token as the agent's authentication.
