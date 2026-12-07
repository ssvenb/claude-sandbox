# claude-sandbox

A Docker sandbox for running CLI coding agents autonomously.

The core is repo- and agent-agnostic: it builds an image, starts a container, and launches the
selected agent with every permission prompt disabled. Which agent that is comes from **`AGENT`**
(see [agents/](agents)); everything opinionated — GitHub authentication, cloning a repo, pinning
the agent to a branch, mounting your `~/.claude` — lives in **plugins** that can be switched off
individually. With the defaults, the GitHub App private key never leaves your machine — tokens are
minted and refreshed on the host, and the container only sees the current short-lived installation
token — and each run works on its own
`<prefix>/<yyyymmdd>-<RUN_ID>` branch, the only one its git pushes — a guardrail: everything inside the container is the agent's, and only what crosses to the host is a boundary (see [Security model](#security-model)).

## Quick start

```bash
./install.sh              # once: checks the host, creates the uv environment, builds the web UI,
                          # links `claude-sandbox` and `claude-sandbox-web` into ~/.local/bin
# every project is part of a project group, defined in this machine's settings
echo '{"groups": ["work"]}' > ~/.config/claude-sandbox/settings.json
# a group may have settings of its own, which every project of it shares: who works on the repo
# (its branch prefix, commit author, branch guard)
mkdir -p ~/.config/claude-sandbox/groups
echo '{"plugins": {"git-workspace": {"branchPrefix": "work"}}}' > ~/.config/claude-sandbox/groups/work.json
# a role is a briefing and, per project group, its authentication methods there (see "Authentications")
echo '{"coder": {"briefing": "Open a pull request.", "groupSettings": {"work": {"plugins": {
  "token-auth": {"tokens": [{"kind": "github-app", "auth": "coder"}]}}}}}}' \
  > ~/.config/claude-sandbox/roles.json
# a project is a file: ~/.config/claude-sandbox/projects/<name>.json, its group, its repo (git-workspace's:
# a git URL or a path on this machine) and its settings (the web UI's gear edits the file). It is the
# only place a project, its agent and its plugins are configured.
echo '{"group": "work", "plugins": {"git-workspace": {"repo": "https://github.com/me/my-repo"}}}' \
  > ~/.config/claude-sandbox/projects/my-repo.json
claude-sandbox --project my-repo                   # build + fresh run (generates a RUN_ID); the same as <checkout>/run.sh
claude-sandbox --project my-repo --resume a1b2c3   # re-attach to an existing run: its branch and its conversation
claude-sandbox --project my-repo --branch fix/x    # a fresh run on an existing branch (a pull request's), not one of its own
claude-sandbox --group work --role lead            # a project group's run, no repo: an orchestrator (see "Orchestrator")
claude-sandbox --list                              # what runs on this machine, started here or in the web UI
claude-sandbox --attach a1b2c3                     # this terminal on one of them again (by its run's or its session's id)
claude-sandbox --stop a1b2c3                       # stop one, and forget it
```

