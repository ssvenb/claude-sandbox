**Feasibility:** no assumptions

# Google authentication without the host

Analysis of 2026-12-27. [Plan](plan.md) · [What the sandbox needs](findings/01-uses.md) · [The options](findings/02-options.md) ·
[What changes in stage 6](findings/03-stage-6.md) · [Local tries](experiments/local-tries.md) · [Sources](sources.md)

## Recommendation

**Let the sandbox be its own identity provider.** The credentials service makes a key pair once. You register the public half with Google
once, as a workload identity pool provider with an uploaded key set. From then on the service signs a one-hour token for itself whenever
one is due, and Google exchanges it for access to the service accounts you allowed.

```mermaid
flowchart LR
  user["you, once"] -- "public key set, and a role on the service account" --> pool["Google: workload identity pool"]
  subgraph stack["the stack"]
    cred["credentials service: keeps the private key, signs a 1 h token"]
    mints["token-auth, gcp-vm, credential proxy"]
  end
  cred -- "signed token" --> mints
  mints -- "exchange" --> pool
  pool -- "federated token" --> mints
  mints -- "impersonate" --> sa["service account: 1 h access token"]
```

- **Why this one.** It uses nothing of the host, no sign-in that lapses and no downloaded key, and it covers every use the code has
  where a service account is named. Google documents uploaded key sets for providers it cannot reach. The code that mints tokens stays
  as it is.
- **It replaces the renewers** of the stage 6 plan (AUTH-31 to AUTH-36): the credentials service renews its own token, so there are no
  extra containers, no network for them and no `push-credential`.
- **Its price.** Somebody with rights over a Google project has to register it. Whoever reads the credentials service's volume gets a key
  that works until you replace the key set at Google. That is the same risk as a service account key, and an organisation that bans those
  may object to this too: ask first.

**Beside it, take uploaded credential files that need no host**: a service account key, or a login file made elsewhere. The upload is planned
already (AUTH-30), and only two loaders need a small change.

**Build the Google sign-in in the web UI only if you cannot register the provider.** It works in a container, but Google ends such a
session after 1 to 24 hours wherever a session length is set, and 16 hours is the default for many organisations. Unattended runs then
stop until you sign in again.

**Drop** every credential that rests on the host: token files, certificates and programs of the host, and gcloud's directory.

**Confidence:** high that the design is documented by Google and fits the code; medium that it works end to end, since no Google account
was at hand (ASM-40 tests it); unknown whether your organisation allows it.

## Questions only you can answer

| # | Question | What it decides |
|---|---|---|
| 1 | Can you, or an admin, create a workload identity pool in a Google project and grant a role on the service accounts? | Yes: the recommendation stands. No: build the sign-in |
| 2 | Does a policy limit the providers? `gcloud org-policies describe iam.workloadIdentityPoolProviders --project=PROJECT --effective` shows it. Would your security team accept a signing key kept in the sandbox? | If the sandbox's issuer is refused: the sign-in, or your company's own identity provider |
| 3 | What is today's credential? `jq '{type, source: (.credential_source // {} \| keys)}' ~/.config/gcloud/application_default_credentials.json` prints no secret; run it on an uploaded `credentialFile` too | `external_account`: something on the host renews it, and it is replaced. `authorized_user`: a plain sign-in, which goes on working when uploaded, until its session ends |
| 4 | Do you sign in to Google Cloud through another provider (Okta, Entra)? | If so, a sign-in lasts 12 hours at most with gcloud |
| 5 | If it has to be the sign-in: what session length has your organisation set, and is signing in again that often acceptable? | Whether unattended runs are possible with it |
| 6 | Does the machine run in a cloud (Google, Azure, AWS)? | Its metadata address may give tokens over the network, with nothing stored |

## Assumptions to test first

| ID | In short | Needs |
|---|---|---|
| ASM-40 | Google accepts the sandbox's own signed token, and all three uses work from it | a Google project whose owner you are; decides the recommendation |
| ASM-41 | a long run goes on past the life of its first signed token | nothing of Google's |
| ASM-42 | a sign-in made in one container mints from another | a person with a Google account; only if the sign-in is built |
| ASM-43 | the sign-in ends with the organisation's session length, and signing in again repairs open runs | an organisation with session control; only if the sign-in is built |
| ASM-44 | the same through an external identity provider, without saving the renewed refresh token | a workforce pool; only if question 4 is a yes and the sign-in is built |

Worded in full in [assumptions.md](../assumptions.md).
