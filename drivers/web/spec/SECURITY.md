# Security requirements of `drivers/web`

What `drivers/web` shall do for security. What holds of more than one component is in [the root's](../../../spec/SECURITY.md).

## Installation and running › install.sh

- **INST-30** Where `--bind HOST` is given to install.sh and the web driver is not skipped, the web UI server shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, run without a login (its `--insecure-no-login`, WEB-14).
- **INST-102** Where `--bind` is not given to install.sh and the web driver is not skipped, the web UI server shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, run without `--insecure-no-login`, whatever an earlier run was given: the web UI is off loopback without a login only while the last run of install.sh that passed its checks was given `--bind`.
- **INST-157** Where `--sign-in HOST` is given to install.sh and the web driver is not skipped, install.sh shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, have the stack publish the sign-in's port alone for the web UI (WEB-337), and the web server's and the web UI server's nowhere, so that no way to the web UI leads past the sign-in.

## Web UI › Network exposure

- **WEB-12** The web UI server shall have no login of its own.
- **WEB-144** By default the stack shall publish the web UI on the host's loopback alone, and a web UI server started from a checkout shall listen on loopback only.
- **WEB-13** If `--bind` is given a name or address that is not loopback (a name that resolves to no address counts as not loopback) without `--insecure-no-login`, then the web UI server shall refuse to start, with an error message naming `./install.sh --sign-in` and `--insecure-no-login`, and exit status 2.
- **WEB-14** Where `--insecure-no-login` is given, the web UI server shall accept a `--bind` address off loopback, letting anyone who can reach it start sandboxes as the user (intended for a network only the user reaches, such as a VPN).
- **SEC-127** The web UI's container shall accept connections only as they come in over the network that it shares with the web server's container alone (NET-10), and listen on no other of its networks, the services' and the runs' among them, so that no container of a run, those that the web UI serves among them, no other container of the stack and no process of the host can open one to the web UI server past the web server and, with `--sign-in`, past the sign-in, whatever address of the web UI's container it uses; while the web UI's container or a demo's is gone, whoever passes requests on to it shall have its name looked up nowhere outside the stack, so that no request, with the cookies it brings, goes to what another resolver answers for that name. (PoC: lab/036-web-relay-run-network)
- **SEC-133** Where `--sign-in` is given, no process of the host and no container but the sign-in's shall be able to open a connection to the web server (NET-11), so that every request that reaches it has passed the sign-in; it shall take none for signed in by a header or a cookie that the request brings.
- **SEC-130** The sandbox shall document who can reach what it publishes on the host (STK-10): the sandbox service's port, every local user of the machine, whom it answers nothing without the key (SEC-97); the web UI by default, every local user of the machine, without a login (WEB-12); with `--bind HOST`, whoever reaches HOST, the agents' and the demos' containers among them, without a login; with `--sign-in`, whoever reaches the machine, but no further than the sign-in; and that Docker publishes a port past the rules of the host's own firewall (`ufw`, say), so that only the address it is published at keeps anybody out; no firewall rule of the sandbox's keeps a local user out, and no token, key or secret of the sandbox shall rest on one.
- **SEC-75** If a request's Host, without its port, is not a name the web UI server accepts (WEB-242, WEB-05, WEB-122, WEB-25), or the request has an `Origin` other than `http://<its Host>` or `https://<its Host>`, then the web UI server shall answer it with 403 without acting on it (a WebSocket: it refuses the WebSocket handshake), but for a request that WEB-22 or WEB-330 relays to a demo or WEB-249 answers; the pages and their files, which the web server hands out whatever the Host (WEB-340), are the same for everybody and hold nothing of the user's.

## Web UI › Google sign-in

- **SEC-77** If `--sign-in-flag` gives install.sh anything other than `--NAME=VALUE` with `NAME` one of `cookie-expire`, `cookie-refresh`, `prompt`, `banner`, `footer`, `reverse-proxy`, `request-logging`, `auth-logging`, `standard-logging` and `silence-ping-logging`, or `--NAME` alone with `NAME` one of the last five, or an `OAUTH2_PROXY_*` variable other than the three of WEB-16 is set in install.sh's environment while `--sign-in` is given, then install.sh shall stop with an error message naming the first such flag or variable, and exit status 1, before it ends a session or changes the stack.

## Web UI › Settings menu › Roles

- **WEB-188** The web UI server shall list a project group's agent's models (WEB-187) with the credential the group's runs use, its `agentProfile`'s `auth`, else the agent's login (SET-52), sending it only to the agent's API's model list (the address that the agent's own `models` command asks), following no redirect from it (a 3xx answer is reported as the list's error, its `Location` never asked), and never to the page.

## Web UI › Demo servers behind sign-in

- **SEC-112** If a request's Host is of the form `<RUN_ID>-<port>.<name>` and names no live demo of a session, then the web UI server shall answer it with 502 (WEB-249), never with a page or the API of its own nor with an answer of another container's, so that a demo's page still open in a browser after its demo has ended is no page of the web UI's own; a web UI server that is itself that demo (WEB-25) aside.
- **WEB-22** While the web UI is behind the sign-in, when a request arrives for a demo's subdomain or for a plugin's page server of a run, the web UI server shall relay it there after removing every cookie whose name begins with `_oauth2_proxy` (the sign-in's, its split parts and its CSRF cookie), so that neither the demo nor what runs behind that server can sign in as the user with them.

## Services › The services' containers

- **SEC-143** Of the sign-in root's program shall take as options (SEC-122) its settings and secrets, of WEB-15, WEB-16, WEB-276 and WEB-338, with no flag for oauth2-proxy but those of SEC-77.
