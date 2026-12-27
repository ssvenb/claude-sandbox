# The web UI's access and served tools' model

`web-access.smt2` models REQUIREMENTS.md's Web UI › Installation and launch, › Google sign-in, › Demo
servers behind sign-in, › Claude sign-in state, › VS Code and › Development server, and SECURITY.md's
Web UI › Installation and launch, › Network exposure, › Google sign-in, › Demo servers behind sign-in,
› VS Code and › Development server (SPEC-39). It covers how the web server's image's build builds the
pages, how `serve.sh` and the web UI server start or refuse to, what the web server in front of it hands out itself and passes on, which
requests the web UI server lets through and what it answers them, how `--sign-in` puts the Google sign-in in front of both, how the dashboard checks an agent's sign-in and warns of a failed after-sign-in hook, how a
run's VS Code opens and goes, and what the development server passes on.

Each situation is one event, and the diagrams show one event each. Each transition is labelled with
its condition and the requirements whose clauses give it. Some facts hold wherever their event
happens, and are not drawn: the server has no login (WEB-12), and the sign-in proxy's cookie is the
whole domain's (WEB-21). Behind the sign-in, only accounts of the one domain get through (WEB-17). No
port of a demo is published on the host (WEB-23); off loopback without a login the server has one of
32 published ports for each live demo (WEB-331). Its container takes no connection but the web server's (SEC-127), and behind the sign-in the web server's none but the sign-in's (SEC-133). A started VS Code runs in a container of the run's own, as the user,
with no capabilities, on a network of its own that leads nowhere outside, with the web UI's container alone, and cannot open a connection
to the host (SEC-131). It sees only the run's mirror,
its own data and what the plugin hands it (WEB-109, WEB-111, WEB-142, WEB-113), opens in restricted mode (WEB-114), has its AI chat off (WEB-115) and listens on
a port that answers only with the web UI server's secret (WEB-116). The development server listens on loopback with no login
(WEB-119, WEB-145).

## Installing and starting the server

```mermaid
stateDiagram-v2
    state "Pages built in web/dist" as Built
    state "Build stopped, no pages, exit status 1" as BuildStopped
    state "serve.sh started" as Sh
    state "Server checks its flags" as Flags
    state "Stopped, exit status 1" as Exit1
    state "Refused to start, exit status 2" as Exit2
    state "Serving" as Serving

    [*] --> Built : the web server's image's build, or npm ci and npm run build in web, plugin web parts' own dependencies bundled (WEB-10, WEB-289)
    [*] --> BuildStopped : the same, a plugin web part's dependencies not installable as its lock file pins them (WEB-291)
    [*] --> Sh : serve.sh, in a checkout
    Sh --> Exit1 : uv sync fails (WEB-08)
    Sh --> Exit1 : no uv and no uv environment (WEB-245)
    Sh --> Flags : environment synced (WEB-08)
    Flags --> Exit2 : --bind off loopback without --insecure-no-login (WEB-13)
    Flags --> Serving : checks passed (WEB-14)
    Serving --> [*] : port 8787 or --port (WEB-02, WEB-03), loopback or --bind (WEB-144, WEB-255)
    Built --> [*]
    BuildStopped --> [*]
    Exit1 --> [*]
    Exit2 --> [*]
```

## A request to the web UI

```mermaid
stateDiagram-v2
    state "Request arrives" as Request
    state "The web server, in the stack" as WebServer
    state "Page, handed out by the web server" as Handed
    state "Answered 502 by the web server" as Away
    state "Answered 400 by the web server" as Invalid
    state "The web UI server" as Server
    state "Relayed to the demo, sign-in cookies removed" as Demo
    state "Answered 502" as Demo502
    state "Guard" as Guard
    state "Refused with 403" as R403
    state "Page, handed out by the web UI server" as Page
    state "Answered 503, pages not built" as Unbuilt
    state "VS Code of the run" as Vsc
    state "Relayed to VS Code, sign-in cookies removed" as VscOk
    state "Answered 502 with the reason" as Vsc502
    state "Answered 503, Retry-After 5" as Vsc503
    state "The API" as Api

    [*] --> Request
    Request --> WebServer : in the stack, past the sign-in where there is one (SEC-133)
    Request --> Server : to a server started from a checkout
    WebServer --> Handed : a page or a file of theirs, whatever the Host but a demo's form (WEB-340)
    WebServer --> Server : anything else, passed on unchanged (WEB-340, WEB-341)
    WebServer --> Invalid : a path that is not valid (WEB-340)
    WebServer --> Away : anything else, while the web UI server does not answer (WEB-342)
    Server --> Demo : behind the sign-in, a live demo's subdomain (WEB-20, WEB-22, WEB-24)
    Server --> Demo : not behind it, a live demo's name under localhost or another accepted name (WEB-330)
    Server --> Demo502 : a demo's name with no live demo, one still listed after a crash included, never a page of the server's own or another container's answer (WEB-249, SEC-112)
    Server --> Guard : a live demo's name under a name of WEB-122 alone (WEB-330), which it refuses (SEC-75)
    Server --> Guard : the name of the demo this server itself is (WEB-25)
    Server --> Guard : any other
    Guard --> R403 : Host not accepted, or a foreign Origin (SEC-75)
    Guard --> Page : accepted Host (127.0.0.1, localhost or the IPv6 loopback in brackets, and the machine's names unless --bind is 127.0.0.1, the IPv6 loopback or localhost, WEB-242, WEB-05, WEB-122, WEB-25), path / or /chat, from a checkout alone (WEB-343)
    Guard --> Vsc : accepted Host, under /plugins/vs-code/
    Guard --> Api : accepted Host, any other path
    Page --> Unbuilt : web/dist not built (WEB-09)
    Vsc --> VscOk : its server answers (WEB-143, WEB-22)
    Vsc --> Vsc502 : no run, no running session of it, plugin off, server exits (WEB-252)
    Vsc --> Vsc503 : a session of the run runs, view not come within 20 s (WEB-253)
    Handed --> [*]
    Away --> [*]
    Invalid --> [*]
    Demo --> [*]
    Demo502 --> [*]
    R403 --> [*]
    Page --> [*]
    Unbuilt --> [*]
    VscOk --> [*]
    Vsc502 --> [*]
    Vsc503 --> [*]
    Api --> [*]
```

## The Google sign-in

```mermaid
stateDiagram-v2
    state "install.sh run with --sign-in or a flag that goes with it" as Run
    state "Stopped, exit status 1, the stack as it was" as S1
    state "The sign-in in front of the web server, at 4180 or --sign-in-port" as Up
    state "As Up, over HTTPS alone" as UpTls

    [*] --> Run
    Run --> S1 : only one of --tls-cert and --tls-key, or a flag of the sign-in's without --sign-in (WEB-247)
    Run --> S1 : a --sign-in-flag or an OAUTH2_PROXY_* variable not on the allowlist (SEC-77)
    Run --> S1 : a secret variable not set, or a certificate's file not readable (WEB-338)
    Run --> Up : all checks passed (WEB-15, WEB-16), each --sign-in-flag passed on (WEB-120), 200 s for an answer (WEB-300)
    Run --> UpTls : the same, --tls-cert and --tls-key given (WEB-276)
    S1 --> [*]
    Up --> [*]
    UpTls --> [*]
```

## The dashboard's check of an agent's sign-in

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
