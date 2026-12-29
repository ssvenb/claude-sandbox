# CA certificates

Installs extra CA certificates into the container's trust store, such as the root of a corporate proxy that opens TLS, so that HTTPS from inside the sandbox verifies as it does on this machine.

Switched on for the whole sandbox (`"plugins": {"ca-certs": {"enabled": true}}` in the settings, `settings.json`), so for every project. It installs what you added to this machine by hand: each file in `/usr/local/share/ca-certificates` and the directories in it, PEM or DER, 512 KiB
together at most. A file that is no certificate is left out, with one warning that names each.

- **Run `./install.sh` again** after you changed something there: the sandbox has the certificates as they were at its last run.
- An agent's first sign-in in the web UI builds the agent's image without any plugin, and so without these certificates. Behind such a proxy start a first session with a token as the agent's authentication.
