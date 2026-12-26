# The web UI's access and served tools' model

`web-access.smt2` models REQUIREMENTS.md's Web UI › Installation and launch, › Google sign-in, › Demo
servers behind sign-in, › Claude sign-in state, › VS Code and › Development server, and SECURITY.md's
Web UI › Installation and launch, › Network exposure, › Google sign-in, › Demo servers behind sign-in,
› VS Code and › Development server (SPEC-39). It covers how the web driver's install hook builds the
pages, how `serve.sh` and the server start or refuse to, which requests the server lets through and
what it answers them, how `serve-oauth.py` puts Google sign-in in front of it and relays the demo
subdomains, how the dashboard checks Claude's sign-in and warns of a failed after-sign-in hook, how a
run's VS Code opens and goes, and what the development server passes on.

Each situation is one event, and the diagrams show one event each. Each transition is labelled with
its condition and the requirements whose clauses give it. Some facts hold wherever their event
happens, and are not drawn: the server has no login (WEB-12), and the sign-in proxy's cookie is the
whole domain's (WEB-21). Under that proxy, only accounts of the one domain get through (WEB-17). No
port of a demo is published on the host (WEB-23); off loopback without a login the server opens a port of
its own for each live demo (WEB-331). A started VS Code runs in a container of the run's own, as the user,
with no capabilities, on a network of its own that leads nowhere outside. It sees only the run's mirror,
its own data and what the plugin hands it (WEB-109, WEB-111, WEB-142, WEB-113), opens in restricted mode (WEB-114), has its AI chat off (WEB-115) and listens on
a port that answers only with the web UI server's secret (WEB-116). The development server listens on loopback with no login
(WEB-119, WEB-145).

## Installing and starting the server

```mermaid
stateDiagram-v2
    state "Install hook runs" as Hook
    state "Node 22 downloaded" as Downloaded
    state "Hook stopped with an error message" as HookStopped
    state "Pages built in web/dist" as Built
    state "serve.sh started" as Sh
    state "Server checks its flags" as Flags
    state "Stopped, exit status 1" as Exit1
    state "Refused to start, exit status 2" as Exit2
    state "Serving" as Serving

    [*] --> Hook : ./install.sh
    [*] --> Built : npm ci and npm run build in web, plugin web parts' own dependencies bundled (WEB-10, WEB-289)
    Hook --> Built : Node 20.19 or later with npm there (WEB-212, WEB-10)
    Hook --> Downloaded : Node missing, --yes or the user agrees (WEB-243)
    Hook --> HookStopped : Node missing, no consent (WEB-244)
    Downloaded --> Built : SHA-256 matches, installed in ~/.local/node (WEB-243, WEB-212)
    Downloaded --> HookStopped : SHA-256 does not match, nothing left (SEC-78)
    state "Build stopped, no pages, exit status 1" as BuildStopped
    Hook --> BuildStopped : a plugin web part's dependencies not installable as its lock file pins them (WEB-291)
    [*] --> BuildStopped : npm ci and npm run build in web, the same (WEB-291)
    [*] --> Sh : claude-sandbox-web
    Sh --> Exit1 : uv sync fails (WEB-08)
    Sh --> Exit1 : no uv and no uv environment (WEB-245)
    Sh --> Flags : environment synced (WEB-08)
    Flags --> Exit2 : --bind off loopback without --insecure-no-login (WEB-13)
    Flags --> Exit2 : --projects is not the environment file's (WEB-235)
    Flags --> Serving : checks passed (WEB-14, WEB-04)
    Serving --> [*] : port 8787 or --port (WEB-02, WEB-03), loopback or --bind (WEB-144, WEB-255)
    Built --> [*]
    HookStopped --> [*]
    Exit1 --> [*]
    Exit2 --> [*]
```

## A request to the server

```mermaid
stateDiagram-v2
    state "Request arrives" as Request
    state "Relayed to the demo, sign-in cookies removed" as Demo
    state "Answered 502" as Demo502
    state "Relayed to the demo's old address, perhaps another container's" as OldDemo
    state "Guard" as Guard
    state "Refused with 403" as R403
    state "Page" as Page
    state "Answered 503, pages not built" as Unbuilt
    state "VS Code of the run" as Vsc
    state "Relayed to VS Code" as VscOk
    state "Answered 502 with the reason" as Vsc502
    state "Answered 503, Retry-After 5" as Vsc503
    state "The API" as Api

    [*] --> Request
    Request --> Demo : behind serve-oauth.py, a live demo's subdomain (WEB-20, WEB-22, WEB-24)
    Request --> Demo : not behind it, a live demo's name under localhost or another accepted name (WEB-330)
    Request --> Demo502 : a demo's name with no live demo, never a page of the server's own (WEB-249, SEC-112)
    Request --> OldDemo : a resumed run's demo of before a crash, until the dev-server plugin's hook clears it (WEB-249, SEC-112)
    Request --> Guard : a live demo's name under a name of WEB-122 alone (WEB-330), which it refuses (SEC-75)
    Request --> Guard : the name of the demo this server itself is (WEB-25)
    Request --> Guard : any other
    Guard --> R403 : Host not accepted, or a foreign Origin (SEC-75)
    Guard --> Page : accepted Host (127.0.0.1, localhost or the IPv6 loopback in brackets, and the machine's names unless --bind is 127.0.0.1, the IPv6 loopback or localhost, WEB-242, WEB-05, WEB-122, WEB-25), path / or /chat
    Guard --> Vsc : accepted Host, under /plugins/vs-code/
    Guard --> Api : accepted Host, any other path
    Page --> Unbuilt : web/dist not built (WEB-09)
    Vsc --> VscOk : its server answers (WEB-143)
    Vsc --> Vsc502 : no run, no running session of it, plugin off, server exits (WEB-252)
    Vsc --> Vsc503 : a session of the run runs, view not come within 20 s (WEB-253)
    Demo --> [*]
    Demo502 --> [*]
    OldDemo --> [*]
    R403 --> [*]
    Page --> [*]
    Unbuilt --> [*]
    VscOk --> [*]
    Vsc502 --> [*]
    Vsc503 --> [*]
    Api --> [*]
```

