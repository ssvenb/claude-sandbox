# Architecture of `drivers/web`

How `drivers/web` is built. How the components stand together, and the rules, are in [the root's](../../../spec/ARCHITECTURE.md).

## Layers

<a id="the-web-servers-image"></a>
### The web server's image

`claude-sandbox-web-server` (STK-34), built in a clone by install.sh as the sandbox's own images are (STK-39), and for the registry by the same rules, each of the four when its own inputs change. Two stages, both from official images pinned by digest: Node, which builds the pages from `web/` and the plugins' and agents' `web/` parts (WEB-10) and stays behind;
and nginx, with the pages and one configuration file. No user's name, no certificate and no option is in it, so the registry's is the one install.sh builds.
The page build fetches its packages from where the host does, which may be behind a proxy that opens TLS: so install.sh lays the host's certificates (STK-16) into the build's context, and the recipe mounts them into the page build's stage alone, for the one step. No layer has them, nor the finished image, and they are left out of the digest of its inputs, so that a renewed certificate builds nothing anew. nginx is under a BSD licence and its image may be passed on.

## The service interface

<a id="the-web-uis-container"></a>
### The web UI's containers

```mermaid
flowchart LR
  b["browser"]
  subgraph front["network front"]
    si["sign-in: oauth2-proxy, with --sign-in alone"]
  end
  subgraph webui["networks signed and web, isolated"]
    ws["web-server: nginx, the pages"]
    web["web: the web driver"]
  end
  svc["the services"]
  run["demos, plugins' page servers"]
  b -. "with --sign-in: 4180" .-> si
  si -. "signed" .-> ws
  b -- "without: 8787, with --bind also 17840 to 17871" --> ws
  ws -- "web: all but the pages" --> web
  web -- "services" --> svc
  web -- "R-demo, R-vscode" --> run
```

**The router is the web server.** One nginx hands out the pages and passes everything else on (WEB-340). The user asked for the web server apart from the web driver, and for a router in front of both as a maybe:

| | One program for both, as chosen | A router of its own in front |
|---|---|---|
| containers, images | one fewer; one image of ours | one more, and one more image to pin and to fetch |
| what the split would keep apart | | two programs without a secret, of which one hands out files that everybody may have: nothing |
| what a request passes | web server, web driver | router, then either: one more place that knows about time limits, WebSockets and long answers |

**Why nginx**: its official image serves files, passes WebSockets on, and passes a range of ports on as they come with its `stream` module, in one line for all 32. It runs as any uid on a read-only root without a capability. (Tried on Engine 29.10.2 with nginx 1.30: pages, a WebSocket, a demo's name and a
port of the range through to a stand-in for the driver, which was found again within 2 s of being made anew at another address.) Caddy's image passes on HTTP alone; Traefik's serves no files.

**Where each thing that the one server did for every request is now:**

| What | Where | Why there |
|---|---|---|
| the pages and their files | the web server | |
| the content policy of `/page`, the one security header there is (SEC-85) | the web server, beside the page | a web driver started from a checkout sets the same: one file holds it for both |
| which requests are a demo's | the web server knows a demo's name by its form alone, and passes it on whatever the path, so that it answers none with a page (SEC-112) | it knows no runs and no options |
| the check of the Host and the Origin (WEB-242, SEC-75) | the web driver, for all that reaches it | the names come from the options, and what is to be kept safe is behind it. A page handed out under a strange name is the same as for everybody and can ask the API nothing |
| the relay of the demos, by name and at the 32 ports (WEB-330, WEB-331) | the web driver; the web server passes the ports' connections on | it alone is on the demos' networks and knows which are live |
| the sign-in's cookies taken out, before a demo and before a plugin's page server (WEB-22) | the web driver, as it relays | there it is said once, for each thing that is a run's |
| a page server's secret (SEC-114) | the web driver | it has it from the sandbox service, and nobody else has |
| the sign-in | `sign-in` | |

Its networks:

| Network | Kind | Members | Who on it, or on the way, could pass a connection on | What that gains |
|---|---|---|---|---|
| `front`, with the web UI's port, and with `--bind` the demos' 32 | outbound | `web-server`; with `--sign-in` the sign-in in its place | any local user can connect; with `--bind` or a sign-in whoever reaches that address (SEC-130) | the web UI, as whoever opens it in a browser has it: without a login but for the sign-in's |
| `signed`, with `--sign-in` alone | isolated | `sign-in`, `web-server` | nobody else (SEC-133) | |
| `web` | isolated | `web-server`, `web` | nobody else (SEC-127) | |

- **The web UI's container** is on the networks of the containers that are `served`, to which the sandbox service connects it as it does a service (NET-06), and takes connections from [the web server](#the-web-uis-container) alone.
- **A demo is found by its container's name** on the network it shares with the web UI's container, asked for with a dot at its end, so that it is tried with none of the host's search domains; the dot alone does not keep it from the host's name server, [`ndots:0`](#a-name-that-nobody-has) does. After a crash the name leads to nothing until the demo is there again, where an address could have become another
  container's: the window that stage 4 accepted is closed (WEB-249, SEC-112).
- **32 ports for the demos of `--bind HOST`** (WEB-331): a container cannot have a port published later, so the stack publishes 17840 to 17871 from the start, and only then, at the web server, which passes each connection on to the web driver's port of the same number, where one listens while a demo has it. A 33rd demo at once has no port, and its link says why. On loopback and behind the sign-in the demos go by their names and need none.
- **Who can connect to what.** The web driver binds its ports to the interface of `web` (`SO_BINDTODEVICE`, which a process without a capability may): an address alone would not do, since a container with `net_admin` on a shared network could route to it, and `services` is a network that the host's processes reach. The web server needs no such thing: it shares no network with a run or a
  service. With `--sign-in` it is not on `front`, so that not even a process of the host gets past the sign-in (SEC-133). `signed` and `web` are made as [isolated networks](../../../spec/ARCHITECTURE.md#the-runs-networks) are; their blocks of addresses are the next below that of `services`.
- **What is published**, on the host alone or to others, says STK-10 and SEC-130. No firewall rule keeps another local user out, and no secret rests on one: without `--sign-in` every local user has the web UI, as ever.
- **What of the sign-in goes further than `sign-in`**: not the client's three values, nor the TLS key. The cookie that it gives a browser comes along with each of that browser's requests to the web server and the web driver, as until now, and ends there (WEB-22).
- **The web driver made anew** has another address. The web server asks Docker's resolver for its name again every few seconds, and answers 502 meanwhile (WEB-342).
- <a id="a-name-that-nobody-has"></a>**A name that nobody has** (WEB-342, WEB-249, SEC-127). Docker's resolver passes a name that no container has on to the host's name server, from every network that leads out, with a dot at its end too. One that answers every name (a captive portal's, some providers') would be handed the request with its cookies while a container is made anew (tried on Engine 29.10.2). So `web`, `web-server` and `sign-in` have `dns_opt: ["ndots:0"]`,
  with which Docker keeps a name without a dot inside to itself. Not `ndots:1`, with which a name without a dot at its end goes to a search domain first.
- **A WebSocket to a demo that is gone** is answered 502 like any other request (WEB-249); 403 is for a Host or an Origin that is refused (SEC-75).
- **What nginx answers itself** beside the pages: 400 to a path that is not valid, which it has to read before it can pass it on (WEB-340), and 502.
- **A proxy to the internet** (STK-36). oauth2-proxy takes one from its environment alone, so root's program puts the proxy variables of the environment file there, as it does the log level of the services. It is the one place where a line of that file can be read in a container's definition, by root and the `docker` group: a password in a
  proxy's address too. The user decided so.

## The web driver

```
 request, from the web server → front.py (guard · plugin servers · demo subdomains)
         → api/     HTTP only, but for the events' WebSocket; shapes in api/models.py → web/src/api/schema.ts (generated)
         → domain/  plain Python, no HTTP; shared state in domain/state.py; the settings asked for here
         → infra/   where the checkout and the built pages are
         → driver interface
```

The API lives under `/api` (`/api/openapi.json`, `/api/docs`), as JSON in and out; an error is `{"error": …}` with status 400, 404, 405, 409 or 500. The exception is a session's `events`, a WebSocket (WEB-346), which says with the close code 4404 that there is no such session (WEB-349).
Resources are `state`, `projects`, `sessions` (with `events`, `messages`, `model`, `effort`, `questions`, `tasks`, `sides` and plugin `commands`), `roles`, `groups`, `settings`, `auth`, `agents/<name>/sign-in` and `server` (the commit it runs and the commands that update it, WEB-335).

It runs in [its container](#the-web-uis-container) behind the web server, which has the pages, and has no file of the user's: its `domain/` asks the sandbox service for the settings, through the driver interface's `settings` (USR-19).
Started from a checkout by `serve.sh` it hands out the pages of `web/dist` itself (WEB-343): for a developer, the pages' tests in a browser, and this repository as a session's demo. The sandbox's own images (STK-38) have none.
**Such a server cannot use the installed stack.** Since the keys and the environment file are root's (steps 5.6 to 5.11), the home has neither, and of the services the sandbox service's port alone is on the host. Without an environment file at its place in the home the server refuses to start, naming it (INST-91); with one but without a token it hands out the pages, and what needs a service
is answered with an error that names the token's file (SEC-100). It works with services of its own: their addresses in `CLAUDE_SANDBOX_SERVICES`, and a file and a token at their places in its home, as the tests give it. That is how it is meant: there is no way around it.
