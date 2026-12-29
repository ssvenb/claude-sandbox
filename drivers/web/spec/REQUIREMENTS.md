# Requirements of `drivers/web`

What `drivers/web` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Installation and running

### install.sh

- **INST-29** Where `--bind HOST` is given to install.sh and the web driver is not skipped, install.sh shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, have the stack publish the web UI (WEB-336) at HOST (a VPN name, say) rather than on loopback.
- **INST-109** Where neither `--bind` nor `--sign-in` is given to install.sh and the web driver is not skipped, install.sh shall, in a run without `--help` that none of INST-21, INST-53, INST-59, INST-60, INST-61 has stopped, have the stack publish the web UI on loopback.
- **INST-164** If `--port` is given to install.sh beside `--sign-in`, then install.sh shall ignore it and go on, warning that with the sign-in the web UI is published at the sign-in's port alone (WEB-337).

Whether the web UI runs without a login or behind the sign-in is in [SECURITY.md](../../../spec/SECURITY.md) (INST-30, INST-102, INST-157): off loopback without a login only while the run that set it up was given `--bind`.

## Settings

### Environment

- **SET-32** When the web UI starts `run.sh`, the web UI shall set `SANDBOX_WEB_BIND` (the address it listens on) and `SANDBOX_WEB_NAME` (the host name its `--bind` gave for it).
- **SET-34** Where the web UI is behind the sign-in (WEB-15), the web UI shall set `SANDBOX_WEB_SUBDOMAINS=1`.
- **SET-40** Where the web UI is behind the sign-in (WEB-15), the web UI shall serve what a session serves through its subdomains, behind its sign-in.

## Web UI

### Installation and launch

- **WEB-02** Where `--port` is not given, the web UI server shall listen on port 8787, so that the web UI is at `http://127.0.0.1:8787` where install.sh was given no flag for it (WEB-144).
- **WEB-03** Where `--port N` is given, the web UI server shall listen on port `N`.
- **WEB-255** Where `--bind HOST` is given and WEB-13 does not refuse it, the web UI server shall listen on `HOST` (for `0.0.0.0`, on every IPv4 interface).
- **WEB-336** In the stack (STK-30) the web UI server shall take as its `--bind`, `--port` and `--allow-host` (WEB-02, WEB-03, WEB-05, WEB-255) the flags of these names that install.sh was given, which the web driver declares, for the names it accepts and the links it makes, and the stack shall, unless `--sign-in` is given (WEB-337), publish the web server (WEB-340) at that address and port of the host, and nowhere else.
- **WEB-05** Where `--allow-host NAME` is given (once or more), the web UI server shall accept, besides its own names (WEB-242), requests whose Host, without its port, is `NAME`.
- **WEB-242** The web UI server shall accept requests whose Host, without its port, is `127.0.0.1`, `localhost` or `[::1]`, and, where `--bind` is none of `127.0.0.1`, `::1` and `localhost`, also the host's name (`SANDBOX_HOST_NAME`, INST-88), `<host name>.local` and the `--bind` name or address (for `0.0.0.0`, any IPv4 address written as its four numbers, which no name server can make lead elsewhere).
- **WEB-340** When a request comes to the web server, it shall answer a `GET` or `HEAD` for a page (`/`, `/chat`, `/panel`, `/page`) and for a file that the build of the pages made for them to load (a script, a style, a font, a picture) itself, whatever its Host but one of a demo's form (`<RUN_ID>-<port>.<name>`), and pass every other request, and each with a Host of that form, on to the web UI server, but for a request whose path is not valid (a `%` with no two hexadecimal digits after it, a path that climbs above `/`), which it shall answer with 400 itself.
- **WEB-341** When the web server passes a request on to the web UI server, it shall pass on the request, its answer and what a WebSocket carries as they come, holding none of it back, whatever its size, with the method, the path as it was written and the headers, Host, Origin and Cookie among them, unchanged but for those of the one connection, and the answer with its `Content-Type` as the web UI server gave it, no character set added; it shall wait at least 200 s for an answer to begin (WEB-300), and end no event stream and no WebSocket on which nothing came for less than 1 h.
- **WEB-342** If the web UI server does not answer the web server (its container is being made anew, say), then the web server shall answer a request that it is to pass on with 502 within 10 s, go on handing out the pages, and pass requests on again within 10 s of the web UI server's listening again, whatever address its container has by then; meanwhile it shall have the container's name looked up nowhere outside the stack (SEC-127).