## serve-oauth.py

```mermaid
stateDiagram-v2
    state "serve-oauth.py run" as Run
    state "Stopped, exit status 2" as S2
    state "Stopped, exit status 1" as S1
    state "Server on 127.0.0.1 at 8786, oauth2-proxy on 0.0.0.0 at 4180" as Up
    state "As Up, oauth2-proxy on HTTPS alone" as UpTls
    state "One child ended, the other stopped" as Ended

    [*] --> Run
    Run --> S2 : no --host, only one of --tls-cert and --tls-key, or an unknown argument (WEB-247)
    Run --> S2 : a flag after -- or an OAUTH2_PROXY_* variable not on the allowlist (SEC-77)
    Run --> S1 : oauth2-proxy not installed (WEB-248)
    Run --> S2 : a secret variable not set (WEB-256)
    Run --> Up : all checks passed (WEB-15, WEB-16), flags after -- passed on (WEB-120), --upstream-timeout=200s (WEB-300)
    Run --> UpTls : all checks passed, --tls-cert and --tls-key given (WEB-15, WEB-276), flags after -- passed on (WEB-120), --upstream-timeout=200s (WEB-300)
    Up --> Ended : server or oauth2-proxy ends (WEB-246)
    UpTls --> Ended : server or oauth2-proxy ends (WEB-246)
    Ended --> [*] : its status, or 128 plus the signal (WEB-246)
    S1 --> [*]
    S2 --> [*]
```

## The dashboard's Claude sign-in check

```mermaid
stateDiagram-v2
    state "Dashboard loads or comes back into view" as Trigger
    state "claude auth status asked" as Check
    state "Asks to sign in again" as Ask
    state "Asks nothing" as Silent
    state "A standing Not now forgotten" as Cleared

    [*] --> Trigger
    Trigger --> [*] : a sign-in dialog is open
    Trigger --> Check : no dialog open (WEB-47)
    Check --> Ask : signed out, no standing Not now (WEB-48)
    Check --> Silent : signed out, Not now since last signed in (WEB-49)
    Check --> Silent : no answer (WEB-250)
    Check --> Cleared : signed in (WEB-49)
    Ask --> [*]
    Silent --> [*]
    Cleared --> [*]
```

## A sign-in on the dashboard

```mermaid
stateDiagram-v2
    state "Signed in on the dashboard, after-sign-in hooks run" as SignedIn
    state "Still signed in, warning naming the agent and the hook's message" as Warned

    [*] --> SignedIn
    SignedIn --> [*] : every hook succeeded
    SignedIn --> Warned : an after-sign-in hook failed (WEB-277)
    Warned --> [*]
```

## A run's VS Code

```mermaid
stateDiagram-v2
    state "No VS Code button" as NoButton
    state "VS Code button clicked" as Clicked
    state "Tab of the run's own shows VS Code" as Shown
    state "Tab closed, error shown" as Closed
    state "Server started" as Started
    state "Server stopped, data directory removed" as Removed

    [*] --> NoButton : the session has ended (WEB-328), or its agent is not ready yet (WEB-334)
    [*] --> Clicked : vs-code enabled, run mirrored, the session runs and its agent is ready (WEB-108)
    Clicked --> Shown : its server answers without an error (WEB-108)
    Clicked --> Closed : its server answers with an error (WEB-251)
    Shown --> Closed : the session's page goes with its session (WEB-254)
    [*] --> Started : first request for the run's VS Code while a session of it runs and none of its servers does, image built where stale (WEB-110)
    Started --> Removed : run's last session deleted while the server runs, its container gone with the session before (WEB-112)
    NoButton --> [*]
    Shown --> [*]
    Closed --> [*]
    Removed --> [*]
```

## The development server

```mermaid
stateDiagram-v2
    state "Request to npm run dev" as Dev
    state "Page with hot reload" as Hot
    state "Passed on to 127.0.0.1 at 8787" as Passed
    state "Refused" as Refused

    [*] --> Dev
    Dev --> Hot : a page (WEB-118)
    Dev --> Passed : /api or /plugins, its own Origin or none (WEB-118)
    Dev --> Refused : /api or /plugins, a foreign Origin (SEC-76)
    Hot --> [*]
    Passed --> [*]
    Refused --> [*]
```