In a terminal, a run does not end with the terminal: it is a session of the
[session daemon](#the-session-daemon), with your terminal attached to it. Close the window, or
detach with **Ctrl-P Ctrl-Q**, and it runs on; `--attach` brings it back, here or over another
SSH connection, and the web UI lists it with its project's sessions. It ends when its agent does
(its status is then `run.sh`'s), or with `--stop`. Without a terminal (a pipe, a script) the run
is the `run.sh` process itself, as it ever was.

The host needs Docker with the [Sysbox](https://github.com/nestybox/sysbox) runtime (for the
`permissions` plugin's `docker` option, off by default), `git`, `jq`, `curl` and [uv](https://docs.astral.sh/uv/) (which brings Python),
plus Node 20.19+ to build the web UI. The setup is two scripts:

- `sudo ./install-host.sh --user NAME`, **root only**, does the machine-wide part for the user NAME
  who runs the sandboxes: `git`, `jq`, `curl` and `python3` from the package manager, Docker with
  [its script](https://get.docker.com), Sysbox from its latest `.deb`
  (Debian/Ubuntu hosts; `--sysbox-version 0.6.7 --sysbox-sha256 HASH` pins it),
  [Docker's build cache](#dockers-build-cache) and [the Docker broker](#the-docker-broker) for NAME,
  who therefore needs no `docker` group (`--remove-from-docker-group` takes them out of it). It never restarts Docker under running containers,
  touches no home directory and needs nothing from the checkout's environment (only the system's
  `python3 -I`), so root can run it from a copy it owns, a release or a pinned ref, rather than
  from a checkout NAME can write. A second run changes nothing.
- `./install.sh`, **as NAME, without root**, does the rest: uv from its installer, the uv
  environment, Node 22 from nodejs.org into `~/.local/node`, the web UI, the launchers and the
  systemd user service. It never installs anything machine-wide: what the host lacks it names, with
  `run: sudo ./install-host.sh --user NAME`, and when that is something it cannot do without
  (`git`, `jq`, `curl`, Docker) it stops there, failing. Where sudo works without a password (a
  personal machine) it offers to run that command first, and with `--yes` runs it, so one
  `./install.sh --yes` still sets everything up.

It is safe to run again;
`--no-web` sets up `run.sh` alone, `--dev` adds the test tools, `--project DIR` configures DIR as a
project (`<its name>.json`, unless there is one), `--bind HOST` has the systemd service listen on HOST (a VPN name, say) rather than
loopback, without a login (`--insecure-no-login`). `run.sh` builds the image itself, one build at a time on the host (a second session
starting waits for the first one's build), and tags each agent's and project's on its own:
`claude-agent:$AGENT-<project>` (`$AGENT-group-<group>` for a project group's run, `$AGENT-<directory>`
for one without a project). A rebuild moves the tag to the new image and prunes the sandbox's
images it left untagged, the project's old one among them, unless a running container still uses
it. When nothing a build reads has changed since the image was built (the
Dockerfile, the files it copies, the build args: a label on the image holds their digest), there
is no `docker build` at all; a newer base image then waits for the next build that does run (a new
CLI release, say). A manual `docker build -t claude-agent:claude --build-arg AGENT=claude .` is
only needed if you want to build without running (add `--build-arg "BUILD_TOOLS=python-pip terraform
ruff chromium playwright"` for project-setup's recipes, which the Dockerfile leaves out by default).

### Docker's build cache

The image is about 3.5 GB, most of it in one layer (the plugins' tools, such as Chromium and
Playwright), and every project's plugin mix and tools make a variant of it. BuildKit's garbage
collector keeps only a few GB of build cache by default, so each build evicts the last one's layers
and nearly every session start rebuilds the image from scratch, which saturates a small host's
disk and CPUs for minutes. So `install-host.sh` gives the cache room: when `/etc/docker/daemon.json`
keeps less than 40 GB, it sets

```json
{ "builder": { "gc": { "enabled": true, "defaultKeepStorage": "40GB" } } }
```

keeping whatever else the file says (the old one as `daemon.json.bak`), and restarts
Docker, unless containers are running: then it changes nothing and says so. It happens once; later
runs find it set (`src/orchestration/host/configure-build-cache.sh`). That is `install-host.sh`'s, as root;
`./install.sh` only checks it, and names the command when it is not set. On a Raspberry Pi, keep `/var/lib/docker` on a USB
SSD rather than the SD card: a build on an SD card stalls every running sandbox and the web UI
behind it.

## Web UI

```bash
./install.sh --project ~/code/my-repo --project ~/code/other-repo   # builds the UI, configures the projects
claude-sandbox-web        # http://127.0.0.1:8787  (--port N, --projects DIR, --allow-host NAME)
```

The projects are the `<name>.json` files in `~/.config/claude-sandbox/projects`. `claude-sandbox-web` is
`drivers/web/serve.sh`, the server (`drivers/web/main.py`) in the uv environment.

The server has no login of its own, so it listens on loopback only: it refuses a `--bind` off loopback
unless you add `--insecure-no-login` (anyone who can reach it can then start sandboxes as you; keep that
to a network only you reach, a VPN, say). To open it beyond this machine, put Google sign-in in front of
it with `drivers/web/serve-oauth.sh`, which runs the server on `127.0.0.1:8786` (`SANDBOX_WEB_UPSTREAM_PORT`)
and [oauth2-proxy](https://oauth2-proxy.github.io/oauth2-proxy/) (installed separately) on `0.0.0.0:4180`.
Only accounts of one email domain get through:

```bash
export OAUTH2_PROXY_CLIENT_ID=... OAUTH2_PROXY_CLIENT_SECRET=... \
       OAUTH2_PROXY_COOKIE_SECRET=$(openssl rand -hex 16)
drivers/web/serve-oauth.sh --host box.example.com [--port 4180] [--domain levatioai.com] [-- oauth2-proxy flag...]
```

The OAuth client is a Google Cloud *Web application* client with the redirect URI
`https://<host>/oauth2/callback`. Create it in the Console (Google Auth Platform → Clients): Google has
no API, and so no Terraform resource, for these clients. A consent screen of type **Internal** also
keeps out every account outside the Workspace. oauth2-proxy sets its cookie `Secure`, so serve it over
HTTPS: run it behind a TLS proxy, or pass `-- --https-address=:443 --tls-cert-file=... --tls-key-file=...`.
The sessions' demo servers (see [Dev server](#dev-server)) sit behind the same sign-in, each on a
subdomain, `https://<RUN_ID>-<port>.<host>/`: so `*.<host>` needs the DNS record and the TLS
certificate too (over NetBird: a wildcard DNS record for the peer's address). The proxy sets its
cookie for the whole domain (and keeps the name `_oauth2_proxy`); the server relays a subdomain's
requests to that demo, and takes the sign-in's cookies out first, or the demo would sign in as you
with them. The demos themselves then listen on `127.0.0.1` only, whatever address the web UI's
server has. The Host header passes through, so a demo that checks it must accept the subdomain:
this repo's own server accepts `<RUN_ID>-<port>.<host>` for any `--allow-host <host>` (and
`--allow-host .<host>` for any name under `<host>`). Signing in from a
demo's page (an expired cookie) lands you on the dashboard; the demo's button then works.

The home page is a dashboard of all your sandboxes. On top is a box to start a session by writing
its first message, with the project it is for beside it and, when there is more than one, the
role it runs as (the first unless another is picked): every project can be started as every role. When the
project has open pull requests on a branch of its repo, a third pick puts the session on one's branch
instead of a new branch of its own (`run.sh --branch`, given again on resume): a reviewer reads the
pull request where it is, a coder pushes follow-ups to it. Under it, on the left, is what is
**running now**, grouped by project: a **window** per running session (the ones waiting on your
answer first; each says what it was asked and what it is doing right now, with its pull request,
its demo server and, top right, its stop button); with nothing running that side is not there, and the
projects take the width. On the right is every listed **project** with what its plugins list (its
issues), its ended sessions at the foot of its panel, a **+** button for a
new session (`run.sh --project <name> --chat`). There is no shell on this machine: the server
runs as you, so one would be your account to anyone who reaches the page. The gear button opens the project's settings, saved to its
file (its repo and its project group among them; only the settings made in a project's
file, and a role's and this machine's are in their own forms): a form drawn from what the sandbox, each agent and each plugin declare (see
[Declaring settings](#declaring-settings)) — a switch per plugin, and per setting a toggle, text
field, number field, dropdown, list or name/value editor, with its default shown and a **reset**
that unsets it again. A filter narrows the form; the **JSON** view edits the whole file. The server
checks every declared value against its type before writing, and keeps whatever the form has no
control for; the next session reads the file.
The menu (a sidebar on a desk, **⋯** on a phone) opens the settings, a sheet per layer. Every
sheet is headed by its path (`Projects / work / my-app`), the layers above it links back to them. A
form of several sections lists them in a nav on its left and shows the one picked there; a
section's lamp is lit when the file holds something of it, and a plugin switched off says so.
**General** is this machine's: your
[authentications](#authentications--configclaude-sandboxauthjson) — an entry each, its fields those
of its type — saved readable by you alone, the rest of this machine's settings (`settings.json`:
its CA certificates…) and, under **Server**, **Update and restart** (pull main, run `install.sh`,
restart the server); its JSON view holds both files, under `auth` and `machine`.
**Projects** lists the project groups, each with its projects, a group added first and its
projects under it (a name and its repo), all added and deleted at once (a project's file only,
refused while it has sessions; a group, its settings with it, refused while a project or a role is
in it); a group's row opens its settings (`groups/<name>.json`: who works on the repo, for every
project of it), a project's row the project's.
**Agents** has a section per agent: what it takes from this machine (its config directory, whether
it is mounted, its token; in `settings.json`), and what the agent adds. Claude's **Sign in to
Claude** runs `claude auth login` on the server (its `~/.claude`, which `CLAUDE_HOME_MOUNT` copies
for each session): a new tab goes on to claude.com's sign-in, and the code that page ends on,
pasted into the dialog on the dashboard, signs it in (see an agent's [`signIn`](#agents)), and the
sessions running too: their copies of `~/.claude` take the new login.
**Roles** lists the roles (`roles.json`), added and deleted at once, each opening as a form of its
label, description and briefing and a section per project group with its authentication methods
there.
When the server's Claude is signed out (`claude auth status` fails, checked as the dashboard loads
and each time it comes back into view), the dashboard asks whether to sign in again; **Not now**
holds until it is seen signed in once more.
For a project whose
`origin` is on GitHub it lists the open pull requests, with their CI status, and issues with a token of
the project's GitHub App (`token-auth`'s github-app token; the App needs read access to issues, checks and commit statuses, and
write to pull requests to close one), each a link to its GitHub page (one tab per item, brought to the front when it
is already open); a PR on a per-run branch (`<prefix>/<date>-<RUN_ID>`) gets a **Resume** button,
which is `run.sh --resume <RUN_ID>`; an ended session in the list has one too. An issue's
**Resolve** starts a new session whose agent begins on it straight away: its first message
(`run.sh --task`) names the issue and tells it to read it with `gh issue view`, fix it with tests,
push and open a pull request that closes it. Seeing that pull request's CI through to green is
in every session's briefing (`token-auth`'s github-app), not in the task.

What a project shows beyond its sessions comes from its enabled plugins, not from the web UI: the
page draws what `run.sh --web` prints for the project, which is what each enabled plugin's `web.sh`
described. `token-auth` (with a github-app token) lists the pull requests and issues, `git-workspace` recognises its per-run
branches among them and lists the files a run changed (left of its chat on a wide screen, behind a
button in its header on a narrow one), `vs-code` says where a run's checkout is — switch one off for a
project and its part of the page goes with it.

A session opens in a browser tab of its own, as a **chat**: your messages, the agent's answers
(markdown, streamed as it writes), what it thought, and a line per tool call that opens to show
what went in and what came back — an edit as a diff, a command with its output, a subagent with
its own calls inside. Its plan sits above the composer, a question it asks you is a card with its
choices, and the composer offers the agent's own slash commands and skills as you type `/`, its
models and effort levels, and a stop button (or **Esc**) to interrupt it. Clicking a session whose
tab is already open brings that tab to the front instead of opening a second one.

Right of the chat are its **side chats**: questions about the conversation, asked while the agent
works on, which it never hears of. Each is a tab with a conversation of its own (ask again in it,
or open another): with every question it is given what the run's conversation said since its last
one, it may read the files, and it changes nothing. They are kept with the session and come back
with a resumed run. An agent's bridge says whether it takes them — Claude's does, Copilot's not
yet. On a wide screen the changed files and the side chats are panels on either side of the chat:
drag a panel's edge (or focus it and use the arrow keys) to size it, double-click the edge for its
first width, and put it away with the button at its end of the header; the browser remembers both.
On a narrow one each opens over the chat from its button.

The chat is there from the first moment. While the image builds and the sandbox boots, the page
shows what the boot prints, and whatever you write is kept by the server and handed to the agent,
in order, the moment it is ready — an issue's **Resolve** is simply a session whose first message
is already written.

The agent runs behind a **chat bridge** instead of its TUI: `agents/<name>/chat.mjs`, started by
the agent's `launch.sh` when `run.sh` is given `--chat`. The bridge drives the same CLI the
terminal would, through the vendor's own SDK — the
[Claude Agent SDK](https://github.com/anthropics/claude-agent-sdk-typescript) for `claude`, the
[GitHub Copilot SDK](https://www.npmjs.com/package/@github/copilot-sdk) for `copilot` — so settings, hooks,
MCP servers, skills, slash commands and the run's conversation are the ones the terminal has, and
a run started in one can be resumed in the other. What differs per agent ends at the bridge: each
translates its SDK's messages into one set of chat events ([src/services/sandbox/container/chat-wire.mjs](src/services/sandbox/container/chat-wire.mjs)
lists them) on the container's stdout, and takes prompts, answers, interrupts and model changes on
its stdin, so the page knows no agent. Every session is a chat: an agent without a `chat.mjs` cannot be
started with `--chat`, so it has no place in the web UI (run it with `run.sh` in your terminal).

The pages follow your browser's light or dark setting; the switch in their header pins one. They
are laid out for a phone as well as a desk: on a touch keyboard Enter starts a new line and the
button sends.

A session runs until you end it: closing its
tab, or the whole browser, leaves it running, and clicking it opens it again with the whole
conversation. Each session has two
buttons for that. **Stop** (the red square, on its window and in its tab) removes its container
and keeps it listed among its project's ended sessions, its tab showing how it ended, so you can read it and resume it with the play button. A resumed chat carries on as it was stopped: one stopped mid-turn or mid-question is told so (in a tag its replay leaves out), and what was typed or picked before its agent was ready still reaches it. **Delete**
(the trash can, in its tab and on an ended session) stops it if it still runs, removes it from the list and closes its tabs: its
chat, VS Code and its pull request (the last two only while the page that opened them has
not been reloaded).

The VS Code icon in a session's tab opens VS Code in the browser on that run's checkout (the `vs-code`
mirror of `/workspace`), again one tab per run. Each run's VS Code runs in a Docker container of
its own (`claude-sandbox-vscode-<uid>-<RUN_ID>`), not on this machine: the first click builds its
image (`claude-sandbox-vscode`: Debian, VS Code's standalone CLI and its server, a pinned release
checked against its SHA-256, a minute or two) and starts `code serve-web` in it, accepting the VS
Code Server license terms on your behalf. That container runs as you, with no capabilities and no
network, and sees only that run's mirror, the run's own data directory
(`~/.local/share/claude-sandbox/vscode/<RUN_ID>`: extensions, settings) and its socket's directory;
nothing is shared between runs. Deleting the run's last session removes the container and that data
directory. The checkout is the agent's: its tasks, debug configs, `.git/config` and the integrated
terminal all run in that container, never on this machine. It opens in restricted mode besides,
without asking to trust it, as the folder's tasks would otherwise run on folder open: the user
settings that say so are written on this machine and mounted read-only, so nothing in VS Code can
switch workspace trust off. Copilot's chat is switched off (`chat.disableAIFeatures`) — the agent
works in the sandbox. Don't run `git` or an editor of your own in the mirror: those run on this
machine (see the plugin's description). It listens on a unix socket only your user can reach and is
served under `/plugins/vs-code/<RUN_ID>/` of the
web UI itself, so there is no second port to open or to forward over an SSH tunnel.

Resuming brings back the agent's conversation as well as the branch: each run's conversation is
keyed to its RUN_ID (Claude Code `--session-id`, Copilot `--name`). The transcript lives in the
agent's home directory, so it only outlives the container while Claude's `CLAUDE_HOME_MOUNT` / Copilot's `COPILOT_HOME_MOUNT` (the run's copy)
mounts it from the host (both on by default); without them a resumed run starts a new conversation
on the old branch.

The server needs only `python3` and [uv](https://docs.astral.sh/uv/) on the host (`serve.sh` keeps its environment in sync, [FastAPI](https://fastapi.tiangolo.com) on [uvicorn](https://www.uvicorn.org) among it); `gh` is not needed. The pages are one
[React](https://react.dev) app in TypeScript, [web](web), built with [Vite](https://vite.dev)
(Node 20 or later, with npm) into `web/dist`, which the server hands out: `./install.sh` builds
it, as does `npm ci && npm run build` in `web`; until it is built the pages answer 503 and say
so. The app picks its page by the address — `/` the dashboard, `/chat#<id>` a session's
conversation — and is grouped into `src/pages` (the two), `src/components`
(by feature: `dashboard`, `chat`, `settings`, and `common` for what they share),
`src/hooks` (the event stream, polling, the theme, …), `src/api` (typed calls to `/api/*`, and the
shapes of what goes and comes back, generated from the server's: see The API below), `src/lib` (what is not React: a conversation built from its events,
tabs, diffs) and `src/styles`. A session's page loads its own part only where there is one: the
chat its markdown ([react-markdown](https://github.com/remarkjs/react-markdown), never as HTML) and
diffs ([jsdiff](https://github.com/kpdecker/jsdiff)), all bundled; only the fonts come from a CDN. To work on it, run the server and `npm run dev` in
`web`, which serves the pages with hot reload and passes `/api` on to the server on port 8787.
It listens on loopback only and has no login — use an SSH tunnel to reach it from elsewhere.
Sessions are not the server's own: they are the [session daemon](#the-session-daemon)'s, which keeps each one's
conversation, so a restart of the server (the dashboard's update button, say) cuts nothing off, and
a session something else started for you is on the dashboard too. One whose holder went without saying how it ended (the machine rebooted) is resumed by the server, once Docker answers, and carries on as it was.

### How the server is built

[drivers/web](drivers/web) is a driver: all it uses of the core is the driver interface
([Architecture](#architecture)). Inside, it is three layers of its own, each calling only the one below it:

- **`api/`** (and `front.py`, `proxy.py`): HTTP and nothing else. A route takes its request
  (a shape in `api/models.py`), calls the domain and answers; it decides nothing itself.
  `front.py` comes before the routes: the guard, a plugin's server under `/plugins/<name>/`, a
  run's demo subdomain.
- **`domain/`**: what the server is about, as plain Python that knows nothing of HTTP (no
  FastAPI in it): sessions, projects, plugins, authentications, sign-ins. What does not hold
  is `errors.NotFound` or `errors.Conflict`, which the API answers with 404 and 409. What
  everything shares while the server runs is in `domain/state.py` (its sessions, what
  plugins last said, the lock over them), not scattered over modules.
- **`infra/`**: what touches the machine: paths, a run as a process (the driver interface's),
  unix sockets, files written in one step.

A module names another's by its module (`sessions.start(…)`, `state.sessions`), never by
importing the name alone: where the layers meet stays visible, and a test can replace what a
module uses. The domain is threads and locks; `async` is for the
edge only (a chat's event stream, the proxy). `main.py` starts it all.

### The API

What the pages call, under `/api`, all of it behind the same guard as the pages (our own page
only: the `Host` and `Origin` checks in `guard`). JSON in and out (a body as
`Content-Type: application/json`); an error is `{"error": …}` with its status: 400 a bad request
(a body not of the route's shape too), 404 nothing there, 405 another method (its `Allow` says
which), 409 not now (an ended session, a name taken, no sign-in under way), 500 the server failed.
The server describes it itself: `/api/openapi.json`, and `/api/docs` to try it in the browser.
What each route takes and answers is a shape in [drivers/web/api/models.py](drivers/web/api/models.py); the
page's types are generated from them (`web/src/api/schema.ts`, by `npm run api-types` in `web`),
and the tests fail while it is stale. An item a
plugin lists that is not of the page's shape (no `url`, say) is left out, with a note on the project.

| Method and path | What it does |
|---|---|
| `GET /api/state` | the projects, the roles, and every session: what the dashboard draws, in one call |
| `GET`, `POST /api/projects` | the projects' names; a new one, `{name, group, repo}` (201) |
| `GET`, `DELETE /api/projects/<name>` | what its plugins describe (lists, items, its agent); delete it (409 while it has sessions) |
| `GET`, `PUT /api/projects/<name>/config` | its settings, with what every plugin and agent declares; save them (the body is the file's JSON) |
| `GET`, `POST /api/sessions` | every session; a new one, `{project, kind: run\|resume, run_id?, task?, images?, role?}` (201: a run as `role`, any, the first without) |
| `GET`, `DELETE /api/sessions/<id>` | one session; delete it, stopped first, `{tidy: [url…]}` tidying up those of its items too |
| `POST /api/sessions/<id>/stop` | stop it: its container goes, its entry stays, to read and resume |
| `GET /api/sessions/<id>/cleanup-offers` | what to offer to tidy up along with it |
| `GET /api/sessions/<id>/events` | its conversation as server-sent events: a snapshot, then each event |
| `POST /api/sessions/<id>/messages` | a message, `{text, images?, files?, nonce?}` |
| `POST /api/sessions/<id>/interrupt` | stop the agent's turn |
| `POST /api/sessions/<id>/questions/<ask>/answer` | `{answers}`, or `{cancel: true}` |
| `PUT /api/sessions/<id>/model`, `…/effort` | `{id}`; `{level}` |
| `DELETE /api/sessions/<id>/tasks/<task>` | stop a task the agent runs in the background |
| `POST /api/sessions/<id>/calls/<call>/background` | send the task a tool call waits on to the background |
| `POST /api/sessions/<id>/sides` | a side chat, `{text}` its first question (201, `{id}`) |
| `POST /api/sessions/<id>/sides/<side>/messages`, `…/interrupt`; `DELETE …/sides/<side>` | ask in it; stop its turn; close it |
| `GET /api/sessions/<id>/plugins/<plugin>/commands/<name>` | a plugin's `web_command` for the session's run |
| `GET /api/roles`; `PUT`, `DELETE /api/roles/<name>` | the roles, `{name: {label, description, briefing, auth}}`, with what is declared; add or replace one; delete one |
| `GET`, `POST /api/groups`; `DELETE /api/groups/<name>` | the project groups, each `{name, projects}` (`""`: projects in none); add one, `{name}` (201); delete one no project or role is in |
| `GET`, `PUT /api/settings` | this machine's settings (`settings.json`, its `groups` among them) |
| `GET`, `PUT /api/auth` | your authentications, secrets masked; save them |
| `PUT`, `DELETE /api/auth/<name>/files/<field>` | an authentication's file (the body is the file) |
| `GET`, `POST /api/agents/<name>/sign-in` | start the agent's sign-in and go on to its page (a link to follow); hand it the code, `{code}` |
| `GET /api/agents/<name>/sign-in-status` | `{signedIn}` |
| `GET /api/agents/<name>/suggestions` | what the agent's `suggest` prints: `{key: [name, ...] or why there are none}` |
| `POST /api/server/sync` | pull main, run `install.sh` (no root: what the host then lacks, it says, with the `install-host.sh` command), restart under systemd |

## Architecture

The core is five layers under [src/](src), and what is written against them beside it:
[plugins/](plugins), [agents/](agents) and [drivers/](drivers).

```
                     ┌──────────────────────────┐        ┌─────────────────────────────────┐
  implementations    │ drivers/cli              │        │ drivers/web  (own architecture) │
  (outside layers)   │  run.sh: the launcher    │        │  api/ → domain/ → infra/        │
                     └────────────┬─────────────┘        └───────────────┬─────────────────┘
                                  └─────────────────┬────────────────────┘
                                                    ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L5  DRIVER INTERFACE        src/interfaces/driver/{host,container}    composition root  ║
 ║     config: system · groups · roles · projects · scopes → resolved settings             ║
 ║     (auth.json only as a path: its secrets are read by the credential proxy alone)      ║
 ║     which plugins and which agent run  →  their stages, in order  →  a run's sandbox    ║
 ║     runs: start · resume · describe (--web) · remove · the same as a process of its own ║
 ╚══════════════╤═══════════════════════════════════╤═════════════════════════════╤════════╝
                │ loads                             │ loads                       │ relaxed:
                ▼                                   ▼                             │ uses L3
 ╔════════════════════════════════════╗  ╔═══════════════════════════════════╗    │ directly
 ║ L4  PLUGIN INTERFACE               ║  ║ L4  AGENT INTERFACE               ║    │
 ║     src/interfaces/plugin/         ║  ║     src/interfaces/agent/         ║    │
 ║     plugin.json · host/ container/ ║  ║     agent.json · host/ container/ ║    │
 ║  ┌──────────────────────────────┐  ║  ║  ┌─────────────────────────────┐  ║    │
 ║  │ plugins/*                    │  ║  ║  │ agents/claude agents/copilot│  ║    │
 ║  │  upstream-proxy → routes     │  ║  ║  │  host/routes.py             │  ║    │
 ║  │  token-auth → credentials    │  ║  ║  │  host/credentials.py        │  ║    │
 ║  └──────────────────────────────┘  ║  ║  └─────────────────────────────┘  ║    │
 ╚════════╤═══════════════════════════╝  ╚════════╤══════════════════════════╝    │
          │ the services; of sandbox,             │ the same                      │ of sandbox,
          ▼ its stage helpers alone               ▼                               ▼ the sandbox too
 ╔═════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L3  SERVICES                 src/services/<name>/{host,container}/                      ║
 ║ ┌─────────────────────────────────────────────────────────────────────────────────────┐ ║
 ║ │ sandbox                                                                             │ ║
 ║ │  stage helpers (for layers 4 and 5 and the services below)                          │ ║
 ║ │    spec.sh: pass_* · sibling_pass · on_exit · after_host_stages · die               │ ║
 ║ │    sandbox_docker, docker.py: the host's Docker for a plugin's own script           │ ║
 ║ │    container/chat-wire.mjs: the chat events every agent's bridge speaks             │ ║
 ║ │  the sandbox itself (for layer 5 alone)                                             │ ║
 ║ │    stage.py: a host stage as a process, alive while the run is                      │ ║
 ║ │    sandbox.py: the run's image and container, built · started · removed             │ ║
 ║ │    sessions.py · daemon.py · client.py · holder.py: the session daemon, one per     │ ║
 ║ │      user: every held run and its conversation, for whichever driver asks           │ ║
 ║ └─────────────────────────────────────────────────────────────────────────────────────┘ ║
 ║ ┌──────────────────┐ ┌──────────────────┐ ┌─────────────────────────────┐               ║
 ║ │ agent            │ │ credentials      │ │ credproxy                   │               ║
 ║ │ plugins say,     │ │ host/            │ │ host/      proxy.py         │               ║
 ║ │ the agent gets:  │ │  register, mint, │ │   credential_proxy_serve    │               ║
 ║ │ briefing, policy,│ │  refresh, mount  │ │   routes · auth providers   │               ║
 ║ │ launch wrapper,  │ │  at              │ │   keys never leave the host │               ║
 ║ │ its home, who it │ │  /run/credentials│ │ container/ forward.py       │               ║
 ║ │ is; its SDK, CLI │ │                  │ │   socket → loopback port    │               ║
 ║ └──────────────────┘ └──────────────────┘ └─────────────────────────────┘               ║
 ║       (no service talks to another, but for the sandbox service's stage helpers)        ║
 ╚══════════════════════════════════════════╤══════════════════════════════════════════════╝
                                            │ ONLY L3 uses L2 (strict)
                                            ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L2  DOCKER ORCHESTRATION    src/orchestration/{host,container}/                         ║
 ║  host/       the host's Docker (the broker's client, or your own docker) · the image:   ║
 ║              its tag per variant, whether it needs building, one build at a time        ║
 ║  container/  entrypoint (as root) → setpriv → agent-setup (as node): two places to run  ║
 ║              a script during the boot, which the image fills                            ║
 ╚══════════════════════════════════════════╤══════════════════════════════════════════════╝
                                            │ ONLY L2 talks to L1 (strict)
                                            ▼
 ╔═════════════════════════════════════════════════════════════════════════════════════════╗
 ║ L1  BROKER   src/broker/        root · socket-activated · typed {"v":1,"op":…} API      ║
 ╚══════════════════════════════════════════╤══════════════════════════════════════════════╝
                                            ▼
                                       Docker daemon

  beside the layers:  src/common   where the checkout is · a refusal (Die) · a line said (say)
                                   layers 3, 4 and 5 may use it; it uses nothing
```

The rules, which [tests/test_architecture.py](tests/test_architecture.py) holds the code to:

- **A layer uses only the one below it.** Layer 5 may use layer 3 as well (the driver interface
  has the sandbox service hold a run's host stage and build and start its sandbox): the one
  exception. So only the services use layer 2, and nothing but layer 2 uses the broker.
- **Components of one layer do not use each other**: no service another service, no plugin another
  plugin or the agent, no agent a plugin, no driver another driver. What a plugin has for the agent
  goes through the agent service; what one plugin takes from another (a container beside the
  sandbox) comes through its interface. One thing every service may use of another: the sandbox
  service's stage helpers (below), since a service hands the sandbox a mount or a value as a
  plugin does.
- **The sandbox service is two things, told apart by the file.** Its *stage helpers* are what a
  host stage is sourced with (`spec.sh`: `pass_*`, `sibling_pass`, `on_exit`, `after_host_stages`,
  `die`, `sandbox_docker`), the host's Docker for a plugin's own script (`docker.py`) and the
  chat events an agent's bridge speaks (`container/chat-wire.mjs`): layers 4
  and 5 and the other services may use them, and so every plugin and agent. *The sandbox itself*
  is everything else of it (`stage.py`, a host stage as a process; `sandbox.py`, a run's image and
  container: built, started, removed; the [session daemon](#the-session-daemon) and its client):
  the driver interface's alone. A plugin that could start or
  remove a run's sandbox, or talk to another run's agent, would be a second place a run is put together.
- **An implementation uses its interface and what that may use**: a plugin the plugin interface
  and the services (of the sandbox service, its stage helpers); an agent the same through the agent
  interface; a driver the driver interface alone.
- **`src/common` is beside the layers**: where the checkout is, a refusal (`Die`) and a line for
  whoever watches (`say`), which layers 3, 4 and 5 all need and which is none's own. They may use
  it, and it uses nothing. A driver gets the same names from its interface.
- **Host and container sides are apart**, the same way in every component: `host/` runs on your
  machine, `container/` in the image. The broker alone, which only ever runs on the host (as root),
  has no such split: its files are in `src/broker` itself. Neither names the other's files, and the image copies only
  `container/` directories, each under the path it has in the checkout
  (`/usr/local/lib/sandbox/<component>/container`).
- **Plugins and agents do not talk through variables.** They share one shell on the host and the
  container's environment, so they could. A plugin or an agent reads only its own variables (it
  sets them, or its manifest declares them), what the core hands every stage (below), and the
  machine's own environment. A variable another plugin or agent sets or declares is theirs: what
  several need belongs to the core.
- **A driver reads no manifest and runs no hook itself.** What the sandbox ships (plugins, agents,
  the sandbox's own settings) it asks the driver interface for (`catalog.py`), and an agent's hooks
  (its sign-in, its sign-in check, its follow-up, its suggestions) the driver interface runs for it
  and returns their results (`agents.py`: `sign_in`, `sign_in_code`, `signed_in`, `after_sign_in`,
  `suggest`). Where an agent lives and how its hooks are laid out never leave the interface, so a
  second driver uses the same code rather than a copy of it.

"Uses" is what can be read off the code: a Python import, a path into another component (sourced,
run or read), a call of a shell function another component defines, a read of a variable. A
comment may name anything.

What the core hands every stage, and so every plugin and agent may read:

| Variable | What |
|----------|------|
| `HOST_CWD` | the project's checkout on this machine; empty for a git URL or no repo |
| `REPO_URL` | the git URL the repo is cloned from: the project's URL, or its checkout's `origin` ("" for neither) |
| `RUN_ID`, `RUN_DATE`, `RESUME` | the run: its id, the day it was created, whether it is resumed |
| `AGENT`, `ENABLED_PLUGINS`, `SANDBOX_ROLE` | what runs, and as which role |
| `PROJECT_CONFIG_FILE`, `PROJECT_CONFIG_JSON`, `SANDBOX_AUTH_FILE` | the project's file, the run's merged configuration, where the authentications are (their contents never) |
| `PLUGIN_NAME`, `PLUGIN_DIR` / `AGENT_DIR` | the plugin or agent being sourced |
| `SANDBOX_WEB_BIND`, `SANDBOX_WEB_NAME`, `SANDBOX_WEB_SUBDOMAINS` | where the web UI listens, when a run is its session |
| `SANDBOX_GROUP` | the run's project group: its project's, or the one `--group` names (a project group's run, with no repo) |
| `TARGET_BRANCH` | where the run's work lands: the role's `targetBranch` for the project's group ("" for the repo's default branch, or when the project's `roleTargetBranch` is off); in the container too, where git-workspace expands its `{branch}` to the run's branch |
| in the container: `HOST_UID`, `RUN_BRANCH`, `AGENT_UI`, `AGENT_TASK`, `SANDBOX_LIB` | its user's uid, a branch it was started on, chat or terminal, its first message, where the core's container sides are |
| for the agent: `AGENT_PROMPT`, `AGENT_LAUNCH_CMD`, `AGENT_MCP_SERVERS` | its briefing, its launch command and the MCP servers plugins gave it, as the agent service has them |

The list is `STAGE_ENV` in [tests/test_architecture.py](tests/test_architecture.py), which holds
the code to it.

| Layer | Component | Host side | Container side |
|-------|-----------|-----------|----------------|
| 1 | [src/broker](src/broker) | `broker.py` (the root service), `sandbox_api.py` (the typed operations it shares with its client): see [The Docker broker](#the-docker-broker) | — |
| 2 | [src/orchestration](src/orchestration) | `sandbox_docker.py` (the host's Docker: the broker's only client, or your own docker), `image.py` (tag, inputs, one build at a time) | `entrypoint.sh` (the agent's user, `/workspace`, the root stage, the drop to `node`), `agent-setup.sh` (the agent stage), `sandbox-node-bins.sh` |
| 3 | [src/services/sandbox](src/services/sandbox) | its stage helpers: `spec.sh` (what a host stage is sourced with: `pass_*`, `sibling_pass`, `sandbox_docker`, `after_host_stages`, `on_exit`, `die`), `docker.py` (the host's Docker for a plugin's own script); the sandbox itself, for the driver interface alone: `stage.py` (a host stage as a process), `sandbox.py` (a run's image and container: built, started, removed), and the [session daemon](#the-session-daemon): `sessions.py` (every held run and its conversation), `daemon.py` (serves them on a socket), `client.py` (asks it), `holder.py` (holds one session's process) | `chat-wire.mjs`, the wire the agents' chat bridges speak (a stage helper: an agent may use it) |
| 3 | [src/services/agent](src/services/agent) | `agent-service.sh`: the agent's home for a sibling container (`AGENT_HOME_SPEC`), credentials a plugin brings (`agent_auth_provide`) | `agent-service.sh`: the briefing (`agent_brief`), the tools (`agent_mcp_server`, `mcp_tools.py`), the managed policy (`agent_settings_add`, `merge-settings.py` over `settings-base.json`), the launch command (`agent_launch_wrap`), who the agent is (`agent_identity`); `chat-bridge.mjs`, how a chat bridge finds its agent's SDK and CLI |
| 3 | [src/services/credentials](src/services/credentials) | `credentials.sh`: `register_credential`, minted once every host stage is done, refreshed for the life of the run | the files at `/run/credentials` (a read-only mount) |
| 3 | [src/services/delegation](src/services/delegation) | `contract.py`: the delegation contract (the requests an orchestrator's agent may make of the sessions of its project group, and their answers); the service's side of it (where it listens, `open` and `close`); `delegation.sh` (`delegation_serve`, a stage helper: asks the user's service for the run's socket, mounts it read-only at `/run/delegation`, closes it with the run) | `delegation.py`, the contract's client: what a plugin's tool asks through |
| 3 | [src/services/credproxy](src/services/credproxy) | `credential-proxy.sh` (`credential_proxy_serve`), `proxy.py`: see [The credential proxy](#the-credential-proxy) | `credential-proxy.sh` (`credential_proxy_forward`), `forward.py` |
| 4 | [src/interfaces/plugin](src/interfaces/plugin) | `plugins.py` (which plugins run), `plugins.sh` (sources their `host.sh` and `web.sh`; `web_*`, `plugin_siblings`, `plugin_spec`), `config.sh` (`plugin_config`) | `plugins.sh` (runs their `root-init.sh` and `agent-init.sh`, hands their `settings.json` to the agent service) |
| 4 | [src/interfaces/agent](src/interfaces/agent) | `agents.py` (which agent runs, and its version), `agents.sh` (sources its `home.sh` and `host.sh`) | `agents.sh` (runs its `agent-init.sh` and `launch.sh`, says who it is, opens and closes its briefing) |
| 5 | [src/interfaces/driver](src/interfaces/driver) | `config.py`, `scopes.py`, `auth.py`, `kernel.json` (the configuration, `REPO_URL` among it), `catalog.py` (what the sandbox ships, for a driver), `delegation.py` (the delegation contract, for the driver that serves it), `agents.py` (an agent's hooks, run for a driver), `runs.py` (a run, and what a driver may ask without starting one), `sessions.py` (the runs held on this machine, for a driver: a run as a session of the session daemon), `terminal.py` (a terminal attached to one), `stage.sh` (the host stages, in order) | `root-stage.sh`, `agent-stage.sh` (the boot's stages, in order) |
| — | [src/common](src/common) | `SANDBOX` (the checkout), `Die` (a refusal), `say` (a line said at once): for layers 3, 4 and 5 | — |

A driver is anything that starts runs for someone: [drivers/cli](drivers/cli) is `run.sh`, a run
with your terminal attached to it, [drivers/web](drivers/web) the web UI's server, and
[drivers/orchestrator](drivers/orchestrator) what an [orchestrator](#orchestrator)'s agent starts
runs through: one long-running service per user, serving every orchestrator run the delegation
contract, started by its systemd user unit or by hand, never by a run. Both use the one driver
interface: its Python (`interfaces.driver.host`: `config`, `scopes`, `auth`, `catalog`, `agents`, `runs`, `sessions`, `terminal`) in their own
process, and, for a run that must outlive them, a session: the same run as a process of its own
(`runs.command()`, which takes `run.sh`'s arguments), held by the session daemon (`sessions`).

#### The session daemon

A run that must outlive whoever started it is a **session**: its process is held, and all that
is known of it kept, by one daemon per user ([src/services/sandbox/host](src/services/sandbox/host):
`daemon.py`, started by the first driver that asks and gone again a minute after nothing runs and
nobody asks). So no driver owns a session: what the web UI started, `run.sh --list` lists, what
`run.sh` started in a terminal is on the dashboard, and neither a restart of the server nor a
closed terminal ends anything.

```
 driver (the web UI's server, run.sh)                the driver interface's sessions.py, terminal.py
      │  start · list · attach · prompt · tell · stop · remove · watch
      ▼                                             one JSON line a request, on
 session daemon   daemon.py, sessions.py           ~/.local/state/claude-sandbox/sessions/daemon.sock
      │  every session: who it is (its run, its starter's project, role and branch),
      │  and a chat's conversation: its events folded, the prompts typed before its agent
      │  was ready, the question that is open, its side chats
      ▼
 holder.py, one per session    keeps what the process prints, takes what it is sent; on pipes (a
      │                        chat) or on a terminal of its own (a run started in a terminal)
      ▼
 the run, as a process of its own (runs.command()): the host stage, the image, the container
```

- **The conversation lives in the daemon**, once. A driver is told it whole (a snapshot) and
  then event by event (`attach`), and what a list says of every session whenever that changes
  (`watch`); it keeps none of it. The web UI's server mirrors the list and adds what only a
  dashboard knows (a tool call in a few words, the run's checkout and items, the role a new run takes).
- **A session's process is its holder's**, not the daemon's: the daemon leaving, being updated
  (a driver of newer code has the running one make way, and starts its own) or crashing ends no
  session. The next daemon takes every session back from its folder, running or ended; one whose
  holder went without a word (the machine rebooted) is ended and marked lost, for its starter to resume.
- **A session runs with its starter's environment**, handed over when it is started: whichever
  driver asked first started the daemon, and its environment is nobody else's.
- **One run, one session.** A session carries a key (its project and run id); the daemon hands
  back the live one of that key rather than start a second container on its branch, whichever
  driver asks, and a resumed run takes over from its ended session: its name, and what was typed
  and picked but never reached its agent.
- **Stopping is the daemon's**: it hangs up the session's process and removes the run's container
  (`sandbox.py`), so the sandbox service is the one place a run's sandbox is built, started and ended.
- **Agent-agnostic**: the daemon knows the chat events of `container/chat-wire.mjs` and no agent;
  what a session runs (`argv`) and what it is a session of (`meta`) are its starter's business.

- **Two kinds of session.** A *chat* is an agent behind its chat bridge, on pipes: the daemon
  understands what it prints, and keeps its conversation. A *terminal* session is a run on a
  terminal of its own (its holder's), which is what `run.sh` starts in a terminal: bytes both ways,
  nothing of them understood, what it printed kept by its holder alone. Whoever attaches
  ([terminal.py](src/interfaces/driver/host/terminal.py)) is shown the last of that, then what
  comes, types into it, and has its terminal's size taken over; a daemon that went meanwhile is
  attached to anew from the last byte shown, without a word. The web UI lists a terminal session
  with its project's (it works until it ends, and is stopped and deleted there like any), and its
  page says where to attach.

A session carries what its starter says it is (`meta`): its project, role and branch; of a project
group's run (an orchestrator's) its `group`, its project empty; of a run an orchestrator started its
`parent`, that orchestrator's run id.

`run.sh --list` prints them: each session's id, project (`@<group>` for a project group's run), run,
role, parent, status, start and name;
`run.sh --attach <id>` and `run.sh --stop <id>` take a session's id or its run's.

**Where new code goes.** What every driver should see or do of a held run (a new thing to ask of
a session, a new kind of session): the session daemon, and the driver interface's `sessions`.
What Docker itself is asked (a new operation, a new field of a container):
layer 2, which only the services use. Something a plugin needs from Docker (a new kind of thing to
hand the container, a new `pass_*`): the sandbox service's stage helpers. What builds, starts or
ends a run's sandbox: the sandbox service itself, which only the driver interface uses. Something
several plugins or agents need otherwise (a credential, a proxy, a word to the agent): a service
of its own under `src/services`, with its `host/` and `container/`. A new hook for plugins or agents (a stage, a manifest key): their interface. What a
run is, or what configures it: the driver interface. A new way to start runs (a bot, a scheduler):
a directory under `drivers/`.

## How a run boots

```
run.sh (host: drivers/cli → the driver interface, src/interfaces/driver/host/runs.py, Python)
  ├─ loads the project's file, resolves the agent and the enabled plugins, validates config + capabilities
  ├─ src/interfaces/driver/host/stage.sh (one bash, alive until the container is gone; its exit hooks run then)
  │    ├─ the agent's home.sh, each enabled plugin's host.sh, then the agent's host.sh, add to the sandbox's spec (env, mounts, features)
  │    └─ mints the credentials they registered, mounts them at /run/credentials (ro), refreshes them in the background
  ├─ the sandbox service (src/services/sandbox/host/sandbox.py), handed the build args and the spec:
  │    docker build --build-arg AGENT=... --build-arg ENABLED_PLUGINS=... (skipped when nothing it reads changed)
  └─ sandbox.create + sandbox.start (the Docker broker, or your docker) → entrypoint.sh (root; layer 2)
       ├─ the agent's user takes your uid, /workspace is chowned to it
       ├─ root-stage.sh (the driver interface's)
       │    ├─ each enabled plugin's root-init.sh (setup that needs root: trust store, dockerd, packages)
       │    └─ merges settings-base.json + plugin settings.json → the agent's managedSettings path (0444)
       ├─ `setpriv` to `node`
       └─ agent-setup.sh (node; layer 2) → agent-stage.sh (the driver interface's)
            ├─ opens the briefing with the role's, bridges the host's credential proxies to their loopback ports
            ├─ the agent's agent-init.sh (seeds its own config for a non-interactive boot)
            ├─ each enabled plugin's agent-init.sh (auth, /workspace, guardrails, briefing)
            └─ the agent's launch.sh → $AGENT_LAUNCH_CMD + flags + [briefing]
                                       (run.sh --chat: → chat.mjs on the sandbox's own Node, the agent behind its chat bridge)
```

What the plugins have for the agent on the way goes through the agent service
([src/services/agent](src/services/agent)), never to the agent itself:

- **`agent_brief TEXT...`** (or its stdin) adds to the agent's briefing (Claude: system prompt;
  Copilot: first message), which opens with the briefing of the role the run takes. Stage script
  stdout is *not* visible to the agent, so anything the agent must know has to go this way. The
  agent gets it as `$AGENT_PROMPT`.
- **`agent_mcp_server NAME COMMAND [ARG...]`** gives the agent a stdio MCP server: what a plugin
  offers the agent to *call* (dev-server's server, gcp-vm's VM) is a tool, whose description says
  what it is, rather than a paragraph of the briefing. The agent gets them as `$AGENT_MCP_SERVERS`
  (`{NAME: {command, args}}`): Claude in `~/.claude.json`, Copilot with `--additional-mcp-config`
  (its chat bridge: the session's `mcpServers`). A plugin writes one with
  `src/services/agent/container/mcp_tools.py`. What the agent must *know* before it acts (its
  branch, its sudo, its tokens) stays in the briefing.
- **`agent_launch_wrap COMMAND`** has the agent started by a wrapper: `$AGENT_LAUNCH_CMD`, which is
  empty for the agent's own default (`claude`, `copilot`).
- **`agent_identity FIELD`** says who the agent is (`name`, `gitName`, `gitEmail`, `branchPrefix`,
  from its manifest), for a plugin that works in its name: git-workspace's commits and branch.

## Agents

Exactly one agent runs per container, chosen with `AGENT` (default `claude`). Every agent's files
ship in the image, but only the selected one's `install.sh` runs, so an unused agent's binaries
stay out of it; the image is tagged per agent, so switching back and forth doesn't rebuild.

| Agent | CLI | Credentials | Launched as |
|-------|-----|-------------|-------------|
| `claude` | Claude Code (`@anthropic-ai/claude-code`, npm) | a `claude-token` authentication named by `CLAUDE_AUTH`, or your login with `CLAUDE_HOME_MOUNT` (on by default); both stay on the host, behind the [credential proxy](#the-credential-proxy) | `claude --dangerously-skip-permissions --effort ${CLAUDE_EFFORT:-medium} --model ${CLAUDE_MODEL:-opus} [--append-system-prompt briefing]` |
| `copilot` | GitHub Copilot CLI (`@github/copilot`, npm) | a `copilot-token` authentication named by `COPILOT_AUTH`, or your `copilot login` with `COPILOT_HOME_MOUNT` (on by default); both stay on the host, behind the [credential proxy](#the-credential-proxy) | `copilot --allow-all [-i briefing]` |

### Anatomy of an agent

An agent is a directory under `agents/<name>/`. Only `agent.json` is required; the scripts are
**sourced**, exactly like plugin stage scripts.

| Path | Runs as | When |
|------|---------|------|
| `agent.json` | — | read on the host, before anything else |
| `install.sh` | root | image build, only for the selected agent |
| `host.sh` | you | on the host, **after** every plugin's `host.sh` |
| `agent-init.sh` | `node` | in the container, before the plugins' agent stage |
| `launch.sh` | `node` | last: turns `$AGENT_PROMPT` into flags and starts the agent |
| `web/index.tsx` | your browser | the agent's own part of the web UI, bundled with it when it is built: its items in the dashboard's menu |
| `chat.mjs` | `node` | in place of the agent's TUI for a web chat (`run.sh --chat`): drives the agent through its SDK and speaks the chat events of [src/services/sandbox/container/chat-wire.mjs](src/services/sandbox/container/chat-wire.mjs) on stdio (and finds its SDK and CLI with [src/services/agent/container/chat-bridge.mjs](src/services/agent/container/chat-bridge.mjs)) |

`agent.json` carries `name`, `description`, `managedSettings` — the path the agent reads its
managed (enterprise) policy from, which is where plugin `settings.json` fragments are merged.
Omit it and no policy file is written. Like a plugin, it declares the types of authentication its
settings take in `authTypes` (see [Authentications](#authentications--configclaude-sandboxauthjson)). An optional `git` block names the agent in the repo, and
`git-workspace` reads it:

```json
"git": { "branchPrefix": "claude-code", "userName": "Claude Code" }
```

The branch becomes `<branchPrefix>/<yyyymmdd>-<RUN_ID>` and commits are authored under that name;
an agent that omits the block falls back to its own directory name (`copilot/20260902-1a2b3c`).
The email defaults to `<agent>@sandbox.local`. An optional `userEmail` replaces it, but GitHub
credits a commit to whichever account has registered its email, so never use an address you
don't control: `claude-code@anthropic.com` showed a stranger's account as the author of every
commit. A project group overrides the prefix, for every project of it, with
`.plugins["git-workspace"].branchPrefix` in its settings (`groups/<name>.json`).

An optional `settings` list declares the agent's own variables (`CLAUDE_EFFORT`, its token) for
the web UI's settings form, as a plugin's do: see [Declaring settings](#declaring-settings).

An optional `signIn` is the command that signs the agent's CLI on the host in again, as the web
server's user: it prints a link to sign in at, then reads the code that page ends on from stdin
(`["claude", "auth", "login"]`). The driver interface runs it, and the agent's other hooks below,
for whichever driver asks (`src/interfaces/driver/host/agents.py`), from the PATH or `~/.local/bin`; the dashboard's
Agents settings offer it when the agent's `web/index.tsx` puts a `SignInRow` in its `Rows` and a
`SignIn` in its `Always`
([web/src/components/common/SignInButton.tsx](web/src/components/common/SignInButton.tsx); see
[web/src/plugins.ts](web/src/plugins.ts)'s `AgentUI`): `POST /api/agents/<name>/sign-in/start`
starts the command and answers its link (`{"url": …}`, which the page opens in a new tab),
`POST /api/agents/<name>/sign-in` with `{"code": …}` hands it the code. Both are POSTs, so the
server's Origin check stops another site from starting a sign-in (and cancelling yours).
An optional `signedIn` is a command that exits 0 while the CLI is signed in
(`["claude", "auth", "status"]`): with it, `GET /api/agents/<name>/sign-in-status` answers
`{"signedIn": …}`, the agent's row says which, and `SignIn` asks to sign in again when it is not.
An optional `after-sign-in.sh` in the agent's directory is what runs (`sh`, as the driver's
user) once a sign-in succeeded, e.g. to hand the new login to the runs still going. Claude needs
none: its runs never hold the login, the proxy reads it from your `~/.claude` on every request.
An optional `forget-run.sh` runs the same way, with `RUN_ID` set, once a run is gone for good (its
last session deleted in the web UI): it deletes what the agent keeps of the run on this machine.
Claude's and Copilot's delete the run's home copy, conversations included.
An optional `suggest` is a command, run in the agent's directory with its `system` settings as
their variables, that prints JSON: `{key: [name, ...]}`, or for a key a message saying why there
are none. A list setting whose `items` name one of its keys (`"suggest": "connectors"`) is a
checkbox per name in the settings form, ticked for those in the list (and one ticked that is no
longer there, to untick); with none of either, nothing (nor where the agent says why it lists
none) (`GET /api/agents/<name>/suggestions`; the server gives such items `suggestFrom`, that path).
Claude's is `host/routes.py --suggest`: your claude.ai connectors and your Claude config's MCP servers.

Claude's `home.sh` mounts a copy of the host's `~/.claude` (or `$CLAUDE_HOME_DIR`) at
`/home/node/.claude` while `CLAUDE_HOME_MOUNT` is on (the default; `0` leaves it out, and
`CLAUDE_AUTH` is needed): the run's own, at `~/.local/state/claude-sandbox/claude-home/<RUN_ID>`,
taken afresh at every start without your projects' conversations (`/workspace`'s memory included),
and cut back to the run's conversation when it exits; deleting the run's session in the web UI
deletes it (`forget-run.sh`). **Without `.credentials.json`** (your login,
and `mcpOAuth`, your MCP servers' OAuth tokens) and without a `.claude.json` in it: nothing of the
copy goes back to yours, so hooks or settings the agent writes never run on this machine.

### Claude's credentials and MCP servers stay on the host

Claude's `host.sh` declares routes for the [credential proxy](#the-credential-proxy)
(`host/routes.py` works them out, `host/credentials.py` is the provider the proxy loads):

- **`anthropic`**: Anthropic's API (`/v1/messages`, `/v1/models`; `GET` and `POST`), with the
  `claude-token` `CLAUDE_AUTH` names, else your login from `~/.claude/.credentials.json`. The proxy
  refreshes the login itself, under a lock on that directory, and writes it back, so your own
  Claude Code on this machine goes on with it, and a sign-in on the dashboard takes effect at once.
  The container gets `ANTHROPIC_BASE_URL=http://127.0.0.1:47920` and
  `CLAUDE_CODE_OAUTH_TOKEN=proxied-on-the-host`. A plugin that brings Claude's credentials itself
  (`agent_auth_provide`, with neither of the two) gets no route.
- **MCP**: what the claude agent's `mcp` setting allows, `{"connectors": [...], "servers": [...]}`.
  It is of scope `role`, so a role sets it per project group (`groupSettings`); **unset, a run
  reaches no MCP server** but the image's own Playwright one. The settings form lists yours, on
  this machine, a checkbox each: what is ticked, the run reaches (agent.json's `suggest`).
  - `connectors`: claude.ai connectors by name or id. `host/routes.py` lists yours with your login
    (a `claude-token` cannot) at each start; each allowed one goes into the run's config as an
    `http` server `claude_ai_<Name>` at `http://127.0.0.1:47921/v1/mcp/<id>`, with the session
    headers Claude Code sends its own connectors (`X-Mcp-Client-Session-Id`,
    `X-Claude-Code-Session-Id`, one id per start; the proxy answers 400 without them), the route
    `claude-connectors` to `https://mcp-proxy.anthropic.com` letting through those paths alone,
    with your login. Claude Code in the container lists none itself (`ENABLE_CLAUDEAI_MCP_SERVERS=false`).
  - `servers`: MCP servers of your Claude config by name (`claude mcp add --scope user`, in
    `~/.claude.json`, or a `.claude.json` in `$CLAUDE_HOME_DIR`). A remote one (`http`, `sse`) gets
    a route of its own, `mcp-<name>`, from port 47922 on, to its origin (an `http` server's path
    alone), with the headers your config gives it and the OAuth token your Claude Code keeps for it
    (`mcpOAuth`), refreshed on the host where its authorization server says how. A `stdio` one
    runs in the container as configured: what its `env` holds, the agent has.

  The run's `~/.claude.json` gets these and Playwright's, no others (`agent-init.sh`). A name
  that is not there stops the start, saying which there are.

```json
// roles.json
{"coder": {"groupSettings": {"work": {"agents": {"claude": {"mcp": {
  "connectors": ["Linear"], "servers": ["sentry"]}}}}}}}
```
Copilot's `home.sh` does the same with `~/.copilot` (or `$COPILOT_HOME_DIR`) at `/home/node/.copilot`
while `COPILOT_HOME_MOUNT` is on (`0`: `COPILOT_AUTH` is needed), at
`~/.local/state/claude-sandbox/copilot-home/<RUN_ID>`, keeping the run's sessions (`session-state/`)
across starts until the run's session is deleted in the web UI; nothing of it goes back to yours. Its `config.json` comes **without the tokens** a
plain-text login keeps there (`copilotTokens`, `copilot_tokens`, and MCP servers' `authTokens`;
`host/strip-config.py`), or not at all where it is not JSON.

### Copilot's token stays on the host

Copilot's `host.sh` declares two routes for the [credential proxy](#the-credential-proxy)
(`host/routes.py`; `host/credentials.py` is the provider): `github`, GitHub's API with only its
`/copilot_internal/` paths (`GET`, `POST`), and `copilot-api`, the Copilot API GitHub names for the
account (`/copilot_internal/user`'s `endpoints.api`, asked on the host at each start;
`https://api.githubcopilot.com` when it cannot be). Both add the `copilot-token` `COPILOT_AUTH` names,
else the token of the account `copilot login` last signed in, which Copilot CLI stores in
`config.json` when it stores tokens as plain text (no system keychain, or
`"storeTokenPlaintext": true`; a login in a keychain cannot be used: pick a `copilot-token`). The
container gets `COPILOT_DEBUG_GITHUB_API_URL=http://127.0.0.1:47930`,
`COPILOT_API_URL=http://127.0.0.1:47931` and `COPILOT_GITHUB_TOKEN=proxied-on-the-host`; Copilot CLI
1.0.120 sends every request of both there. So a `gho_` login, good for every repo of yours, reaches
only Copilot's part of GitHub's API.

Because `host.sh` runs after the plugin host stage, it can ask the agent service whether a plugin
supplies credentials itself (`agent_auth_provide` in that plugin's `host.sh`) and skip its own
token check:

```sh
# shellcheck shell=bash
agent_auth_provided || : "${COPILOT_TOKEN:?must be set}"
pass_env COPILOT_TOKEN
```

## Plugins

All plugins ship in the image, and every one is off until switched on. A plugin with a switch
runs when a project's file switches it on (`.plugins["<name>"].enabled`: `true`/`false`, or
`1|yes|on` / `0|no|off`; anything else aborts the run). A plugin its settings run
(`"enabledBy": "settings"`) has no switch: it runs once the run's configuration — the project's
file, its group's, its role's — gives any of its settings a value other than an empty one
(`null`, `""`, `[]`, `{}`). Those are git-workspace (a project's repo, or its project group's settings)
and token-auth (set up by its role), permissions, virtualization and project-setup (a switch or a list of theirs set),
and upstream-proxy (a route). A form leaves a switch at its default unset, so with none of its
switches on such a plugin stays off; a project's form shows such a plugin only where it has
settings to make there. A plugin whose
`requiredAgent` is not the running agent is skipped, however it is set; its settings stay in the
file for when that agent runs again.

`run.sh` passes the resolved set to `docker build` as the `ENABLED_PLUGINS` build arg, so only
enabled plugins' `install.sh` execute and a disabled plugin's dependencies stay out of the image
— changing the mix means the next `./run.sh` rebuilds those layers.

| Plugin | Priority | Default | Agent | Provides | Requires | Owns |
|--------|---------:|---------|-------|----------|----------|------|
| `ca-certs` | 1 | off | any | `ca-certs` | — | installs the host's extra root CAs (or `$CA_CERTS_DIR`) into the container trust store; sets `NODE_EXTRA_CA_CERTS` / `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` |
| `netbird` | 5 | off | any | `mesh-network` | — | NetBird client install; enrols the container as its own peer (`sandbox-<RUN_ID>`), adding `NET_ADMIN` + `/dev/net/tun`. With a `netbird-pat` authentication (`NB_AUTH`), the host mints a single-use, ephemeral setup key for each run (expiring after `keyExpiry` seconds, default 600; joining only `groups`) and deletes it and the run's peer when the run ends; the PAT never enters the container. A `netbird-setup-key` is the weaker fallback: passed in as is, readable and reusable by the agent while valid |
| `token-auth` | 10 | on | any | `token-auth` | — | every short-lived token, minted on the host from what never enters the container and refreshed for the life of the run (`src/services/credentials/host/credentials.sh`), mounted read-only at `/run/credentials`; one entry of `.tokens` per kind, each naming an authentication, and only the configured kinds' tools built in (no tokens: nothing). See [Tokens](#tokens-token-auth). `github-app`: `gh` CLI install; App installation tokens (re-minted every 40 min): `github-token`, scoped to the run's repo (push, pull requests, issues), and `github-token-all`, every repo of the App read-only plus issues; `gh auth login` with the first, and `gh` (`github-app/bin/gh`) and git use the second for any other repo; `gh pr create` on the run's repo targets the core's `TARGET_BRANCH` unless it names a `--base`; briefs the agent on what its token may do, by its role's `access` (what to do with it, such as opening a pull request, is the role's briefing's to say); lists the project's pull requests and issues on the page. `gcp-service-account`: Google Cloud CLI install; 1h service-account tokens made the container's ambient identity: `gcloud` reads the token file, a stand-in GCE metadata server serves the client libraries |
| `upstream-proxy` | 15 | on | any | `upstream-proxy` | — | the project's routes through the core [credential proxy](#the-credential-proxy): credential-injecting reverse proxies on the HOST, one per route, shared by all of a project's running sandboxes, bind-mounted (read-only) as unix sockets and bridged to loopback ports; no routes configured → does nothing |
| `git-workspace` | 20 | on | any | `workspace` | — | clone the `origin` remote of `run.sh`'s cwd (or the project's URL) into `/workspace` with whatever credentials the run has, or for a project with no repo start an empty one there; per-run branch named after the agent (or `$BRANCH_PREFIX`) and the date, or the existing branch `run.sh --branch` names (`RUN_BRANCH`: a pull request's, which the guard then lets it push), its commit identity, resume briefing; a briefing that says where the clone is, on which branch, and where its work lands (the core's `TARGET_BRANCH`, a role's `targetBranch` for the project's group, which runs also cut their branch from when the project sets no `baseBranch`), and nothing of what to do with it (commit, push, open a pull request: the role's briefing's to say, as `examples/roles/coder.json` does); with `branchGuard` (default on) a git `pre-push` hook, for every agent, pushes nothing but that branch |
| `vs-code` | 15 | on | any | `workspace-mirror` | — | bind-mounts `~/.agent-workspaces/<project>-<date>-<RUN_ID>` (created if missing) at `/workspace`, so the agent's checkout is visible on the host; removed when the container exits, always (what the agent's own containers wrote there as another user, which your `rm` cannot delete, is removed by root in a throwaway container of the sandbox's image); complements `git-workspace` |
| `permissions` | 25 | off | any | `permissions` | — | what the agent may run as root, all off by default: `.sudo` gives passwordless `sudo` for everything; `.tools` for chosen tools only — `apt` (`apt`, `apt-get`, `dpkg`), `npm`, `pip` (`pip`, `pip3`), `chown` (`chown`, `chmod`), `mount` (`mount`, `umount`), `network` (`ip`, `iptables`, `ip6tables`), `tcpdump`, `strace` — building into the image those it lacks; `.homeInstalls` points `npm -g`/`pip` at the agent's home, no root needed; `.docker` installs Docker Engine, CLI, compose and buildx, runs the sandbox under the host's [Sysbox](https://github.com/nestybox/sysbox) runtime (`--runtime=sysbox-runc`, refuses to start without it) and starts a Docker daemon of its own inside, so the agent sees neither the host's containers nor another sandbox's; `.kvm` passes the host's `/dev/kvm` through (refuses to start without it) and installs QEMU; briefs the agent on what it may do. Most of these can make the agent root, so they are conveniences, not a boundary |
| `project-setup` | 25 | on | any | `project-setup` | — | sets the sandbox up for the target repo, from its project config: builds into the image (at `docker build`, so a change rebuilds it) the project's Node.js named by `.node` (a major, `"22"`, or an exact release, `"22.13.0"`, from nodejs.org into `/opt/node`, on PATH; unset, the agent's shell has no `node`, `npm` or `npx`, and `.npm` is refused), the recipes in `.tools` (`python-pip`, `terraform`, `ruff`, `chromium` — the Debian browser Claude's Playwright MCP drives — and `playwright`, its own Chromium in `/ms-playwright`; all of them when unset, none for `[]`) and the packages in `.apt`, `.npm` (global) and `.pip`; then runs the `.setup` shell commands (installing dependencies, building) as the agent user in the provisioned `/workspace` at every boot; the core image has only what a fresh Debian (trixie) has, plus `jq`, and a Node.js of the sandbox's own (copied from the official `node` image into `/opt/sandbox-node`, off the agent's PATH) that the agent's CLI, its chat bridge and its MCP servers run on |
| `dev-server` | 28 | on | any | `dev-server` | — | starts the project's server (`.plugins["dev-server"].command`) in `/workspace` at every boot, after `project-setup`, for the agent's own checks (its MCP tools, `bin/mcp-server`, over `bin/sandbox-server`, restart it), unpublished; with a `.port`, runs the same command in a sibling container on the HOST from the run's checkout (`vs-code`'s mirror), after `.demoSetup`, restarted on every change, with what the [sibling plugins](#sibling-plugins) hand the sandbox (and, with `.agentHome` true, the agent's home: your Claude login), and publishes that port as a button on the run's session; see [Dev server](#dev-server); nothing configured → does nothing |
| `orchestrator` | 60 | off | any | `orchestration` | — | makes a project group's run an [orchestrator](#orchestrator): its agent's tools (an MCP server, `bin/orchestrator-mcp`) start sessions on the group's projects as other roles and steer them, through the run's socket, which the user's orchestrator service on the HOST (`drivers/orchestrator`) opens for it (`delegation_serve`); switched on per role and project group (`groupSettings.<group>.plugins.orchestrator.enabled`), with `maxSessions` (default 3) and `roles` (the roles it may start; any but its own when empty) |
| `gcp-vm` | 26 | off | any | `gcp-vm` | — | one Compute Engine VM per sandbox, nested KVM on: a broker on the HOST (`host/broker.py`, one per run) creates it as the `gcp-service-account` authentication `.auth` names (which never enters the container) when the agent calls its `start` tool (`bin/mcp-server`, over `vm up`), relays `ssh vm` to it through a unix socket, and deletes it on `vm down`, after 5 minutes with no connection and none of the agent's processes in it, when the run ends and (Google) 5 hours after it started; its `status` tool tells the agent when the project's quota has room again; installs `ssh`; see [Google Cloud VMs](#google-cloud-vms) |

Disable them all and the agent starts plain, in an empty `/workspace` with no GitHub access.

## Anatomy of a plugin

A plugin is a directory under `plugins/<name>/`. Every file is optional except `plugin.json`.
Each script belongs to exactly one privilege stage, and all of them are **sourced** (not
executed), so their `export`s survive into the rest of the boot sequence.

| Path | Runs as | When |
|------|---------|------|
| `plugin.json` | — | read on the host before anything else |
| `install.sh` | root | image build, only if the plugin is enabled |
| `host.sh` | you | on the host, before `docker run` |
| `web.sh` | you | on the host, by `run.sh --web`, whenever the web UI draws the project |
| `web/index.tsx` | your browser | the plugin's own part of the web UI, bundled with it when it is built (see [`web.sh`](#websh--web-stage-your-user)) |
| `root-init.sh` | root | in the container, for setup that needs root |
| `agent-init.sh` | `node` | in the container, just before Claude starts |
| `settings.json` | — | merged into the managed policy at boot |
| `bin/` | `node` | world-executable helpers (hook scripts, the agent stage's daemons), chmod 555 |
| `tests/` | — | the plugin's tests (`unit/`, `integration/`), run by pytest (and vitest for `web/`); kept out of the image |

Everything lands root-owned and read-only under `/opt/plugins`, so the agent does not edit its
guardrails by accident. Guardrails only: the agent can be root in its container (the `docker`
group), so nothing in the image holds against it.

### `plugin.json` — the manifest

```json
{
  "name": "netbird",
  "description": "Enrolls the container as its own NetBird peer, so the agent reaches a private mesh network without the host's peer or the NetBird PAT ever entering the sandbox.",
  "priority": 5,
  "provides": ["mesh-network"],
  "requires": [],
  "requiredEnv": ["NB_AUTH"]
}
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `name` | string | — | Informational; the directory name is what actually identifies the plugin. |
| `description` | string | — | Informational. |
| `priority` | number | `50` | Ordering for *all* stages. Lower runs first; ties break alphabetically. Auth (10) before workspace (20) before guards (30) before launch wrappers (40). |
| `enabledBy` | string | `"switch"` | What runs it: `"switch"`, the project's `.plugins["<name>"].enabled`; `"settings"`, any of its settings set, in whichever file (no switch; an `enabled` is refused). |
| `requiredAgent` | string | — | Agent this plugin only makes sense for (`claude`, `copilot`, …). Under any other agent the plugin is skipped silently, even if it is enabled. Omit for agent-agnostic plugins. |
| `provides` | string[] | `[]` | Capability names this plugin satisfies (`workspace`, `token-auth`, …). Free-form strings; matching is by exact name. |
| `requires` | string[] | `[]` | Capabilities that must be provided by *some* enabled plugin. Otherwise the run aborts on the host, listing the plugins that could provide it. |
| `conflicts` | string[] | `[]` | Plugin names that must not be enabled at the same time. |
| `requiredEnv` | string[] | `[]` | Variables of its declared settings that must be non-empty while this plugin is enabled (the form marks those settings required). |
| `sibling` | bool | `false` | What its host.sh hands the sandbox (or, through `sibling_pass`, siblings alone) and its container stages fit any container of the run's own beside the sandbox too, which then takes them; see [Sibling plugins](#sibling-plugins). |
| `scope` | string | `"project"` | The layer its switch (`enabled`) and its settings are made on: `system` or `project` (`group`: a setting a project group shares with every project of it, such as git-workspace's branch prefix, commit author and branch guard; `role`: one a role sets per project group, token-auth's tokens). See [Declaring settings](#declaring-settings). |
| `title` | string | — | Its readable name (`"CA certificates"`), which titles its section in the settings form, or heads its settings in a section the sandbox defines. Required. |
| `section` | string | its `title` | Where the settings form shows its switch and settings: a section the sandbox defines, by key (`"agent"`), else its own, titled so. |
| `settings` | object[] | `[]` | The settings this plugin reads, for the web UI's settings form. See [Declaring settings](#declaring-settings). |
| `authTypes` | object | `{}` | The types of [authentication](#authentications--configclaude-sandboxauthjson) its settings take, each with what it holds: `{"<type>": {"required": [...], "optional": [...], "secrets": [...]}}`. |

Validation (`conflicts`, `requiredEnv`, `requires`) runs on the host **before** the image is
built, so misconfiguration fails fast and cheaply.

### Sibling plugins

A plugin may start a container of the run's own beside the sandbox (`dev-server`'s demo
container) without knowing which other plugins it should take from, and they need not know it.
The host stage keeps which `SANDBOX_SPEC` entries each plugin's `host.sh` added. `plugin_siblings` lists
the enabled plugins whose manifest says `"sibling": true` (and whose host stage ran already: a lower
priority), and `plugin_spec <plugin>...` puts their entries into `PLUGIN_SPEC` (`sandbox_docker spec`
makes them `sandbox.create`'s fields). A plugin hands a sibling something other than the sandbox
with `sibling_pass <pass_ helper> ARG...`: what goes through it reaches siblings alone, and once a
plugin calls it (with no arguments: to hand them nothing) a sibling takes only that, not a copy of
its sandbox entries; `upstream-proxy` hands each its own routes this way (the core's
`credential_proxy_serve` does it for a plugin). The
container runs their `root-init.sh` and `agent-init.sh` itself, and the credential proxy's forwarder, from the plugin interface
(`/usr/local/lib/sandbox/interfaces/plugin/container/plugins.sh`) with `ENABLED_PLUGINS` set to them. Declare `sibling` only for what any such container may have:
`upstream-proxy` (sockets, no secret), `ca-certs` and `permissions` (the demo runs the agent's code,
with what the agent may do: its sudo, Docker and KVM). The agent's home is offered
apart: an agent's `home.sh` runs before every plugin's host stage, and what it adds to
`SANDBOX_SPEC` is kept by the agent service in `AGENT_HOME_SPEC` (the run's copy of `~/.claude`, without its credentials,
or of `~/.copilot`, without its login). `dev-server`'s demo takes it only with `.agentHome` true.

### Declaring settings

Every setting a project can make in its file is declared by its owner — a plugin
in its `plugin.json`, an agent in its `agent.json`, the sandbox itself in
[src/interfaces/driver/host/kernel.json](src/interfaces/driver/host/kernel.json) — as a `settings` list. It sits with its owner in the file:
the sandbox's at the top (`"agent": "copilot"`), an agent's under `.agents["<agent>"]`, a
plugin's in its own section, `.plugins["<plugin>"]`. The web UI draws its settings form from
these, and the web server (`drivers/web/domain/projects.py`) checks values against them before it writes the file.

```json
"settings": [
  { "key": "branchPrefix", "scope": "group", "type": "string", "label": "Branch prefix",
    "description": "Leading segment of each run's branch.", "placeholder": "claude-code" },
  { "key": "homeMount", "env": "CLAUDE_HOME_MOUNT", "type": "boolean", "label": "Mount ~/.claude", "default": true }
]
```

#### Layers: the system, its project groups, the projects and the roles

A plugin or an agent exposes each of its settings on a layer, its `scope` (on the setting, else on
the manifest, else `project`), and the setting is made in that layer's file and nowhere else:

| Layer | `scope` | File | For |
|-------|---------|------|-----|
| Machine-wide | `system` | `~/.config/claude-sandbox/settings.json` (the menu's **General**, **Agents** and **Projects**) | what concerns every sandbox on this machine: the project groups (`"groups"`), an agent's config directory, whether it is mounted, its token; the CA certificates |
| Per project group | `group` | `~/.config/claude-sandbox/groups/<name>.json` (a group's row in the menu's **Projects**; optional) | what every project of the group shares: who works on the repo (git-workspace's `branchPrefix`, `userName`, `userEmail`, `branchGuard`) |
| Per project | `project` | `~/.config/claude-sandbox/projects/<name>.json` (a project's gear) | everything else: its group (`"group"`, one of the system's, required), its repo, which agent runs and how, what it may do (sudo), its Node and setup, its dev server, its routes, where its notifications go |
| Per role and group | `role` | a role in `~/.config/claude-sandbox/roles.json` (the menu's **Roles**) | for each project group, in the project file's shape: its authentication methods (token-auth's `tokens`) and where its work lands (the sandbox's own `targetBranch`, at the top of a group's part): `"groupSettings": {"<group>": {"plugins": { … }}}` |

A role is otherwise a `label`, a `description` and a `briefing`, the text its agent starts with.
Every project can be started as every role; a run takes its project group's settings and the
role's for that group (their defaults without either). A run's configuration is the files laid side by
side (`src/interfaces/driver/host/scopes.py`); a key in another layer's file is refused.

[examples/](examples) holds files to start from: `settings.json` (the `personal` group),
`roles/coder.json` (a `roles.json` with the `coder` role: tests first, then a pull request and its
CI), `roles/reviewer.json` (one that reviews a pull request and may merge it, steered by nothing in
it), each with a GitHub App for the `personal` group, and `projects/claude-sandbox.json` (this
repository's own project, in that group, which runs the web UI as its dev server). `tests/test_manifests.py` keeps each one a valid file of its layer.

#### Sections

The form has no groups of its own: it is one list of sections. The sandbox defines some in
`kernel.json` (`general`; `agent`: which agent a project runs and how; `agents`: what each agent takes
from this machine, in Settings), and each owner puts each setting, with `section`, in one of
those (by its key), there under the owner's readable name (its manifest's `title`), or in a
section of its own (by its title); without one, a setting goes in the manifest's `section`, else
in a section titled with the owner's `title`, which also holds a plugin's switch. A section of an agent's or a plugin's own is its alone: no other owner can put a setting
in it. A plugin may be one agent's alone (`requiredAgent`), its settings with it; an agent's
settings are never tied to a plugin.

```json
{ "name": "claude", "title": "Claude Code", "scope": "project", "section": "agents",
  "settings": [
    { "key": "effort", "section": "agent", "type": "enum", "choices": ["low", "high"] },
    { "key": "homeDir", "scope": "system", "type": "path" }
  ] }
```

Each entry names its `key` in its owner's section. A plugin's stages read it there with
`plugin_config`; with `env`, `run.sh` hands every stage its value as that variable too
(`$CLAUDE_HOME_MOUNT`, a switch as `1`/`0`), which is how the agents, the sandbox's own
settings and most plugins read theirs. The rest:

| Key | Meaning |
|-----|---------|
| `type` | `boolean` (a switch), `string`, `path` (a text field), `text` (several lines), `integer` (with optional `min`/`max`), `enum` (a dropdown of `choices`), `list` (of `items`, itself a type: a list of enums is a set of checkboxes), `map` (name → value pairs), `object` (its own `fields`), `json` (anything, edited as JSON), `auth` (the name of one of your [authentications](#authentications--configclaude-sandboxauthjson) of the type(s) its `auth` names: a dropdown of those configured, see there) |
| `label`, `description` | What the form shows. |
| `default` | What applies while it is unset; shown as the placeholder or the switch's resting state. Informational: the owner still applies its own default. |
| `placeholder` | An example value, for settings without a fixed default. |
| `required` | The value must be set (inside an `object`; a plugin's `requiredEnv` is marked as well). |
| `pattern` | A regular expression a string must match whole. |
| `monospace` | Draw the field in a fixed-width font (commands, paths). |
| `when` | Inside an `object`: show (and check) the field only while a sibling has one of these values, e.g. `{"type": ["header", "bearer"]}`. |
| `title` | On a list's `object` items: the field whose value titles each item. |
| `scope` | The layer it is made on: `system`, `group`, `project` or `role` (default: its manifest's). |
| `section` | Where the form shows it: a section the sandbox defines (its key), else one of its owner's own (its title). Default: its manifest's. |

`tests/test_manifests.py` keeps the declarations sound: every setting has a key, unique to its
owner, no two owners read the same variable, and no owner shows a setting in another's section.

### `install.sh` — build stage (root)

A plain `#!/bin/sh` script run by `RUN` in the Dockerfile, once per image build, only when the
plugin appears in `ENABLED_PLUGINS`. No plugin variables are available here — the build arg is
the only input. Use it to install packages the plugin needs and nothing else. Every plugin's runs in one layer;
project-setup's alone runs in two of its own, `install.sh tools` (its heavy recipes, Chromium and
Playwright, keyed on `BUILD_TOOLS` alone so most projects share it) before that layer and
`install.sh extras` (the project's Node and packages) after it, so a project's own packages or
plugin mix never rebuild the recipes:

```sh
#!/bin/sh
set -eu
python3 -m venv /opt/mytool
/opt/mytool/bin/pip install --no-cache-dir mytool
ln -sf /opt/mytool/bin/mytool /usr/local/bin/mytool
```

Install outside `/workspace` and prefer isolated locations (a venv, `/opt/<name>`) so plugins
can't perturb each other.

### `host.sh` — host stage (your user)

Sourced in bash (`src/interfaces/driver/host/stage.sh`, which `run.sh` starts once it has resolved the run) with
your environment and the project's settings as their variables (your environment never sets
one of those). Every enabled plugin's `host.sh`
and then the agent's are sourced into that one shell: a variable one sets would be seen by the next,
which is why reading another plugin's is [refused](#architecture) (what several need is the core's),
and what one exports reaches `docker` too. The shell lives until the container is gone, which is
when the `on_exit` hooks run. This is where long-lived credentials are read; they must never be
handed to the container verbatim.

Available context:

| Variable | Meaning |
|----------|---------|
| `$PLUGIN_NAME` | this plugin's directory name |
| `$PLUGIN_DIR` | absolute path to `plugins/<name>` on the host |
| `$ENABLED_PLUGINS` | space-separated, priority-ordered list of enabled plugins |
| the declared settings | exported by `run.sh` from the project's file, each as its `env` |

Available helpers:

| Helper | Effect |
|--------|--------|
| `pass_env VAR...` | hands the container each var that is set and non-empty as its environment; silently skips the rest |
| `pass_value NAME VALUE` | the same for a value the host computed (e.g. a file's contents) |
| `pass_mount HOST_PATH CONTAINER_PATH [ro\|rw]` | mounts the host path; aborts if it does not exist. Where the [Docker broker](#the-docker-broker) runs it must be yours, under your home, `/tmp`, `/var/tmp` or `/run/user/<uid>`, with no symlink on the way |
| `pass_feature NAME` | what the container may do beyond the ordinary, from a closed list: `tun` (a tun device and `NET_ADMIN`, netbird's), `net_admin`, `kvm` (`/dev/kvm`), `sysbox` (the Sysbox runtime) |
| `pass_port CONTAINER_PORT [HOST_PORT] [HOST_IP]` | publishes a port on this machine (`127.0.0.1`, a port Docker picks, by default; a host port 1024 or above) |
| `sandbox_docker OP [JSON\|-]` | the host's Docker, through the broker where there is one: an op of the [sandbox API](#the-docker-broker), its result as JSON (`sandbox_docker run JSON`: create and start; `sandbox_docker spec ENTRY…`: what the helpers above collected, as `sandbox.create`'s fields). `-` reads the JSON (`spec -`: the entries, NUL-separated) from stdin: pass anything holding an env value that way, never as an argument, which every user on the machine can read |
| `sibling_pass [HELPER ARG...]` | runs one of the `pass_` helpers above for the run's [sibling containers](#sibling-plugins) (dev-server's demo) instead of the sandbox; once called, siblings take only what came this way from the plugin, not a copy of its sandbox entries |
| `after_host_stages FUNCTION` | runs the shell function `FUNCTION` once every host stage (every plugin's, then the agent's) is done, before the build: for what must see the whole spec settled, as the credentials service's first mint |
| `register_credential NAME INTERVAL FUNCTION` | the [credentials service](#tokens-token-auth): what `FUNCTION` prints is minted once every host stage is done, mounted read-only at `/run/credentials/NAME` and refreshed every `INTERVAL` seconds for the life of the run |
| `credential_proxy_serve NAME ROUTES_JSON` | the [credential proxy](#the-credential-proxy): routes whose credentials stay on the host |
| `agent_auth_provide` | the agent service: tells the agent's host stage that this plugin supplies its credentials, so the agent's own token is no longer required |
| `die MESSAGE` | prints the message and aborts the run |
| `plugin_config FILTER [DEFAULT]` | a scalar from this plugin's section of the project config file (see below) |
| `plugin_config_json FILTER [DEFAULT]` | the same, as raw JSON, for objects and arrays |

Recognised output:

| Variable | Effect |
|----------|--------|
| `SANDBOX_SPEC` | the array the helpers append to: typed entries (`env:NAME=VALUE`, `mount:ro\|rw:TARGET:SOURCE`, `feature:NAME`, `port:CONTAINER:HOST_PORT:HOST_IP`), never `docker run` flags |

```sh
# shellcheck shell=bash
# GH_APP_ID and GH_PRIVATE_KEY_FILE are filled from the authentication GH_AUTH names.
[ -f "$GH_PRIVATE_KEY_FILE" ] || die "my-plugin: the App has no private key yet: upload it in the sandbox settings."
pass_value GH_HOST "${GH_HOST:-github.com}"

# REPO_URL is the core's: the project's git URL, or its checkout's origin.
pass_value MY_REPO "$("$PLUGIN_DIR/host/repo-name.py" "$REPO_URL")"

# A token for it, minted on the host and refreshed for the life of the run (/run/credentials/my-token).
MY_PLUGIN_DIR=$PLUGIN_DIR   # $PLUGIN_DIR is gone by the time the function runs
my_plugin_mint() { "$MY_PLUGIN_DIR/host/mint.py" "$REPO_URL"; }
register_credential my-token 2400 my_plugin_mint
```

Validation that can be done here should be done here: it runs before the build.

#### Short-lived credentials

A token derived from something long-lived — an App private key, your own cloud login — is
token-auth's, never another plugin's: it is minted on the host, never in the container, and the
container reads it under `/run/credentials`. A plugin that reads a file there requires the
`token-auth` capability. See [Tokens](#tokens-token-auth).

### `web.sh` — web stage (your user)

Sourced by `run.sh --web`, which the web UI runs in a project to learn what to draw for it. The
agent and the plugins are resolved exactly as for a run — same project settings — but nothing is validated, built or started, so keep it quick and never `die` over
something a run would need. The web UI itself knows nothing about any plugin: it draws what these
calls describe.

The page has two places for what a plugin shows: **sections** of the project's panel (pull
requests, issues, …) and a **session's window**, where an item is a small
button with its status mark and `ref` that opens its `url` in a tab of its own (a run's pull
request, with its CI). An item is `{title, url}` plus optional `ref` (a short id shown first,
`#12`), `note` (`Draft`), `status` (`ok`, `fail` or `pending`: a mark before it, e.g. CI) with its
`status_text`, `icon` (one of the page's, drawn before the `ref`: `vm`; one it lacks, none), and
any field a later plugin may read.

| Call | Puts on the page |
|------|------------------|
| `web_list TITLE JSON_ARRAY` | a section of items; an item's `start` (`{label, task}`) is a button starting a session on `task`, e.g. an issue's Resolve |
| `web_run_items JSON_ARRAY` | items shown only for the run a later plugin ties them to (`web_tie_items`): on that run's session row while one is listed; with none, an item naming a `section` (`Pull requests`, for a run's open one) shows under that title on the project's panel with a **Resume** button, any other nowhere. An item's `on_delete` (`{ask, action, arg}`) offers to tidy it up when its run's session is deleted (close the pull request) |
| `web_session_item RUN_ID JSON_ITEM` | an item on that run's session row, shown while the page lists a session of the run |
| `web_tie_items JQ_FILTER` | hands items listed so far (by plugins of a lower `priority`) to the run the filter names for each (a RUN_ID; `null` or `""` leaves the item be): such an item moves onto that run's session row while one is listed, else stays in its section with a **Resume** button |
| `web_map_items JQ_FILTER` | rewrites every item listed so far (by plugins of a lower `priority`) |
| `web_live_items FILE` | items from a JSON array in FILE, each with its `run_id`, on the row of that run's running session; the server re-reads the file on every poll, so it suits what comes and goes within seconds (a run's demo server, see [Dev server](#dev-server)); `{host}` in a `url` stands for the host name the page was opened by, `{hostport}` for that with its port; an item with a `port` and an `upstream` (`[address, port]` on this machine) is what the web UI's subdomain `<RUN_ID>-<port>.<host>` relays to |
| `web_note TEXT` | one line saying why there is nothing to list |
| `web_poll SECONDS` | nothing: has the server describe the project at least this often, page or no page (see [Watching and starting](#watching-and-starting-web_poll-web_start)) |
| `web_start JSON` | nothing: a session the server starts by itself, once per `key`, removed when its agent has finished |
| `web_on_status CMD [ARG]…` | nothing: a command the server runs on this machine each time one of the project's sessions changes status as its dot shows it (idle with background tasks running counts as working), with `{project, run_id, session, url, status, before}` as JSON on stdin; `url` is the session's page, a status is `starting`, `working`, `idle`, `question` or `null` once it ended (agent-status posts its webhook from it) |
| `web_checkout GLOB` | where a run's `/workspace` is on this machine, `{run_id}` standing for the run: its session's `workspace` |
| `web_command NAME CMD [ARG]…` | a command the server runs in a run's checkout (see `web_checkout`), with the run's id in `WEB_RUN_ID`, when the plugin's page code asks (`GET /api/sessions/<id>/plugins/<plugin>/commands/<NAME>`); the JSON it prints is the answer. The checkout is the agent's, `.git/config` included: run git there through `docker exec … sandbox-$WEB_RUN_ID`, never on this machine |
| `web_server CMD [ARG]…` | an HTTP server of the plugin's for a run, started on the first request under `/plugins/<plugin>/<run id>/` and handed every such request (WebSockets too), behind the web UI's own guard; one for each run (`$WEB_RUN_ID`), listening on the unix socket `$WEB_SOCKET` under the base path `$WEB_BASE`. Deleting the run's last session stops it and runs `CMD` once more with `WEB_DELETE=1`, to remove what it kept for the run |

Anything else a plugin draws itself, in `plugins/<name>/web/index.tsx`: React, typechecked and
bundled with the page, reaching the page's own modules as `@ui/…`. Its default export fills the
places [`web/src/plugins.ts`](web/src/plugins.ts) offers (on a session's chat page: beside its
state, with its buttons, and a side panel), and it is drawn only for projects that enable the
plugin. git-workspace lists a run's changed files that way (`web_command changes`), and
vs-code opens its checkout in VS Code (`web_server`).

```bash
# plugins/token-auth/github-app/web.sh lists the pull requests, with their CI and `branch`, as a section;
# plugins/git-workspace/web.sh, which owns the branch naming, then ties its own to their runs:
web_tie_items 'if (.branch // "") | test("^.+/[0-9]{8}-[0-9a-f]{6}$") then .branch[-6:] else null end'
```

### Project configuration — `~/.config/claude-sandbox/projects/<name>.json`

A project's file is the one place its settings are made: the sandbox's own at the top, an
agent's under `.agents["<agent>"]`, a plugin's (and whether it runs) under `.plugins["<plugin>"]`,
each under the key its owner declares (see [Declaring settings](#declaring-settings)). Nothing
else configures a run: not the sandbox's own directory, not a `.env` file, not your shell's
exports. The file's name is the project's (`run.sh --project
<name>`), and its `.plugins["git-workspace"].repo` the repo the agent works on: a path on this
machine, a git URL, or none, for which git-workspace (run by its project group's settings) starts an
empty repo with no remote in the container. Naming a repo always runs git-workspace; a file that
still has `repo` at the top level is refused, naming where it moved. Plugins
see a path as `$HOST_CWD`, and its `origin` as `$REPO_URL`; a git URL is not cloned on this machine at all: `$HOST_CWD` is empty,
`$REPO_URL` is the URL, and git-workspace clones it in the container with the project's
credentials (token-auth's github-app, or none for a public repo). Without `--project`, `run.sh` works on the directory it was
started in, with no project file (`PROJECT_CONFIG_FILE` names one).

```json
{
  "plugins": {
    "git-workspace": { "repo": "https://github.com/me/my-repo" },
    "upstream-proxy": {
      "routes": [ { "name": "azure-openai", "port": 8082, "upstream": "${AZURE_OPENAI_ENDPOINT}",
                    "auth": { "credential": "azure-openai", "header": "api-key" } } ]
    },
    "project-setup": {
      "node": "22",
      "tools": ["python-pip"],
      "apt": ["ripgrep"],
      "npm": ["pnpm@9"],
      "pip": ["ruff"],
      "setup": ["make bootstrap"]
    }
  }
}
```

A `host.sh` reads its own section of the run's configuration — `.plugins["<this plugin>"]`, the
files of every layer laid side by side — with `plugin_config` (scalars)
and `plugin_config_json` (objects and arrays); both take a jq filter relative to that section and
a fallback used when the file, the section or the key is missing:

```sh
# shellcheck shell=bash
ROUTES=$(plugin_config_json '.routes' '[]')
PREFIX=$(plugin_config '.branchPrefix' "")
```

Both the file and every key in it are optional, so a plugin that reads config must still work
without one. Nothing in the file reaches the container by itself — the plugin decides what
crosses over, via `pass_*`. See [.claude-sandbox.example.json](.claude-sandbox.example.json).

### Tokens: `token-auth`

Every short-lived token the sandbox holds is token-auth's, one entry of its `tokens` per kind, each
naming one of your [authentications](#authentications--configclaude-sandboxauthjson) of that kind
(one entry per kind at most). They are a role's authentication methods, per project group, and a
run is handed its role's for its project's group:

```json
{ "coder": { "briefing": "…", "groupSettings": { "work": { "plugins": { "token-auth": { "tokens": [
  { "kind": "github-app", "auth": "coder" },
  { "kind": "gcp-service-account", "auth": "data" } ] } } } } } }
```

Each kind keeps what it needs in a folder of its own under `plugins/token-auth/`: its minter
(`mint.py`), run on the host, and what the container needs (`install.sh`, `agent-init.sh`, `bin/`).
Only the configured kinds' tools are built into the image (`TOKEN_AUTH_KINDS`); with no tokens the
plugin builds in and mints nothing.

- **Resolved** by `run.sh`: each entry's authentication into its kind's variable (`GH_AUTH`,
  `GCP_AUTH`), whose fields fill the kind's own (`GH_APP_ID`, `GCP_SERVICE_ACCOUNT`, …). A single
  run may swap one (`run.sh --set GH_AUTH=reviewer`).
- **First mint** once every host stage is done (the credentials service's `register_credential`,
  [src/services/credentials](src/services/credentials)). The github-app minter picks the
  installation that owns the run's `REPO_URL` (the core's: no other plugin need have run). A failure, or empty output, aborts the run
  with the minter's stderr, before the image is built. A mint that succeeds but has something to
  say shows it as a warning: the github-app minter leaves out any permission the App's
  installation lacks and names it (`gh pr checks` needs `checks` and `statuses`: read).
- **Refresh** every 40 minutes in the background for as long as `run.sh` runs (the tokens live
  1h). The deadline is wall-clock, checked once a minute, so a suspended host re-mints as soon as
  it wakes instead of sleeping past the expiry. A failed refresh keeps the previous token and
  retries a minute later; each attempt goes to the refresh log `run.sh` names at startup, not to
  the agent's terminal.
- **Delivery:** one file per token in a directory only your user can reach on the host, mounted
  read-only at `/run/credentials`. Each refresh replaces the file atomically. Read it when you need
  it, or watch it — the github-app kind re-runs `gh auth login` whenever its token changes; a copy
  taken at boot goes stale.

**github-app** mints `github-token`, scoped to the run's repo (push, pull requests, issues), and
`github-token-all`, every repo of the App read-only plus issues, and logs `gh` and git in with them.
A pull request `gh pr create` opens on the run's repo targets the role's target branch for the project's
group (`targetBranch`, the core's `TARGET_BRANCH`) unless the call names its own `--base`.

**gcp-service-account** makes a service account that is already scoped to what the sandbox may do
the container's own Google identity, so `gcloud` and every Google client library work unmodified —
real endpoints, real TLS, no emulator variables. `run.sh` mints a 1-hour token for its account with
your application default credentials (`gcloud auth application-default login`, once; you need
`roles/iam.serviceAccountTokenCreator` on it) as `gcp-token`. In the container, `gcloud` reads that
file on every call, and a stand-in for the GCE metadata server hands it to the client libraries,
which find it through `GCE_METADATA_HOST` as they would on a VM. It listens on a free loopback
port. The agent holds the current token, usable from anywhere until it expires, but never anything
it could mint a new one from; what it can do is decided by the account's IAM roles alone. For
per-method/path restrictions on top, use a proxy route instead.

### The credential proxy

The core's own host-side component ([src/services/credproxy/host/proxy.py](src/services/credproxy/host/proxy.py)): reverse
proxies on the HOST that add a credential to each request, one per route, and refuse what a route
does not allow. Any agent's or plugin's `host.sh` declares routes for it:

```sh
# shellcheck shell=bash
credential_proxy_serve <name> "$ROUTES_JSON"   # src/services/credproxy/host/credential-proxy.sh
```

It starts one proxy for those routes (or shares the one this project's other running sandboxes
started with the same routes; the last run to exit stops it, the next start sweeps one a killed
run left), and hands the container only the unix sockets, read-only at
`/run/credential-proxy/<name>`, each route's `containerEnv`, and its `credentialEnv` set to
`proxied-on-the-host`. In the container the core's forwarder
([src/services/credproxy/container/credential-proxy.sh](src/services/credproxy/container/credential-proxy.sh), before
the agent's and the plugins' agent stages) bridges each socket to its route's loopback port, as
the `routes` file the proxy wrote beside them says, and lists the routes in the briefing (`"brief":
false` leaves one out: an agent's own). `upstream-proxy` serves the project's routes this way, the
claude agent [its own](#claudes-credentials-and-mcp-servers-stay-on-the-host), the copilot agent
[its own](#copilots-token-stays-on-the-host).

A route holds what [upstream-proxy's](#credentials-of-upstream-proxy-routes) do, and:

| Key | |
|-----|---|
| `allowMethods`, `allowPaths` | what it relays (unset: everything). A path matches a prefix on whole segments, each decoded on its own; one with a `.` or `..` segment, however encoded, is refused |
| `auth.provider`, `auth.options` | instead of `auth.credential`: a `.py` file under `agents/` or `plugins/` whose `provider(options, core)` returns what has a `headers()`, asked for every request (Claude's login, refreshed on the host). Only a stage names one: upstream-proxy refuses it in a project's route |
| `stream` | the answer relayed as it arrives (chunked), never rewritten: server-sent events, streamed messages, MCP |
| `brief` | `false`: not in the agent's briefing |

Only a plugin's routes reach the run's other containers (`containers`: `siblings`, `both`), through
`sibling_pass`; an agent's must say `"containers": "sandbox"`.

### Credentials of `upstream-proxy` routes

A route's `auth.credential` names one of your [authentications](#authentications--configclaude-sandboxauthjson),
and its type says how the proxy authenticates with it:

| Type | Sent as |
|------|---------|
| `api-key` (a model provider's key, say) | `Authorization: Bearer <key>` (OpenAI and most others), or as it is in the header `auth.header` names (`x-api-key` for Anthropic, `api-key` for Azure OpenAI) |
| `oauth2-client` | `Authorization: Bearer <token>`, a client-credentials token from its `tokenUrl` (with its `audience`), cached until a minute before it expires |
| `gcp-service-account` | `Authorization: Bearer <token>`, minted with your application default credentials for its `serviceAccount` (none: your own account), see below |

```json
{ "name": "azure-openai", "port": 8082, "upstream": "https://my-resource.openai.azure.com",
  "auth": { "credential": "azure-openai", "header": "api-key" },
  "containerEnv": { "AZURE_OPENAI_ENDPOINT": "http://127.0.0.1:8082" },
  "credentialEnv": ["AZURE_OPENAI_API_KEY"] }
```

Each variable `credentialEnv` names is set to the placeholder `proxied-on-the-host` in the
container, for SDKs that refuse to start without a key; there is no value to configure.

The credential stays in the host proxy, which reads it from the file itself, again on every
request: the agent's SDK gets a placeholder and the loopback address. A name the file lacks, one
of another type, or a file others can read fails `run.sh` at startup. No credential named: the
route adds none.

### Routes for the sandbox, for the demo, or for both

A route's `containers` says who reaches it: `sandbox`, `siblings` (the run's containers beside the
sandbox: dev-server's demo) or `both`, the default. Each kind gets a socket directory of its own
and the `containerEnv` and `credentialEnv` of its routes alone, so two routes may share a port and
a variable, one per side: the agent tests against a sandbox account while the demo shows real data.

```json
{ "routes": [
  { "name": "api-agent", "containers": "sandbox", "port": 8082, "upstream": "https://api.example.com",
    "auth": { "credential": "api-test" }, "containerEnv": { "API_URL": "http://127.0.0.1:8082" } },
  { "name": "api-demo", "containers": "siblings", "port": 8082, "upstream": "https://api.example.com",
    "allowMethods": ["GET"], "auth": { "credential": "api-demo" },
    "containerEnv": { "API_URL": "http://127.0.0.1:8082" } } ] }
```

This separates access, it is no boundary against the agent: the demo runs the code the agent
writes, from a checkout both of them write to, so whatever a demo route reaches the agent reaches
too, one restart later. Give the demo different access, or less, never more.

### Scoped GCP access through `upstream-proxy`

A route whose `auth.credential` is a `gcp-service-account` gives the agent Google Cloud access
without a single credential entering the container. The host proxy mints the token itself, impersonating
`<serviceAccount>` with your application default credentials (google-auth), caches it, and re-mints it before it expires, so long runs keep working. Access is narrowed
in three places:

1. **IAM:** a dedicated service account holding only what the sandbox may do, e.g.
   `roles/storage.objectViewer` on one bucket (bucket-level binding, not project-level). Your host
   identity needs `roles/iam.serviceAccountTokenCreator` on it.
2. **`accessBoundary`** (optional, Cloud Storage only): a
   [Credential Access Boundary](https://cloud.google.com/iam/docs/downscoping-short-lived-credentials)
   the proxy exchanges the token through at `sts.googleapis.com`, downscoping it to the listed
   buckets/prefixes/roles.
3. **`allowMethods` / `allowPaths`:** the proxy refuses anything else with 403 before it reaches
   Google, e.g. only `GET`/`HEAD` on `/storage/v1/b/my-bucket/o` and `/download/storage/v1/b/my-bucket/o`.
   Both are optional on every route: left out, the route relays every method and every path.
   Path prefixes match whole segments (`/v1/models` does not cover `/v1/modelsX`), and a path with
   a `.` or `..` segment, percent-encoded or not, is always refused.

On every route the credential goes to the configured upstream only: the agent cannot change the
host, and the proxy never follows a redirect. It hands each 3xx back to the agent, its `Location`
rewritten like any other header, so a redirect to another host the same key is good for (prod next
to dev, say) reaches the agent without the credential.

In the container, `STORAGE_EMULATOR_HOST` points the Python/Go/Node storage clients at the proxy
(unauthenticated, which is what you want: the proxy adds the credential), and
`CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE` does the same for `gcloud storage`; plain `curl
http://127.0.0.1:<port>/storage/v1/b/my-bucket/o` works too. A bad login or a missing grant fails
`run.sh` at startup. See the `gcs` route in [.claude-sandbox.example.json](.claude-sandbox.example.json).

Sandboxes of the same project — launched from the same checkout, with the same routes and env
file — share one host proxy: the first `run.sh` starts it, later ones reuse it, and the
last one to exit stops it. It loads the env file once, at start, so a rotated key there takes
effect only once no sandbox of the project is running; a named credential is read on every request.

### Dev server

A sandbox publishes no ports: it has a network of its own, and nothing it listens on reaches you.
The `dev-server` plugin runs the project's server twice. In the sandbox, at every boot in
`/workspace` after `project-setup`, for the agent's own checks; the agent controls it with its
`dev-server` MCP tools (`status`, `start`, `stop`, `restart`, `log`: `bin/mcp-server`), which run
`/opt/plugins/dev-server/bin/sandbox-server start|stop|restart|status|log`, as you can in its shell. And, with a `port`, for
you: once the run's container is up, its `host.sh` starts a sibling container,
`sandbox-demo-<RUN_ID>`, from the same image, with the run's checkout (`vs-code`'s mirror) at
`/workspace`. There `plugins/dev-server/bin/demo-server` runs the `demoSetup` commands once (what
the demo needs and the sandbox must not have: credentials of its own, seed data), then the same
command, restarted whenever a file the agent edits changes (not `.git`, `node_modules`, `.venv`,
`__pycache__` or `dist`), and every 10 seconds while it is not running. The port is published on
this machine at a free port, on the address the web UI listens on (`SANDBOX_WEB_BIND`, `127.0.0.1`
for a run started from a terminal; on `127.0.0.1` under `serve-oauth.sh`, whose links are the web
UI's subdomains, see [Web UI](#web-ui)), and shows as a button on the run's session, on the dashboard
and in its chat. It goes with the run; `docker logs sandbox-demo-<RUN_ID>` has its output.

```json
{ "plugins": { "dev-server": { "command": "pnpm dev --host 0.0.0.0 --port 3000", "port": 3000,
                               "demoSetup": ["./scripts/seed-demo-data"] } } }
```

In the demo container the command must listen on all addresses. The agent's code runs there, never
on this machine. It takes what the [sibling plugins](#sibling-plugins) hand the sandbox, and runs
their container stages: `upstream-proxy`'s routes (those whose `containers` is `siblings` or `both`), `ca-certs`' certificates, and `permissions`' sudo, Sysbox
and Docker daemon, so what it starts stays inside it. With `.agentHome` true (off by default) it mounts the agent's
home as well, Claude's copy of your `~/.claude`: its settings and conversations, no login (Claude's
route is the sandbox's alone; hooks or settings written there never come back to yours). Never the App key or the host's Docker socket.

The host's own services are at `host.docker.internal` from inside, if they listen on an address
other than loopback; the host's `localhost` is out of the agent's reach. Unix sockets created in a
container are reachable from the host with Docker Engine on Linux, not through Docker Desktop's VM.

### Orchestrator

An orchestrator is an agent that works at the level of a project group: it is given a role like any
session, runs in a sandbox, has no repo of its own (an empty `/workspace`), and gets work done by
starting sessions on the projects of its group and talking to them.

```bash
# roles.json: the lead role is an orchestrator in the group work, handing out coder and reviewer
{"lead": {"briefing": "Plan the work across the group's projects; hand it to coder sessions.",
          "groupSettings": {"work": {"plugins": {
            "orchestrator": {"enabled": true, "maxSessions": 3, "roles": ["coder", "reviewer"]},
            "token-auth": {"tokens": [{"kind": "github-app", "auth": "lead", "access": "read"}]}}}}}}
claude-sandbox --group work --role lead          # or pick the group in the dashboard's project picker
```

- **A project group's run** (`--group`): its configuration is the system's settings, the group's and
  what its role assigns the group, and no project's. Its tokens are its role's for the group as for
  any run of it (`token-auth`'s `tokens`, a role setting per group); with no repo, a GitHub App's
  `github-token` is minted for every repository of the App read-only, plus issues, to plan from.
- **Its tools** are the MCP server `orchestrator` (`plugins/orchestrator/bin/orchestrator-mcp`):
  `group`, `start_session` {project, role, task}, `list_sessions`, `read_session` {id, after},
  `send_message`, `answer_question`, `interrupt_session`, `stop_session`, `resume_session`. Each is
  a request of the delegation contract (`src/services/delegation`), asked over the socket its host
  stage mounted read-only at `/run/delegation`: the run's capability, which nothing else has.
- **What serves it** is [drivers/orchestrator](drivers/orchestrator): one long-running service per
  user, `claude-sandbox-orchestrator.service` (`install.sh` registers the systemd user unit; or
  `drivers/orchestrator/serve.sh` by hand). It listens in `$XDG_RUNTIME_DIR/claude-sandbox-delegation`
  (`$SANDBOX_DELEGATION_DIR` says elsewhere). A run never starts it: the plugin's host stage
  (`delegation_serve`, the delegation service's) asks it to `open` a socket of the run's own, mounts
  the directory it answers with, and asks it to `close` it once the run is over (it also closes it
  by itself once the run's host stage is gone). An orchestrator run without the service running is
  refused, saying how to start it. What it opened it keeps in `state/`, so a restart of the service
  opens the sockets again where the containers have them. It reaches the sessions through the
  driver interface's `sessions` alone, and checks every request on the host: the project is one of the
  group's, the role is not the orchestrator's own (and one of `roles`, when set), a session asked
  about is one this orchestrator started (its `parent`), and no more than `maxSessions` of them run
  at once. Nothing the socket carries is trusted: names and text are data.
- **The sessions it starts run with the orchestrator run's starter's environment**: the one the
  driver interface had before it added anything of the run (your environment less every setting),
  which `runs.py` keeps in a file of its own for the run's time (`$SANDBOX_STARTER_ENV`) and
  `delegation_serve` hands the service with the open. Nothing of the orchestrator's run (its role,
  its group, its settings) reaches them.
- **The sessions it starts** are sessions of the [session daemon](#the-session-daemon) like any:
  the dashboard and `run.sh --list` show them, marked with their parent, and a person may watch,
  write to them or answer their questions there (whoever answers first settles it). Their briefing
  opens by saying an agent started them, not a person. They run on when the orchestrator stops or
  is deleted; a resumed orchestrator (the same run) lists them again and may resume those that were
  stopped. It hears of their changes by reading them again (`read_session`'s `next` says where to
  go on from).
- **A role it can start is a privilege it holds**: with any role but its own, it can start a
  reviewer that may merge what its coder sessions opened. Name the roles it may start (`roles`)
  where that is not wanted.

### Google Cloud VMs

The `gcp-vm` plugin gives a sandbox one Compute Engine VM of its own, with nested virtualization on
(`/dev/kvm` works in it), for what the container cannot do. The agent starts it with its `gcp-vm`
MCP tools (`bin/mcp-server`): `start` runs `vm up` in the background and returns at once, `status`
says whether the VM is up, still starting, or why it could not start. It reaches it with `ssh vm` (`scp`, `rsync -e ssh` too), as the user `agent`, with sudo.

```json
{ "plugins": { "gcp-vm": { "enabled": true, "machineType": "n2-standard-8" } } }
```

and, in the project group's settings (`groups/<name>.json`), where the VMs run and as whom:

```json
{ "plugins": { "gcp-vm": { "auth": "vms", "region": "europe-west4", "project": "my-sandbox-vms",
                           "vmAuth": "vm-image-reader" } } }
```

**The broker.** `host.sh` starts `host/broker.py` on this machine, one per run, and hands the
container nothing but its socket (`/run/gcp-vm/vm.sock`). The broker acts as the
`gcp-service-account` authentication `auth` names (minted as your application default credentials, as
token-auth's are), so the agent holds no Google identity that could create a VM: it gets one, by
asking, and its quota check cannot be skipped. By default the VM has no service account either:
`vmAuth` (a group setting) attaches one, see below. `vm` (on the
agent's PATH) asks the broker:

| Command | Does | Exit |
|---------|------|------|
| `vm up` | creates the run's VM (`sandbox-vm-<RUN_ID>`), or finds it, and waits until its SSH takes a login | 0; 3 no room in the quota; 4 no zone of the region has room for the machine type |
| `vm quota` | whether one more VM fits in the project's quota now, and which quota is full if not: the machine family's vCPUs (else `CPUS`), `CPUS_ALL_REGIONS`, `INSTANCES`, the disk's GB, `IN_USE_ADDRESSES` | 0 room; 3 none |
| `vm status`, `vm down` | what the VM is; deletes it | 0 |

When `vm up` finds no room (its own check, or Google refusing with `QUOTA_EXCEEDED` because another
sandbox was quicker), it creates nothing and says which quota is full; the agent's `status` tool
then checks `vm quota` each time it is called, and says to call `start` again once there is room.
What the VM is, how long it lives and the project's own `briefing` on it are in the tools'
descriptions, not the agent's briefing.

**Zones.** The VMs run in a `region`, not a zone: `vm up` lists the region's zones that are `UP` and
tries them in name order, creating the VM in the first with room. A zone out of the machine type
(`ZONE_RESOURCE_POOL_EXHAUSTED`, a stockout, the type not offered there) moves it on to the next;
anything else (a permission, the quota) ends it there, as no other zone would fix it. Only when no
zone has room does `vm up` exit 4. `vm status` says which zone the VM is in, and `vm down`, the idle
watch and a resumed run go to that zone.

**In the web UI.** While the VM exists, the run's session card and its chat header show a **VM** chip
with a server icon, which opens the VM in the Google Cloud console. The broker writes it to
`~/.local/state/claude-sandbox/gcp-vm/items.json` (every run's, under a lock), which `web.sh` hands
the web server as `web_live_items`; it goes when the VM does.

**SSH.** The broker makes two keys per run: its own, which never leaves this machine, and the
agent's, which `agent-init.sh` fetches into `~/.ssh/gcp-vm`. Both go into the VM's
`startup-script` metadata, which makes the users `agent` (with sudo) and `broker` with each key as
their `~/.ssh/authorized_keys` at every boot. Not the `ssh-keys` metadata, which OS Login ignores,
nor `enable-oslogin=FALSE`, which the organization policy `constraints/compute.requireOsLogin`
refuses: this works with OS Login on or off. Project-wide keys are blocked. `ssh vm`'s `ProxyCommand` is `vm proxy`, which the
broker relays to the VM's port 22: the VM gets an external address, and a firewall rule must let
this machine in to the network tag `claude-sandbox-vm`.

**When the VM goes.** It is deleted

- on `vm down`;
- when idle: no `ssh vm` connection open, and none of the agent's processes left in the VM, for 5
  minutes. While nothing is connected the broker logs in with its own key once a minute and counts
  the processes in the `agent` user's slice of the cgroup tree (all but its systemd manager), so a
  detached test (`nohup`, `tmux`) keeps the VM until it ends;
- when the run ends (its exit hook, or the broker noticing the run's shell is gone);
- by Google, 5 hours after it started, whatever happens to this machine (`scheduling.maxRunDuration`
  with `instanceTerminationAction: DELETE`);
- by the next broker started on this machine, if the run it belongs to has no broker left (a reboot).

**Setting it up**, once per project:

```bash
gcloud iam service-accounts create sandbox-vms --project my-sandbox-vms
gcloud iam roles create sandboxVmBroker --project my-sandbox-vms --permissions \
  compute.instances.create,compute.instances.get,compute.instances.delete,compute.instances.list,\
compute.instances.setMetadata,compute.instances.setLabels,compute.instances.setTags,\
compute.instances.setServiceAccount,compute.disks.create,compute.disks.delete,compute.projects.get,\
compute.regions.get,compute.zones.list,compute.machineTypes.get,compute.zoneOperations.get,compute.subnetworks.use,\
compute.subnetworks.useExternalIp
gcloud projects add-iam-policy-binding my-sandbox-vms --role projects/my-sandbox-vms/roles/sandboxVmBroker \
  --member serviceAccount:sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com
gcloud iam service-accounts add-iam-policy-binding sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com \
  --role roles/iam.serviceAccountTokenCreator --member user:you@example.com
gcloud compute firewall-rules create sandbox-vm-ssh --project my-sandbox-vms --network default \
  --allow tcp:22 --target-tags claude-sandbox-vm --source-ranges "$(curl -s https://ifconfig.me)/32"
```

`roles/compute.instanceAdmin.v1` does as well, with far more. The broker's calls need exactly these:

| Permission | For |
|------------|-----|
| `compute.instances.create`, `.setMetadata`, `.setLabels`, `.setTags`, `compute.disks.create` | `vm up`: the VM, its SSH keys, its run and host labels, its network tag, its boot disk |
| `compute.instances.setServiceAccount` | `vm up` with `vmAuth` |
| `compute.instances.get`, `compute.zoneOperations.get` | waiting for it to run; noticing it is gone |
| `compute.instances.delete`, `compute.disks.delete` | `vm down`, idle, the run's end, the sweep (the boot disk goes with the VM) |
| `compute.instances.list` | the sweep, and finding a resumed run's VM (an aggregated list by label) |
| `compute.zones.list` | `vm up`: which of the region's zones are `UP` (without it, every zone the region lists is tried) |
| `compute.projects.get`, `compute.regions.get`, `compute.machineTypes.get` | the quota check |
| `compute.subnetworks.use`, `compute.subnetworks.useExternalIp` | the VM's interface and its external address, with `network` or `subnetwork` alike |

Every VM is named `sandbox-vm-<RUN_ID>` and so is its boot disk, so the instance and disk
permissions (`compute.instances.*` but `list`, and `compute.disks.*`) can be granted under an IAM
condition:

```
resource.name.extract("/instances/{name}").startsWith("sandbox-vm-") ||
resource.name.extract("/disks/{name}").startsWith("sandbox-vm-")
```

The rest are on other resources (operations, the region, the project, the subnetwork) and are
granted without one. Nothing calls `diskTypes.get` (the disk type is a URL in the request) or
`networks.use`, which only a legacy network without subnets would need. A custom `image` in a
project of your own needs `compute.images.useReadOnly` there; Google's public images grant it to
everyone.

**The VM's service account.** Without one the agent has no Google identity in the VM. To let it
fetch something itself, in-region (a 26 GB disk image from a bucket rather than through this
machine and the broker's relay), make a `gcp-service-account` authentication for a service account
with only that access (`"vm-image-reader": {"type": "gcp-service-account", "serviceAccount":
"vm-image-reader@my-sandbox-vms.iam.gserviceaccount.com"}`) and name it as the group's `vmAuth`, as
`auth` names the broker's. Only its `serviceAccount` is used: it is attached with the `cloud-platform` scope, so its IAM roles are the limit.
The broker's identity needs `iam.serviceAccounts.actAs` on it:

```bash
gcloud iam service-accounts add-iam-policy-binding vm-image-reader@my-sandbox-vms.iam.gserviceaccount.com \
  --role roles/iam.serviceAccountUser --member serviceAccount:sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com
```

Without it (or `compute.instances.setServiceAccount`), `vm up` says which account it could not
attach and what the broker lacks. A project's `briefing` setting adds its own words to the agent's
briefing on the VM: where the image is and how to fetch it there, say.

and an authentication for it, `"vms": {"type": "gcp-service-account", "serviceAccount":
"sandbox-vms@my-sandbox-vms.iam.gserviceaccount.com"}`. A project of its own keeps the VMs' quota
apart from everything else's. The machine type must support nested virtualization (N1, N2, N2D,
C2, C3, …; not E2 or Arm), and the organization policy `constraints/compute.disableNestedVirtualization`
must not be enforced. The image (Debian 12 by default) needs systemd and Google's guest agent,
which runs the startup script that installs the SSH keys. The broker needs `ssh` on this machine; its log is
`$TMPDIR/gcp-vm-<uid>/<RUN_ID>/broker.log`.

### Authentications — `~/.config/claude-sandbox/auth.json`

The identities a sandbox may act as — a GitHub App, a Google Cloud service account — are
configured once, on your machine, outside every project (`SANDBOX_AUTH_FILE` points somewhere
else), each under a name:

```json
{
  "coder":    {"type": "github-app", "appId": "123456"},
  "reviewer": {"type": "github-app", "appId": "234567"},
  "data":     {"type": "gcp-service-account", "serviceAccount": "sandbox@my-project.iam.gserviceaccount.com"},
  "openai":   {"type": "api-key", "key": "sk-…"}
}
```

A field ending in `File` (a private key, a credential config) is not
configured at all: the menu's General uploads the file for its entry, keeps it readable by you
alone, and shows whether it is in place. An optional one is used while it is there.

The types are not listed in the core: each plugin or agent declares those its settings take, in
its manifest's `authTypes` — the fields an entry of the type must hold, those it may, and which of
them hold a secret itself (the web UI shows those masked and never sends them back). A field ending
in `File` is a file, as above. Several plugins may declare one type, each the ones it takes, but
alike: declared differently twice, nothing runs.

```json
"authTypes": {"netbird-setup-key": {"required": ["key"], "optional": ["managementUrl"], "secrets": ["key"]}}
```

Those the plugins and agents here declare:

| Type | Named by | Fields |
|------|----------|--------|
| `github-app` | a `github-app` entry of a role's `.auth["<group>"]` | `appId`, `privateKeyFile`; optional `host` (GitHub Enterprise Server), `username` (what git and `gh` in the container authenticate as; default: the App's bot) |
| `gcp-service-account` | a `gcp-service-account` entry of a role's `.auth["<group>"]`, a route's `auth.credential` (`upstream-proxy`), `.plugins["gcp-vm"].auth` | `serviceAccount`; optional `project`, `credentialFile` (a workload identity federation config, used instead of your application default credentials) |
| `api-key` | a route's `auth.credential` (`upstream-proxy`) | `key` |
| `oauth2-client` | a route's `auth.credential` (`upstream-proxy`) | `tokenUrl`, `clientId`, `clientSecret`; optional `audience` |
| `netbird-pat` | `.plugins["netbird"].auth` | `key`: a personal access token (of a service user that may manage setup keys and peers), which stays on the host; optional `managementUrl` (a self-hosted server, serving the REST API under `/api` too) |
| `netbird-setup-key` | `.plugins["netbird"].auth` | `key`, handed to the container as is (weaker than a `netbird-pat`); optional `managementUrl` (a self-hosted server) |
| `claude-token` | `.agents["claude"].auth` | `token`, from `claude setup-token` |
| `copilot-token` | `.agents["copilot"].auth` | `token`: a fine-grained PAT with "Copilot Requests", or a Copilot/`gh` OAuth token |

This file is the only place a key, a token or an identity is configured: no plugin or agent has a
setting for one, and a project only names an entry — in the settings form, a dropdown of those of
the right type (names only; what they hold reaches the page only in the menu's General, which edits this file). A single run may name another
(`run.sh --set GH_AUTH=reviewer`, say, to review under another App than the one that wrote the
pull request). The file must be readable by you alone (`chmod 600`), or nothing
uses it. Nothing of it reaches the container but what a plugin hands over: GitHub and Google
tokens are minted on the host, and `upstream-proxy` keeps its credentials in its host process.

The core (`src/interfaces/driver/host/auth.py`) knows no type and no provider. A plugin or an agent declares a
setting of type `auth` naming the type it takes, and which of its own variables each field of the
entry fills; its stages then read those variables, which nothing else sets:

```json
{"key": "auth", "env": "GCP_VM_AUTH", "type": "auth", "auth": "gcp-service-account", "label": "Service account",
 "fills": {"serviceAccount": "GCP_VM_SERVICE_ACCOUNT", "project": "GCP_VM_AUTH_PROJECT"}}
```

A list of `{kind, auth}` entries declares `kinds` instead, one variable and one `fills` per kind
(token-auth's `tokens`): each entry's authentication goes to its kind's variable, and fills that
kind's variables, as an `auth` setting of its own would:

```json
"kinds": {"github-app": {"env": "GH_AUTH", "fills": {"appId": "GH_APP_ID", "privateKeyFile": "GH_PRIVATE_KEY_FILE"}}}
```

Without `fills` (a route's `credential`; netbird's `auth`, which takes a `netbird-pat` or a `netbird-setup-key`) the setting only names the entry,
and its owner reads the file itself, from `$SANDBOX_AUTH_FILE`, which `run.sh` hands every stage.

### Watching and starting: `web_poll`, `web_start`

Two calls of the web stage make a plugin more than something to look at. `web_poll 60` has the
web server describe the project again at least every 60 seconds whether or not a page is open
(`token-auth` does, for its pull requests' CI), so no webhook has to reach a server that sits
behind a VPN. `web_start` asks for a session:

```bash
web_start '{"key": "#12@3f9c…", "task": "Review pull request #12 …", "env": {"GH_AUTH": "reviewer"}, "after_run": "0a1b2c"}'
```

The server starts it once per `key` of the plugin in the project (kept in
`~/.local/state/claude-sandbox/started.json`, so a restart starts nothing twice), not while a
session of the run `after_run` names is still listed, with `env` as settings of that run alone
(`run.sh --set`) and `SANDBOX_STARTED_BY=<plugin>` for the plugin's own stages to tell. It is
unattended: when its agent has finished its turn it is stopped and removed from the list; one
that asks a question, or whose turn failed, stays for you.

### `root-init.sh` — root stage (in the container)

Sourced by the boot's root stage (`entrypoint.sh`, through the plugin interface) as root, in POSIX `sh`, for setup that needs root: a trust store, a
daemon, packages, a device's group. Not a boundary: the agent can be root in its container, so
whatever enters the container — netbird's setup key, say — is the agent's. Anything derived from a
long-lived credential is minted on the host instead (token-auth's tokens). Anything you `export`
survives the `setpriv` handoff to `node`.

Context: `$PLUGIN_NAME`, `$PLUGIN_DIR` (`/opt/plugins/<name>`), `$ENABLED_PLUGINS`, `$RUN_ID`,
`$RESUME`, plus every `-e` var the host stage passed in.

```sh
# shellcheck shell=sh
netbird up --setup-key "$NB_SETUP_KEY" ...
unset NB_SETUP_KEY   # out of the agent's environment, so it is not printed by mistake
```

### `agent-init.sh` — agent stage (`node`)

Sourced by the boot's agent stage (`agent-setup.sh`, through the plugin interface) as the agent user, in POSIX `sh`, after the agent seeded its own
config. Use it for authentication with short-lived tokens, the helpers the agent's tools talk to
(token-auth's metadata server), provisioning
`/workspace`, and briefing the agent.

Context: `$PLUGIN_NAME`, `$PLUGIN_DIR`, `$ENABLED_PLUGINS`, `$RUN_ID`, `$RESUME`, `$HOME`
(`/home/node`), plus anything the root stage exported. The agent itself is out of reach: a plugin
reads none of its files (`agent_identity` says who it is), and what it has for it goes through the
agent service.

What it may say:

| Helper | Effect |
|--------|--------|
| `agent_brief [TEXT...]` | adds to the agent's briefing (system prompt for Claude, first message for Copilot): each `TEXT` a line, or its stdin (`printf … \| agent_brief`, `agent_brief <<EOF`). `agent_briefing_is_open` says whether there is an agent to tell (not in dev-server's demo container) |
| `agent_mcp_server NAME COMMAND [ARG...]` | gives the agent the stdio MCP server `COMMAND ARG...` as `NAME`, its tools offered to it as tools (a plugin writes one with `mcp_tools.py` of the agent service: `sys.path` gets `$SANDBOX_LIB`, then `from services.agent.container.mcp_tools import Tool, serve`) |
| `agent_launch_wrap COMMAND` | replaces the agent's default binary in its `launch.sh`; word-split, so it may include flags up to the point the agent's own flags begin |
| `agent_identity FIELD` | prints `name`, `gitName`, `gitEmail` or `branchPrefix` of the agent that runs |
| any `export` | inherited by the agent and by its hooks (this is how git-workspace's `pre-push` hook sees `$AGENT_BRANCH`) |

```sh
# shellcheck shell=sh
git clone "$REPO_URL" /workspace
cd /workspace
AGENT_BRANCH="$AGENT_BRANCH_PREFIX/$(date -u +%Y%m%d)-$RUN_ID"
export AGENT_BRANCH
git checkout -b "$AGENT_BRANCH" "origin/${BASE_BRANCH:-main}"

printf 'You are resuming run %s on branch %s. This message is informational context only.\n' \
  "$RUN_ID" "$AGENT_BRANCH" | agent_brief
```

Keep briefings explicitly informational, otherwise the agent treats them as a task and starts
working before the user has asked for anything.

### `settings.json` — managed policy fragment

Merged by `src/services/agent/container/merge-settings.py` into the selected agent's `managedSettings` path at boot
(`/etc/claude-code/managed-settings.json` for `claude`), in priority order, starting from
`settings-base.json` (an empty `{}`). Merge rules:

- objects merge key by key,
- lists **concatenate**, so several plugins can each add an entry to the same `hooks` array,
- on scalar conflicts the later (higher-priority-number) fragment wins.

The result is written by root, outside `/workspace`, mode `0444`, so the agent does not relax
its own policy by accident; a guardrail, like every hook in it. Fragments are written in the schema of one agent, so a plugin contributing one
usually declares a `requiredAgent` too.

```json
{
  "hooks": {
    "PreToolUse": [
      { "matcher": "*",
        "hooks": [{ "type": "command",
                    "command": "/opt/plugins/agent-status/bin/agent-status.py" }] }
    ]
  }
}
```

### `bin/`

| Directory | Mode | Owner-visible to | Use for |
|-----------|------|------------------|---------|
| `bin/` | 555 | everyone, incl. `node` | hook scripts and helpers Claude or the agent stage invokes |

Everything else under the plugin directory is 444 with 555 directories.

## Settings

A project's file is the only place a run is configured (see
[Project configuration](#project-configuration--configclaude-sandboxprojectsnamejson)). The
settings the sandbox, the agents and the plugins declare, by where they sit in it (each plugin's
own section holds more: see its manifest, or the settings form):

| Setting | Purpose |
|---------|---------|
| `agent` | Which agent runs: a directory name under `agents/` (default `claude`) |
| `agentVersion` | Pins the agent CLI's version (default: the latest release, checked on every run) |
| `.agents["claude"].auth` | Name of the `claude-token` authentication Claude Code runs with. Required unless `homeMount` is on, or a plugin provides the agent's credentials |
| `.agents["claude"].effort` | Reasoning effort Claude Code runs at: `low`, `medium` (the sandbox default), `high`, `xhigh`, `max` |
| `.agents["claude"].model` | Model Claude Code starts on, an alias (`opus`) or a full id (default: Claude Code's own default) |
| `.agents["claude"].homeMount` | `true` (default) mounts a per-run copy of `~/.claude`, without its credentials (your login runs Claude Code through the credential proxy); `false` leaves it out |
| `.agents["claude"].homeDir` | Host dir copied as the agent's `~/.claude` (default `$HOME/.claude`) |
| `.agents["copilot"].auth` | Name of the `copilot-token` authentication Copilot runs with. Required unless `homeMount` is on, or a plugin provides the agent's credentials |
| `.agents["copilot"].homeMount` | `true` (default) mounts a per-run copy of `~/.copilot`, without its login (which runs Copilot through the credential proxy); `false` leaves it out |
| `.agents["copilot"].homeDir` | Host dir copied as the agent's `~/.copilot` (default `$HOME/.copilot`) |
| `targetBranch` | A role's, per project group (`groupSettings.<group>.targetBranch`). Branch its work lands on, handed to every stage as `TARGET_BRANCH`: git-workspace cuts runs from it when the project sets no `baseBranch`, forge plugins open pull requests against it (token-auth's `gh` adds `--base`) (default: the repo's default branch). `{branch}` stands for the run's own branch (`integration/{branch}`): git-workspace expands it in the container, where `TARGET_BRANCH` is then the expanded name, and since such a branch is made later (once the run's tests pass, say), runs are not cut from it and origin need not have it at start |
| `roleTargetBranch` | Whether the role's `targetBranch` for the project's group applies to this project; `false` keeps its work on the repo's default branch, for a project of the group with no such flow (default: `true`) |
| `.plugins["<name>"].enabled` | Whether the plugin runs (default: off; every plugin is off until switched on) |
| `.plugins["token-auth"].tokens` | A role's, per project group. The short-lived tokens the sandbox holds: `{"kind": "github-app" \| "gcp-service-account", "auth": <authentication>}`, one per kind (default none) |
| `.plugins["git-workspace"].baseBranch` | Branch to cut from (default: the role's `targetBranch` for the project's group unless it names `{branch}`, else the repo's own default branch, via `origin/HEAD`) |
| `.plugins["git-workspace"].branchGuard` | A project group's. Let the agent's git push only its own branch, through a `pre-push` hook for every agent; `git push --no-verify` skips it (default: `true`) |
| `.plugins["git-workspace"].userName`, `.userEmail` | A project group's. Commit identity (default: the branch prefix and `<prefix>@sandbox.local` when one is set, else the agent manifest's) |
| `.plugins["git-workspace"].branchPrefix` | A project group's. Leading segment of the per-run branch name (default: the agent manifest's `branchPrefix`, else the agent's directory name) |
| `.plugins["permissions"].sudo` | `true`: passwordless `sudo` for any command (default `false`) |
| `.plugins["permissions"].tools` | Tools the agent may `sudo` without full sudo: `apt`, `npm`, `pip`, `chown`, `mount`, `network`, `tcpdump`, `strace` (default none) |
| `.plugins["permissions"].homeInstalls` | `true`: `npm install -g` (with the project's Node, project-setup's `.node`) and `pip install` go into the agent's home (default `false`) |
| `.plugins["permissions"].docker` | `true`: a Docker daemon of the sandbox's own, under the host's Sysbox runtime (default `false`) |
| `.plugins["permissions"].kvm` | `true`: the host's `/dev/kvm` and QEMU, for accelerated VMs (default `false`) |
| `.plugins["ca-certs"].dir` | Host dir holding extra root certificates, PEM or DER (default `/usr/local/share/ca-certificates`) |

Where the files are is the only thing your environment says: `SANDBOX_PROJECTS_DIR` (default
`~/.config/claude-sandbox/projects`) and `SANDBOX_AUTH_FILE` (default
`~/.config/claude-sandbox/auth.json`, see
[Authentications](#authentications--configclaude-sandboxauthjson)). The web UI sets
`SANDBOX_WEB_BIND` / `SANDBOX_WEB_NAME` for every `run.sh` it starts: the address it listens on,
and the host name its `--bind` gave for it (plugins that publish what a session serves default
to it); `serve-oauth.sh` adds `SANDBOX_WEB_SUBDOMAINS=1`: what a session serves is then reached
through the web UI's subdomains, behind its sign-in.

Volume mounts are contributed by plugins via `pass_mount`; the core's container has none. The agent's
user, `node`, takes the uid of whoever runs `run.sh` (`HOST_UID`, set by the boot in
`src/orchestration/container/entrypoint.sh`), so what is mounted from the host is the agent's own and what the agent
writes in `/workspace` is yours: a web server running as a service user, not uid 1000, still hands
its sessions a `~/.claude` they can read, and can delete a run's mirror afterwards.

## Security model

The boundary is between the container and your machine; there is none inside the container.
Everything in it is the agent's: `node` is in the `docker` group, so the agent is root there
whenever it wants, and whatever enters the container — a token, a setup key, a file — it has.
What runs in the container is a **guardrail**, there to keep a well-meaning agent on track, never to
hold against one that is not:

- git-workspace's branch guard (`branchGuard`, on by default) is a `pre-push` hook that rejects pushes of other branches (`--no-verify` skips it); the
  managed settings, `/opt/plugins` and `/opt/agents` are root-owned and read-only. What actually
  keeps a branch safe is the forge's branch protection, and what the token may do.
- `DISABLE_AUTOUPDATER=1` / `COPILOT_AUTO_UPDATE=false` — the agent version is pinned at image
  build time.

Nothing the container does may reach your machine, so every part on the host treats what comes out
of it as hostile:

- Long-lived keys stay on the host: the GitHub App private key, service-account credentials,
  the proxies' keys, Claude's and Copilot's logins and tokens and your MCP servers' OAuth tokens never enter
  the container; it gets short-lived tokens in `/run/credentials`, mounted read-only, and the
  [credential proxy](#the-credential-proxy) adds the rest on the host.
- Nothing on the host runs what the container wrote: the changes a run made are listed by git
  inside its container (`docker exec`), never in its mirror here, whose `.git/config` is the
  agent's; Claude's `CLAUDE_HOME_MOUNT` mounts a copy of `~/.claude` per run, without its credentials, and takes nothing back.
- What the host connects to, it checks each time: the credential proxy's sockets are mounted
  read-only, so no sandbox can put itself between another one and the proxy. A route for the demo
  alone has its socket in a directory the sandbox never mounts.
- The user who runs the sandboxes is not in the `docker` group, which is root on the host: see
  [the Docker broker](#the-docker-broker).
- `data-mounts` hands the container a part of your machine by design (the project's own directory
  under `~/.local/share/claude-sandbox/data`, nothing else, read-only if you say so): it does nothing
  until you switch it on, and gives the agent exactly that: switch it on only for what you would let the agent run on your machine.

### The Docker broker

Whoever may use the Docker socket is root on the host (`docker run --privileged -v /:/host …`), and
the web UI is reachable over the network and starts containers that agents run code in. So on a
systemd host `install-host.sh --user NAME` sets up a broker ([src/broker/broker.py](src/broker/broker.py)), and NAME needs
no `docker` group: a root service, socket-activated on `/run/claude-sandbox/broker.sock`, which
only NAME may open. It runs from root's copy in `/usr/local/lib/claude-sandbox`, never from the
checkout NAME can write.

claude-sandbox never hands it a `docker` command line. It speaks a small typed API
([src/broker/sandbox_api.py](src/broker/sandbox_api.py)): one JSON request a connection,
`{"v": 1, "op": …, "args": {…}}`, each op's fields checked (an unknown one is refused), and what
Docker gets built from them there, by the broker alone: for `sandbox.create`, a JSON body for
Docker's API (`POST /containers/create` on its socket), for every other op a `docker` argv:

| Op | What it takes |
|----|---------------|
| `sandbox.create` | `name`, `image` (`claude-agent[:…]`, `claude-sandbox-…[:…]`, or the id of one, or of one of your containers' images), `env`, `mounts` (`source`, `target`, `readonly`), `features` (`tun`, `net_admin`, `kvm`, `sysbox`), `ports` (`container`, `host_ip`, `host_port` ≥ 1024), `network` (`bridge`, `none`), `user`, `workdir`, `entrypoint`, `command`, `labels` (`claude-sandbox.*`), `interactive`, `tty`, `remove`, `init`, `host_gateway`, `drop_capabilities` |
| `sandbox.start`, `stop`, `remove`, `exec` (no `env`), `inspect`, `logs`, `list` | your own containers alone (labelled `claude-sandbox.owner=<uid>` as the broker made them): another's is no such container |
| `image.build` | `tag` (`claude-agent[:…]`, `claude-sandbox-…`), `build_args`, `labels`, `target`; the context a tar on the connection, packed by the client as you (following `.dockerignore`): no `--allow`, `--network`, `--secret` or path of yours |
| `image.list`, `image.prune` (dangling ones), `host.info` (runtimes, version) | |

Never `--privileged`, a host namespace or a security option: there is no field for them. What an op
prints and reads (an exec, an attached start, a build's context) goes as frames on the connection,
through a pty of the broker's when a terminal was asked for; the client never hands over its
environment or file descriptors. Bind mounts: an absolute path under NAME's home, `/tmp`, `/var/tmp`
or `/run/user/<uid>`, owned by NAME, with no symlink on the way. The broker opens it component by
component (`O_NOFOLLOW`) and hands Docker a bind mount of that open file in its own root-only
`/run/claude-sandbox-broker`, until the container has started, so nothing NAME renames or swaps in
afterwards changes what is mounted. The host's CA certificates (`/usr/local/share/ca-certificates`)
are mounted read-only.

A container's `env` holds the run's secrets (`NB_SETUP_KEY`,
`upstream-proxy`'s `containerEnv`). A process's command line (`ps`, `/proc/<pid>/cmdline`) is
readable by every user on the host, so `env` is never on one: neither the broker nor your own
`docker` (no broker) runs `docker create --env NAME=VALUE`; the values go in the body of Docker's
API request, on its socket. Without a broker, that is the socket of `DOCKER_HOST` or of the current
docker context, which must be a unix socket (`unix://…`): a `tcp://` or `ssh://` Docker is refused.
Plugins hand `sandbox_docker` requests that carry env values on stdin (`sandbox_docker run -`), not
as an argument. Still visible to those who may read them anyway: `docker inspect` (the `docker`
group, which is root), and `/proc/<pid>/environ` of the container's processes (their uid, and root).

Its one client is layer 2's
[src/orchestration/host/sandbox_docker.py](src/orchestration/host/sandbox_docker.py), which only the services use: the sandbox service
([src/services/sandbox](src/services/sandbox)) calls it for the driver interface's runs and hands it on to the plugins (a plugin's host.sh as
`sandbox_docker OP [JSON]`, its Python as `services.sandbox.host.docker`): `BrokerDocker` where the broker's socket is (or the one
`CLAUDE_SANDBOX_BROKER` names), `LocalDocker` otherwise, which runs the very same argv as you (a
laptop, where you own Docker anyway; `CLAUDE_SANDBOX_BROKER=""` asks for it). The run says which:
`🐳 Docker: …`.

## Repository layout

The core is five layers under `src/` ([Architecture](#architecture)); what is written against them
sits beside it, each kind in a directory of its own.

| Path | Purpose |
|------|---------|
| [install-host.sh](install-host.sh) | the host's machine-wide setup, as root: packages, Docker, Sysbox, Docker's build cache, the Docker broker |
| [install.sh](install.sh) | sets a checkout up, without root: checks the host, the uv environment, the web UI's build, the `claude-sandbox` commands, the systemd user service |
| [run.sh](run.sh) | the command line: a link to [drivers/cli/run.sh](drivers/cli/run.sh) |
| [pyproject.toml](pyproject.toml), [uv.lock](uv.lock) | the uv project: Python version, and the test tools as its `dev` group |
| [Dockerfile](Dockerfile) | image: base tools, agent install stage, plugin install stage, the core's `container/` sides, permissions |
| [src/broker/](src/broker) | **layer 1, the Docker broker**: `sandbox_api.py` (the typed operations, their checks and the `docker` argv, shared with the client), `broker.py` (the root service that runs them for the sandboxes' user; see [The Docker broker](#the-docker-broker)) |
| [src/orchestration/](src/orchestration) | **layer 2, Docker orchestration**, which only the services use: `host/` (the host's Docker: `sandbox_docker.py`, the broker's client or your own docker; `image.py`), `container/` (**from started container to running agent**: `entrypoint.sh`, `agent-setup.sh`) |
| [src/services/](src/services) | **layer 3, what plugins, agents and the driver interface share**: `sandbox/` (a run's sandbox: its stage helpers, what a host stage is sourced with, `pass_*`, `on_exit`, `sandbox_docker`; `chat-wire.mjs`, the chat events the agents' `chat.mjs` speak and the web UI draws; and, for the driver interface alone, the host stage as a process, the run's image and container, and the session daemon, which holds every run that outlives its starter and keeps its conversation), `agent/` (what plugins say to the agent: briefing, managed policy, launch wrapper, MCP servers; `chat-bridge.mjs`, how a chat bridge finds its agent's SDK and CLI), `credentials/` (short-lived tokens minted on the host), `credproxy/` (the credential proxy), `delegation/` (the contract between an orchestrator's agent and what serves it on the host) |
| [src/interfaces/plugin/](src/interfaces/plugin), [src/interfaces/agent/](src/interfaces/agent) | **layer 4, what a plugin and an agent are written against**: which of them run (`host/plugins.py`, `host/agents.py`), what their `host.sh` / `web.sh` are sourced with (`host/plugins.sh`: `web_*`, `plugin_config`; `host/agents.sh`), what runs their stages in the image (`container/`) |
| [src/common/](src/common) | **beside the layers**: the checkout's path, a refusal (`Die`), a line said (`say`), for layers 3, 4 and 5 |
| [src/interfaces/driver/](src/interfaces/driver) | **layer 5, what a driver is written against, and where a run is put together**: project config and settings (`host/config.py`, `scopes.py`), named authentications (`auth.py`), the sandbox's own settings (`kernel.json`), the run (`runs.py`), the runs held on this machine (`sessions.py`), the delegation contract for the driver that serves it (`delegation.py`), its host stages in order (`stage.sh`), the boot's stages in order (`container/`) |
| [drivers/cli/](drivers/cli) | the command line driver: `run.sh` (the launcher, in the uv environment), `main.py` (a run as a session with this terminal attached; `--list`, `--attach`, `--stop`: the sessions held on this machine) |
| [drivers/orchestrator/](drivers/orchestrator) | the orchestrator driver: `main.py`, one long-running service per user, opening each orchestrator run's socket as its host stage asks and serving its agent the delegation contract there, checking every request; `serve.sh` starts it in the uv environment (its systemd user unit's command) |
| [drivers/web/](drivers/web) | **the web UI's server**, a driver: `main.py` (starts it), `api/` (the routes by resource, and their shapes in `api/models.py`), `front.py` and `proxy.py` (the guard, a tunnel to a plugin's server such as `code serve-web`, demo subdomains), `domain/` (sessions, projects, plugins, authentications, sign-ins: what the server is about, HTTP aside), `infra/` (paths, the plugin servers' sockets, files written in one step), `serve.sh` (starts it in the uv environment), `serve-oauth.sh` (the same behind Google sign-in) |
| [web/](web) | the web UI's pages — a React app (Vite, TypeScript): the dashboard and a session's chat (`src/pages`), their components by feature (`src/components`), `src/hooks`, `src/api`, `src/lib`, `src/styles` |
| [agents/](agents) | the agents themselves |
| [plugins/](plugins) | the plugins themselves |
| [tests/](tests) | what the tests share and what spans components: `support/` (the harness and the fixtures, registered by the root [conftest.py](conftest.py)), `stubs/`, the architecture's rules (`test_architecture.py`), `run.sh` end to end, the manifests, every agent's launch and chat bridge, and `e2e/` (boots the built image). Each component keeps its own tests beside it: `src/<part>/tests`, `plugins/<name>/tests`, `agents/<name>/tests`, `drivers/web/tests`, `drivers/orchestrator/tests`, `web/tests` (the page's under vitest, `npm test` in web, and the pages in a browser, `web/tests/e2e`), each with `unit/` (one part, what it talks to stood in for) and `integration/` (parts run together). `uv run pytest` runs every Python one; CI runs a component's only when something it depends on changed |

## Dependencies

The project is a [uv](https://docs.astral.sh/uv/) project: `uv sync` creates `.venv` from
`uv.lock`, and `run.sh`, `drivers/web/serve.sh` and the plugins' host scripts (their `python3`) run in
it. Add a library with `uv add <package>` where it saves code that would otherwise be maintained
here — `requests` for the GitHub API (`plugins/token-auth/github-app/github.py`), say. Scripts that run
inside the container use the image's system Python, so they stay standard library.
