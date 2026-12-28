# The web UI's driver

The server behind the pages: it lists the sessions and each project's view, starts and stops sessions, hands on what is typed, and keeps the settings' forms. The pages themselves are
[web](../../web/README.md). `./install.sh` sets it up; `./install.sh --skip web` leaves it out.

## Where it is, and who can reach it

`./install.sh` publishes it in one of three ways, and each run of it goes by its own flags alone. The web UI's settings show, under General, the commands that update the sandbox, with the flags it was last installed with.

- Without a flag the web UI is at `http://127.0.0.1:8787` (`--port N` for another port): every local user of this machine can open it, without a login, and nobody else.
- With `--bind HOST`, a name or an address of this machine's such as a VPN's, it is there and not on loopback, without a login: whoever reaches HOST can start sandboxes as you, the agents' and the demos' containers on this
  machine among them. It takes the ports 17840 to 17871 of that address too, one for each demo while it is live. Where the address comes up only after a boot, the web UI follows it within a minute.
  Names it may be opened by besides are given with `--allow-host NAME`.
- With `--sign-in HOST` it is behind a Google sign-in, for the accounts of one email domain: whoever reaches this machine gets as far as the sign-in, at its port (4180) of every address, and no further: nothing else of the web UI
  is published, not to this machine's own processes either.

A session's demo is reached through it alone: at `http://<RUN_ID>-<port>.localhost:8787/` on loopback, at its own port with `--bind`, behind the same sign-in with `--sign-in`.

## Behind a Google sign-in

It needs an OAuth client of the type *Web application* (Google Cloud Console, Google Auth Platform → Clients) with the redirect URI `https://HOST/oauth2/callback`; with a consent screen of the type *Internal* Google itself keeps out
every account outside your Workspace. Each session's demo is at `https://<RUN_ID>-<port>.HOST/`, so `*.HOST` has to lead here too, by DNS and in the certificate.

```bash
export OAUTH2_PROXY_CLIENT_ID=… OAUTH2_PROXY_CLIENT_SECRET=… OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)
./install.sh --sign-in box.example.com --sign-in-domain example.com --tls-cert box.crt --tls-key box.key   # [--sign-in-port 4180] [--sign-in-flag=--cookie-expire=12h]
```

The sign-in's cookie is for HTTPS alone: without `--tls-cert` and `--tls-key` a TLS proxy of yours has to stand in front. A renewed certificate takes effect with the next `./install.sh`. The client's values and the key are handed
to root's program and lie where root alone reads them. If Google is reached through a proxy, name it with `--env HTTPS_PROXY`: the sign-in's container has the proxy variables in its definition, so whoever may look at that,
which takes root or the `docker` group, reads there a password that the proxy's address holds.

## Its containers and logs

`web` is this server, `web-server` hands out the pages and passes everything else on, `sign-in` is there with `--sign-in`. Each one's lines: `sudo journalctl -t claude-sandbox-<container>`.

From a checkout, for working on it: `drivers/web/serve.sh [--port N]`, once the pages are built (`npm ci && npm run build` in `web`).
