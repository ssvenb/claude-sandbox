# Security requirements of `drivers/web`

What the web driver and the containers in front of it shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Who can open the web UI

- **INST-109** The stack shall publish the web UI in exactly one of these ways, at port 8787 or the one that `--port N` gives:

| Given | At | Login |
|---|---|---|
| neither option | the host's loopback | none |
| `--bind HOST` | HOST alone | none |
| `--sign-in HOST` | every address of the host; over HTTPS alone where `--tls-cert FILE` and `--tls-key FILE` are given | oauth-proxy's |

- **SEC-130** The driver's README shall say who can start sandboxes as the user without a login: on loopback every user of the machine, with `--bind HOST` whoever reaches HOST, the agents' containers among them, and that Docker publishes a port past the rules of the host's own firewall.
- **WEB-17** oauth-proxy shall let in only accounts of the one email domain that `--sign-in-domain` names, `levatioai.com` where it is not given.
- **SEC-77** Where `--sign-in-flag=--NAME[=VALUE]` is given, oauth-proxy shall run with that flag; if NAME is none of `cookie-expire`, `cookie-refresh`, `prompt`, `banner`, `footer`, `reverse-proxy`, `request-logging`, `auth-logging`, `standard-logging` and `silence-ping-logging`, then install.sh shall stop, naming it, with exit status 1, before it changes anything.

## Requests

- **WEB-242** The web driver shall take as the web UI's names `localhost`, every IP address written in numbers, the HOST of `--bind` or `--sign-in`, and each NAME that `--allow-host NAME` gives.
- **SEC-75** If a request's Host, without its port, is neither one of the web UI's names nor a sidecar's under one of them, or it has an `Origin` with another Host than its own (for a sidecar: than one of the same run's), then the web driver shall answer it with 403 and do nothing.
- **SEC-112** If a request's Host has the form of a sidecar's name and the run has no such sidecar that is ready, then the web driver shall answer it with 502, never with a page or an answer of the web UI's own.
- **WEB-22** When the web driver relays a request to a sidecar, it shall take out every cookie whose name begins with `_oauth2_proxy`, so that nothing in the sidecar can sign in as the user.
- **WEB-342** While the container that a request is to be passed on to is gone, oauth-proxy, nginx and the web driver shall answer with 502 and ask no name server outside Docker for its name, so that no request goes, with its cookies, to whoever answers there.
- **SEC-85** The UI web server shall hand out each page with a content policy that lets it load nothing from, and connect to nothing at, another address than the web UI's own.
