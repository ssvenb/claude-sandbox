---
tests: []
verdict: inconclusive
---

# 102: GitHub with no token in the container

## Assumption

> git and gh work with no GitHub token in the container, over secret routes to github.com and api.github.com at plain http addresses on the cable, with no decryption of TLS and no certificate of ours.

Source: the task of 2027-01-02 (second assignment), G.

## Hypothesis

The client speaks **plain HTTP** to Envoy on the cable; Envoy originates **TLS** to the real GitHub hosts and injects the token (from a file, as in [098](../098-envoy-secret-routes/README.md)). git uses `url.<http>.insteadOf`; gh uses `http_unix_socket` with a `socat` relay to Envoy. The real token lives only in Envoy. It fails if any step needs TLS decryption, a certificate of ours, or a token in the container.

## Criteria (from the task)

Confirmed if all of these work: clone/fetch/push (incl. > 100 MB); `gh pr create/view/checks/merge`, `gh run watch`, `gh api` REST + GraphQL, `gh release download` (redirects to another host); the token replaced mid-operation; another repository refused by the token's rights; and no token in the container (env, files, git config, processes). Refuted (only after the user answers) if one of these cannot work without decrypting TLS or a token in the container.

## Timebox

120 minutes. Used: about 60 so far (the transport; the private-repo suite awaits a credential — see below).

## Setup and versions

- Envoy v1.40.2 by digest; uid 1000, no capability, read-only root. Client cable (internal isolated) + an outbound network for Envoy's egress to GitHub. Config: [gen.py](gen.py), [config/bootstrap.json](config/bootstrap.json).
- Envoy: one plain-HTTP `:80` listener, a vhost per GitHub host (`github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `uploads.github.com`, `lfs.github.com`), each a cluster that **originates TLS** to the real host (SNI + the system CA); the token from `state/token` is added as `Authorization` (Basic for git hosts, Bearer for the API), CDN hosts get none; anything else → 403.
- Client image [Dockerfile](Dockerfile): `git`, `gh` 2.108, `git-lfs`, `socat`, `curl` (Debian, unpinned). git: `url."http://github.com/".insteadOf "https://github.com/"` plus `/etc/hosts` mapping the names to Envoy. gh: `http_unix_socket: /tmp/gh.sock` with `socat UNIX-LISTEN:/tmp/gh.sock → Envoy:80`, and a **non-secret placeholder** `GH_TOKEN` (gh refuses to act with none).
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, this engineer's sandbox; real egress to github.com.

## How to run

`./run.sh` (transport only, no token). With a token: mint one first on the host, then
`TOKEN_FILE=/tmp/tok REPO=owner/name ./run.sh`. To mint from the App (as the token-auth plugin does):
`python3 mint.py <app_id> <private-key.pem> <owner/repo> > /tmp/tok`.

## Results so far (the transport, proven with no real token)

Raw: [results/run.log](results/run.log).

| Shown | Observed |
|---|---|
| git, plain HTTP to Envoy, TLS originated by Envoy, no cert of ours | `git clone` of a public repo through Envoy **succeeded** (`http://github.com/…` via `insteadOf`, Host `github.com`, Envoy → TLS github.com) |
| gh over `http_unix_socket` speaks **plain HTTP** (Envoy never sees TLS) | `gh api rate_limit` (placeholder token, Envoy's token file empty) returned GitHub's own **`401 Bad credentials`** — a real API reply, so the request crossed Envoy as plain HTTP and was TLS-originated to api.github.com |
| No real token in the container | the real token appears **nowhere** (env, files, git config, gh config, `~/.git-credentials`, process args); only a non-secret placeholder `GH_TOKEN` is set; git config holds no token |

So **the transport works with no real token and no TLS decryption**, for both git and gh. gh needs two things in the container: a `socat` relay to the gateway and a placeholder `GH_TOKEN`; the real credential is injected by Envoy.

## What is still open (needs a credential)

The private-repo operations — clone/fetch/**push (incl. > 100 MB)**, `gh pr create/view/checks/merge`, `gh run watch`, `gh api` REST+GraphQL, `gh release download`, token rotation mid-operation, and another-repo-refused — need a **real installation token**. The user supplied the App's **id, client id, and client secret**; GitHub mints an installation token only from the App's **private key** (an RS256-signed JWT), which the client secret cannot produce ([mint.py](mint.py) shows the exact flow). **Pending: the App's private key (`.pem`), or a fine-grained PAT scoped to the one repo.** The harness runs the whole suite the moment `TOKEN_FILE` is given.

## Verdict

**Inconclusive.** The transport — git and gh through Envoy over plain HTTP with TLS originated by Envoy and no token in the container — is **confirmed**. The token-bearing private-repo operations are not yet run, for want of a credential the client secret cannot mint.

## Recommendation (vs today's token file)

Worth it where the threat model needs it. **Today's `github-token` file** sits in the agent's container (`/run/credentials/github-token`, read-only, ≤24 h — SEC-10), and git/gh use it directly; it is simple and needs nothing in the gateway. **This design keeps the token out of the container entirely** (only a placeholder and a `socat` relay remain), at the cost of: per-host routes in the gateway, a `socat` relay and a placeholder in the container, TLS origination (so the gateway — not the container — is the TLS client to GitHub), and git/gh config (`insteadOf`, `http_unix_socket`). It is the stronger story for SEC-09 (no long-lived secret in the container), and it is the same shape as the secret routes already built (C). Recommendation: **adopt it for the design's secret-route model**, since it removes the one remaining real credential from the agent's container; keep the plain token file only as the fallback where a run must speak TLS to GitHub itself.

## Limits

- Transport shown against real github.com; the token-bearing suite not yet run.
- `gh` requires *some* token present; the placeholder is non-secret but is a value in the container's environment — the real secret is not.
- `iptables` backend; one run.