### Google sign-in

- **WEB-15** Where `--sign-in HOST` is given to install.sh, the stack shall run [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/) with Google sign-in in a container of its own, `sign-in` (STK-30), which listens at the proxy port (WEB-16, default `4180`) and passes each request that it lets through on to the web server, its Host unchanged.

```bash
export OAUTH2_PROXY_CLIENT_ID=... OAUTH2_PROXY_CLIENT_SECRET=... \
       OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)
./install.sh --sign-in box.example.com [--sign-in-port 4180] [--sign-in-domain levatioai.com] \
       [--tls-cert FILE --tls-key FILE] [--sign-in-flag FLAG]...
```

- **WEB-16** The sign-in shall take the OAuth client from what `OAUTH2_PROXY_CLIENT_ID`, `OAUTH2_PROXY_CLIENT_SECRET` and `OAUTH2_PROXY_COOKIE_SECRET` hold in install.sh's environment (WEB-338), the public host name from `--sign-in`, the proxy port from `--sign-in-port` (default `4180`) and the permitted email domain from `--sign-in-domain` (default `levatioai.com`).
- **WEB-120** The sign-in shall run with each flag of oauth2-proxy's that `--sign-in-flag FLAG` (repeatable) gives install.sh, which SEC-77 limits to those it allows.
- **WEB-300** The sign-in shall wait 200 s for the web server's answer, so that it waits longer than the web UI server does for a plugin server's first start (up to 180 s); this limit is the stack's own, not one that `--sign-in-flag` sets (WEB-120, SEC-77).
- **WEB-276** Where `--tls-cert FILE` and `--tls-key FILE` are both given, the sign-in shall serve at the proxy port over HTTPS with that certificate and key, and with no plain-HTTP listener.
- **WEB-247** If only one of `--tls-cert` and `--tls-key` is given to install.sh, or one of `--sign-in-port`, `--sign-in-domain`, `--sign-in-flag`, `--tls-cert` and `--tls-key` without `--sign-in`, then install.sh shall stop with an error message naming it, and exit status 1, before it ends a session or changes the stack.
- **WEB-337** Where `--sign-in HOST` is given to install.sh, the stack shall publish the proxy port (WEB-16) on every address of the host and no other port of the web UI's, and the web UI server shall accept requests whose Host is HOST, as WEB-05 says of `--allow-host`.
- **WEB-338** When install.sh is given `--sign-in`, install.sh shall take the three variables of WEB-16 from its own environment and what the files of `--tls-cert` and `--tls-key` then hold, and hand them to the stack as secrets (SEC-124), so that a renewed certificate or a changed client takes effect with the next `./install.sh`; if a variable is not set or a file cannot be read, then install.sh shall stop with an error message naming it, and exit status 1, before it ends a session or changes the stack.
- **WEB-17** While the web UI is behind the sign-in, the sign-in shall let through only accounts of the one configured email domain.
- **WEB-18** The OAuth client shall be a Google Cloud *Web application* client with the redirect URI `https://<host>/oauth2/callback`, created in the Console (Google Auth Platform → Clients), since Google has no API, and so no Terraform resource, for these clients.
- **WEB-121** Where the OAuth client's consent screen is of type **Internal**, Google's sign-in shall keep out every account outside the Workspace.
- **WEB-19** Since oauth2-proxy sets its cookie `Secure`, the signed-in web UI shall be served over HTTPS, either behind a TLS proxy or by giving install.sh `--tls-cert` and `--tls-key` (WEB-276).

### Demo servers behind sign-in

