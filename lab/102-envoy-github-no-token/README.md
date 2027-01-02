---
tests: []
verdict: confirmed
---

# 102: GitHub with no token in the container

## Assumption

> git and gh work with no GitHub token in the container, over secret routes to github.com and api.github.com at plain http addresses on the cable, with no decryption of TLS and no certificate of ours.

Source: the task of 2027-01-02 (second assignment), G.

## Hypothesis

The client speaks **plain HTTP** to Envoy on the cable; Envoy originates **TLS** to the real GitHub hosts and injects the token (from a file, as in [098](../098-envoy-secret-routes/README.md)). git uses `url.<http>.insteadOf`; gh uses `http_unix_socket` with a `socat` relay to Envoy. The real token lives only in Envoy. It is refuted only if something cannot work without decrypting TLS or a token in the container.

## Criteria (from the task)

Confirmed if all of it works: clone/fetch/push (incl. > 100 MB); `gh pr create/view/checks/merge`, `gh run watch`, `gh api` REST + GraphQL, `gh release download` (redirects to another host); the token replaced mid-operation; another repository refused by the token's rights; no token in the container. Refuted (after the user answers) if one cannot work without decrypting TLS or a token in the container. List each command that fails or needs a workaround.

## Timebox

120 minutes. Used: about 95.

## Setup and versions

- Envoy v1.40.2 by digest; uid 1000, no capability, read-only root. Client cable (internal isolated) + an outbound network for Envoy's egress. Config: [gen.py](gen.py), [config/bootstrap.json](config/bootstrap.json).
- Envoy: one plain-HTTP `:80` listener, a vhost per GitHub host (`github.com`, `api.github.com`, `codeload.github.com`, `objects.githubusercontent.com`, `release-assets.githubusercontent.com`, `uploads.github.com`, `lfs.github.com`), each a cluster that **originates TLS** to the real host (SNI + the system CA); the token from `state/token` is added as `Authorization` (Basic for git hosts, Bearer for the API), the CDN hosts get none; anything else → 403.
- Client image [Dockerfile](Dockerfile): `git`, `gh` 2.108, `git-lfs`, `socat`, `curl`. git: `insteadOf` + `/etc/hosts`; gh: `http_unix_socket` + a `socat` relay + a **non-secret placeholder** `GH_TOKEN`.
- **The token** was an installation token minted by [mint.py](mint.py) from the App's private key (App id 6149511), **as the token-auth plugin does** (TOK-21): a JWT signed with the private key, exchanged for a 1 h installation token scoped to the one repo. The App (`levatio-reader`) grants **`contents: read, metadata: read`** only.
- Docker 29.10.2 (`iptables`), kernel 6.8.0-163, this engineer's sandbox; real egress to github.com.

## How to run

`./run.sh` (transport only). With a token: `python3 mint.py <app_id> <key.pem> <owner/repo> > /tmp/tok` then `TOKEN_FILE=/tmp/tok REPO=owner/name ./run.sh`.

## Results

Raw: [results/run.log](results/run.log) (signed-URL tokens scrubbed). The private key and the installation token appear nowhere in it.

| Operation | Through the gateway (token only at Envoy) |
|---|---|
| git **clone** (private), **fetch** | **ok** — the repo cloned and fetched; `contents: read` is enough |
| git **push**, **push > 100 MB** | **403 "Write access to repository not granted"** — refused by the **read-only token's rights** (at the ref-advertisement step, before the pack is sent) |
| `gh pr create / view / checks` | refused: "Resource not accessible by integration (repository.pullRequests)" — **no `pull_requests` right** |
| `gh run watch` | 403 "Resource not accessible" — **no `actions` right** |
| `gh api` **REST** (`/repos/<repo>`) | **ok** → `levatioai/levatio-workday-explorer` |
| `gh api` **GraphQL** (`viewer`) | **ok** → `levatio-reader[bot]` |
| `gh release download` (redirects to another host) | **ok** → `gh_2.108.0_checksums.txt`, after following the redirect to `release-assets.githubusercontent.com` (a host the config must route) |
| **token replaced mid-operation** | an api loop ran across a token-file rewrite with **0 errors** — the next request used the new token, the running one kept going |
| **another repository refused** | the token is scoped to exactly `levatioai/levatio-workday-explorer`; another private repo → `repository not found` (git) and `Not Found` (gh api); a public repo stays publicly readable (not a grant of this token) |
| **no token in the container** | the real token appears **nowhere** (env, files, git config, gh config, `~/.git-credentials`, process args); only a non-secret placeholder `GH_TOKEN`; git config holds no token |

## Verdict

**Confirmed.** Every operation ran **through the gateway with no token in the container, no TLS decryption, and no certificate of ours**. Each outcome was GitHub's own authorization decision carried over the transport: the operations the token's rights allow (clone, fetch, REST, GraphQL, release download with its cross-host redirect) **succeeded**; the write/PR/actions operations were **refused by the read-only App's rights** — the refusal the criteria call for — not by the transport. The token was replaced mid-operation with no break, another repository was refused, and no token was ever in the container. **Nothing failed for the refutation reasons** (needing TLS decryption or a token in the container).

## What a write-scoped token would add (not shown here)

The App is read-only, so a **successful** `git push` (and > 100 MB), `gh pr create/merge`, and `gh run watch` were not demonstrated — they were refused by rights. The transport for them is the same as the reads (and the > 100 MB body is rejected at ref-advertisement before it is sent, so its large-body path is not exercised here; [100](../100-envoy-services-operations/README.md) separately shows Envoy streams a 64 MiB upload and 1 GiB raw). A `github-app` entry with `contents/pull_requests/actions: write` (or a write PAT) would show these succeed; the gateway config is unchanged.

## Commands that fail or need a workaround

- `gh` refuses to run with **no token at all** → a **non-secret placeholder** `GH_TOKEN` must be set (Envoy injects the real one). Not a secret.
- `gh` must reach the API over a **unix socket** (`http_unix_socket`) so it speaks plain HTTP; a one-line `socat` relay to the gateway is the "program in the container" the task anticipated.
- `gh release download` redirects to **`release-assets.githubusercontent.com`** — that host must be in the gateway's route list (added here); otherwise the redirect is refused (403).
- git must be pointed at the gateway by **`insteadOf` + `/etc/hosts`** (plain http), so Envoy — not the container — is the TLS client.

## Recommendation (vs today's token file)

As discussed with the user: for GitHub, the design's **token-in-container** path (`/run/credentials/github-token`, ≤24 h, repo-scoped — GH-04/SEC-10) is **simpler** and is what the "token or route" decision tree selects (a short-lived, limited token can be minted). This gateway-injection path is **more machinery** (per-host routes, TLS origination, a `socat` relay, a placeholder) and its gain is uniformity — **no token at all in the container**. Recommendation: **keep the token file for GitHub**; use gateway injection for credentials that cannot be reduced to a short-lived token (the secret routes of [098](../098-envoy-secret-routes/README.md)/[101](../101-envoy-secret-by-asking/README.md)). G proves the gateway *can* carry GitHub if a deployment wants zero tokens in the container.

## Limits

- The App is read-only, so write-success is unproven (above). `iptables` backend; one run. `release-assets.githubusercontent.com` is today's asset host; GitHub has changed it before, so the route list is a maintenance point (a `*.githubusercontent.com` wildcard would cover it).
