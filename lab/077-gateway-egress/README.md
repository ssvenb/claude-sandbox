---
tests: [ASM-117]
verdict: inconclusive
---

# 077: egress through agentgateway: TLS opened for GitHub alone, tokens added, writing by rule

## Assumption

> One agentgateway, set as `HTTPS_PROXY` of two containers, opens TLS for `github.com` and `api.github.com` alone, by a certificate authority of its own, and passes every other host on with that host's own certificate. It adds to each container's requests a token of its own from a file: `git push` and `gh pr create` work in the one whose rules allow them by method and path and are refused by the gateway in the other; a replaced file counts within a minute without a restart. `npm install` and Claude Code work through it.

Source: [ASM-117](../../research/assumptions.md), page [04-parts](../../research/alternatives/findings/04-parts.md).

## Hypothesis

The tunnel's inside goes through listeners chosen by the TLS name, so that two are opened and the rest is not; a rule inside still sees the session's address. It fails if the caller is lost inside the tunnel.

## Criteria

- **Confirmed:** each sentence of the assumption is seen, against the real GitHub and npm.
- **Refuted:** one does not hold. By the task, `refuted` only after the user has answered.

## Timebox

30 minutes. Used: under 15.

## Setup and versions

The [stand](../agentgateway/README.md): agentgateway v1.9.0, Docker 29.10.2. The real GitHub, with this run's short-lived token in the gateway's files; npm's real registry; Claude's real API.

## How to run

`./run.sh`, with `GITHUB_TOKEN_FILE`, `REPO` and `BRANCH` (a branch of your own). `PUSH=1` pushes for real, `PR_ARGS` opens the pull request.

## Results

Raw: [results/run.log](results/run.log).

| Check | Observed |
|---|---|
| Certificate seen | GitHub's two: the gateway's. npm, Anthropic, example.com: their own |
| In the container | `GH_TOKEN=placeholder` |
| Session a | `git ls-remote`, `clone`, `push`, `gh pr list`, `gh pr create` work; another repository: 404 by the gateway |
| Session b | reads work; `git push`, `gh pr create`, `POST …/pulls` and a GraphQL mutation (also written `\u006d…`): refused by the gateway; a forged `x-caller` header changes nothing |
| Token file replaced | counts after 0.9 to 1.5 s; b not touched |
| `npm install` | works |
| Claude Code | reaches the real API unread, which answers 401 to a made-up token |

The real push and pull request of session a: [results/push.log](results/push.log).

## Verdict

**`inconclusive`, for one clause:** everything held but that Claude Code *answers a prompt* at the real API, which needs a real login ([086](../086-gateway-claude-login/README.md)); asked for one on 2027-01-01, the answer was "Leave it open".

## Limits

- **By method and path alone GitHub's GraphQL cannot be split**: `gh` reads and writes at `POST /graphql`. The rule reads the body and refuses whatever has the word `mutation` in it, which also refuses a harmless search for that word.
- Both sessions' files held the same token here. With tokens by role, as today, GitHub refuses a second time.
- A route cannot be chosen by the caller directly: a line before the routes writes the address into a header, which the routes match and remove.
- Only port 443 is opened here. Each session with GitHub costs about 20 lines.

## Implications

The `CONNECT` and certificate code that option B would need is not ours to write. **Ours stays: the minting of GitHub's tokens**, which would write each into a file (for git as base64 of `x-access-token:<token>`). Something has to write the rules of each session, too.
