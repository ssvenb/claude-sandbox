# Requirements of `drivers/web`

What stands between the browser and the gateway: oauth-proxy, where a sign-in is configured, nginx, the UI web server and the web driver. What holds of more than one component is in
[the root's requirements](../../../spec/REQUIREMENTS.md); what the user sees is in [web](../../../web/spec/REQUIREMENTS.md).

## The containers

- **STK-42** The web driver's manifest shall declare oauth-proxy, nginx and the UI web server beside the web driver's own container, and `--skip web` shall leave out all four.
- **WEB-340** nginx shall pass each request under a sidecar's name (WEB-330) or for a path under `/api` on to the web driver and every other to the UI web server, which has the pages and their files alone, each request and answer as it comes, streams and WebSockets included.

## Sign-in

- **WEB-15** Where `--sign-in HOST` is given, oauth2-proxy shall stand before nginx with Google's sign-in, its client and its cookie's key being what `OAUTH2_PROXY_CLIENT_ID`, `OAUTH2_PROXY_CLIENT_SECRET` and `OAUTH2_PROXY_COOKIE_SECRET` hold in install.sh's environment or, where unset, held at an earlier run.
- **WEB-20** While a sign-in is configured, each sidecar's name under HOST (WEB-330) shall be behind the same sign-in, which the user makes once for all of them.
- **WEB-247** If `--bind` is given beside `--sign-in`, another option of the sign-in without it, one of `--tls-cert` and `--tls-key` without the other, or no value for a variable of WEB-15, or if a file cannot be read or the HOST of `--bind` is no address of the machine, then install.sh shall stop, naming it, before it changes anything.
- **WEB-18** The driver's README shall say how to make the OAuth client at Google (type *Web application*, redirect URI `https://HOST/oauth2/callback`), that `*.HOST` has to lead to the machine and be in the certificate, and that without `--tls-cert` a TLS proxy of the user's has to stand in front.

## The API

- **WEB-36** The web driver shall keep nothing of its own: when its container has been started anew, each open page shall go on without a reload.
- **WEB-346** When a page opens a WebSocket at `/api/sessions/<id>/events`, the web driver shall send the conversation so far and then each later event once and in order, and a ping at least every 15 s; if there is no such session, then it shall close it with the code 4404.
- **WEB-232** While a page that shows a project is open, the web driver shall watch the project's view and send the page each change of it, and stop within 15 s after the last such page was closed.

## Demos and editors

- **WEB-330** When a request's Host is `<run ID>-<sidecar>.<name>`, its name one of the web UI's (WEB-242), the web driver shall relay it, WebSockets included and its Host unchanged, through the gateway to the sidecar of that name of that run, if it serves `user`.
- **WEB-331** Where `--bind HOST` is given, the stack shall publish 32 further ports at HOST, 17840 to 17871, and the web driver shall give each sidecar that serves `user` one of them as it starts, so that it can be opened from another machine without a name for it.