- **WEB-21** The sign-in proxy shall set its cookie for the whole domain, keeping the name `_oauth2_proxy`.
- **WEB-24** The web UI server shall pass the Host header through to the demo unchanged, so a demo that checks it must accept the subdomain.
- **WEB-25** Where the web UI server itself runs as a session's demo, which the demo container's environment tells it (`SANDBOX_DEMO_NAME=<RUN_ID>-<port>`), the web UI server shall accept a Host `<RUN_ID>-<port>.<name>` of that run and port, for each name it accepts (WEB-242, WEB-05), as its own, so that this repo's own server, run as a session's demo behind another's relay, answers on its subdomain.
- **WEB-122** Where `--allow-host .<host>` is given, the web UI server shall accept any Host that, without its port, ends in `.<host>`, but one of a demo's form (WEB-249).
- **WEB-249** If a request's Host is `<RUN_ID>-<port>.<name>` for a name the web UI server accepts, other than its own of WEB-25, and no live session's demo has that run and port, then the web UI server shall answer it with 502 and say so, a WebSocket's handshake too, also while the demo of a session that ended without its exit hooks (a crash, a reboot) is still listed: the web UI server asks for a demo by its container's name on the network it shares with that container alone, which leads to no other container.
- **WEB-330** While the web UI server is not behind the sign-in, when a request comes whose Host, without its port, is `<RUN_ID>-<port>.<name>` for a name the web UI server accepts (WEB-242, WEB-05), `localhost` among them, and a live session's demo has that run and port, the web UI server shall relay it to that demo, a WebSocket among them, so that the demo is reachable on this machine, and through one forwarded port over SSH, without a sign-in; under a name that `--allow-host .<host>` alone allows (WEB-122) it shall relay no demo. (PoC: lab/036-web-relay-run-network)
- **WEB-331** While the web UI is reached at an address off loopback without a login (WEB-14), the web UI server shall, for as long as a session's demo is live, listen on a free one of the 32 ports from 17840 to 17871 and relay every connection there to that demo; in the stack, which publishes these ports at that address (STK-10), the web server shall pass each connection that comes in at one of them, whatever it carries, on to the web UI server's port of the same number; if none of them is free, then the web UI server shall show the demo's link as unavailable with why.

### Dashboard: plugin-provided project content

- **WEB-233** When the page asks for a project's view, the web UI server shall answer the polling service's view of the project, running no plugin code itself.

### Settings menu

#### Projects

- **WEB-293** When a project is added in the **Projects** sheet, the web UI server shall write its repo to the project file's `repo` (CFG-04) and switch on no plugin.

#### Agents

- **WEB-72** When the user clicks an agent's **Sign in to <agent>**, the web UI server shall have the agent service run the agent's `signIn` command (AGS-11), and a new tab shall go on to the sign-in address it prints (see an agent's [`signIn`](#agents)), unless an image has to be built first (WEB-339) or the sign-in shows a code (WEB-344).

#### Roles

- **WEB-327** If a role is saved, from the role form or its JSON view (WEB-54), with a `triggers` that is not a list of objects each holding exactly a non-empty string `event` and a non-empty string `message`, then the web UI server shall refuse to save it, naming the setting and the index of each entry at fault.
- **WEB-281** If a role is saved, from the role form or its JSON view (WEB-54), with a project group's `model` that is not among the models the group's agent's API lists (WEB-188), while that list could be read (WEB-189) and that `model` is not the one `roles.json` already holds for that role and group, then the web UI server shall refuse to save it, naming the model and the group.

### Session chat

- **WEB-218** If a model or effort pick names one the session's agent does not list, as the sandbox service has the session when the pick comes and not only as the web UI server last heard of it, then the web UI server shall refuse it with answer 400 and leave the session's model and effort unchanged.
- **WEB-345** When a page opens a WebSocket at `/api/sessions/<id>/events`, which SEC-75 does not refuse, for a session that the web UI server has, the web UI server shall send on it as the first message a snapshot of the session's conversation so far (up to its last 20,000 events, WEB-138), and then each later event of the session as one message as it comes, in order, none left out and none sent twice.
- **WEB-346** While a WebSocket of WEB-345 is open, the web UI server shall send a message or a ping on it at least every 15 s, so that no proxy on the way takes it for idle and ends it.
- **WEB-347** When a WebSocket of WEB-345 closes (its tab was closed, say), the web UI server shall within 15 s stop following the session's events for it, and leave the session as it is (WEB-101).
- **WEB-348** If a page opens a WebSocket at `/api/sessions/<id>/events`, which SEC-75 does not refuse, for a session that the web UI server does not have, then the web UI server shall accept the handshake, send no message and close the WebSocket with the code 4404, since a browser does not tell a page why a handshake was refused.

### Session start-up

- **WEB-88** While the agent is not yet ready, the web UI server shall keep whatever the user writes and hand it to the agent, in order, the moment the agent is ready (an issue's **Resolve** is simply a session whose first message is already written).

## Workspace mirror

- **MIR-07** When a plugin's page asks the web UI server for one of the plugin's page commands (`api.command(name, argv)`) for a run that has a mirror, the web UI server shall have the sandbox service run the command (SBX-22), in an empty directory of the run's executor and with nothing of the mirror there, with `WEB_RUN_ID` set to the run's RUN_ID and the page's argument in place of a last `{arg}`, and answer the JSON it prints.
- **MIR-09** If a run has no mirror on this machine, then none of its plugins' page commands shall run, and the web UI server shall answer them with no result.
- **MIR-12** If a page command cannot be started, runs longer than 20 s or prints no JSON, then the web UI server shall answer it with no result.
- **MIR-13** If a page asks for a page command its plugin did not declare, gives a command an argument where its argv does not end in `{arg}`, or gives none where it does, then the web UI server shall run none and answer with no result.

## Services

### The services' containers

- **STK-32** If HOST of `--bind HOST` leads to no address of the host as install.sh runs, then install.sh shall stop with an error message naming HOST, and exit status 1, before it ends a session or changes the stack.
- **STK-34** The web server's image, `claude-sandbox-web-server`, shall be built from the official image of the web server's program, pinned by its digest; the web pages (WEB-10), built in the image's own build with a Node, pinned by its digest, that the image does not keep; and the web server's configuration; it shall hold nothing else, and nothing whose licence does not let anybody pass it on, and shall name the commit it was built from.
- **STK-35** Where `--sign-in` is given, the stack shall run the sign-in from oauth2-proxy's own official image, which the web driver's manifest names by its digest and which root's program shall fetch from its registry, where the host does not have it, before `stack.up` changes anything; if it cannot be fetched, then `stack.up` shall answer with the kind `failed`, naming the image and why, install.sh shall stop with that message and exit status 1, and the stack shall go on as it was; at a boot and at a restart root's program shall fetch nothing and, where the image is gone, start every other container of the stack.
- **STK-36** The sign-in's container shall have in its environment, of the environment file (INST-88), the proxy variables that `--env` named (`HTTPS_PROXY`, `HTTP_PROXY`, `NO_PROXY` and their lower-case names), which root's program reads there when it makes the container, as it does the log level (SVC-07), and nothing else of that file, and shall check the servers it connects to against the certificate authorities of STK-16, so that it reaches Google where the rest of the stack reaches the internet.
- **STK-42** The web UI server shall run as the container `web`, the web server (WEB-340) as `web-server` and, with `--sign-in`, the sign-in (WEB-15) as `sign-in` (STK-30), the latter two from images of the driver's own (STK-34, STK-35); all three are the web driver's, which is skipped as one (INST-26), and `web` alone reaches a service.
- **STK-44** Of the web UI the stack shall publish the web server's port (WEB-336) or, with `--sign-in` in its place, the sign-in's (WEB-337), and, with `--bind HOST`, the 32 ports of WEB-331 at HOST, and no other (STK-10).

### The runs' networks

- **NET-10** The web UI's container shall be on a network that it shares with the web server's container alone and on which alone it listens (SEC-127), on the services' network, and on the networks of NET-03 that it serves, and on no other network of a run, and shall have no port published on the host.
- **NET-11** The web server's container shall be on the network that it shares with the web UI's container (NET-10) and, beside that, without `--sign-in` on one whose only member it is and at which its ports are published (STK-10), and with `--sign-in` on one that it shares with the sign-in's container alone, which in turn is on one more, whose only member it is and at which its port is published; the networks that two of these share shall lead nowhere outside and be open to no process of the host (RTM-08), and neither the web server's container nor the sign-in's shall be on the services' network or on one of a run.

## Plugins

### The plugin interface

- **PLG-32** The web UI server shall have a `plugin.py`'s declared page commands (`api.command(name, argv)`, MIR-07) and servers (`api.server(argv)`) run by the sandbox service for the run (SBX-22, SBX-23) and its status commands (`api.on_status(argv)`) by the polling service (POLL-44), and run none of them itself; no source's call and no hook of a run's host stage runs any of them.
