**Feasibility:** open

# The options

Google's pages were read on 2026-12-27; [sources.md](../sources.md) has their URLs and dates by the short names in brackets. "Build" is our
estimate. No option was tried against a real Google account.

## Comparison

| | Works without the host | You act | Stored in the volume, valid | Commonly forbidden by | To build |
|---|---|---|---|---|---|
| **A. The sandbox's own identity** (federation, uploaded key set) | yes | once; and to rotate | a private key, until its public half is replaced at Google | a list of allowed providers, or a custom constraint on them | medium: credentials service, General sheet |
| **B. Service account key** | yes | once; and to rotate | the key, for ever unless an expiry is set | key creation off, the default for organisations made since 2024-05-03 [orgpol] | very small: two loaders |
| **C. Google sign-in** (`authorized_user`) | yes | once, and again after each session: 1 to 24 h where set | a refresh token; six months unused ends it | session length; blocked apps | medium to large: a sign-in container with gcloud, a dialog |
| **D. Sign-in through an external provider** (`external_account_authorized_user`) | yes | every 15 min to 12 h, as the pool says | a refresh token, no longer than that session | the same | C, and a login configuration |
| **E. Federation with your company's provider** | if a container can get the token with a secret of its own | once, and as that secret lapses | the provider's client secret | needs the provider's admin | large: the planned renewers |
| **F. Federation by certificate** | with a CA and key made for it, yes; with the machine's certificate, no | when the certificate ends | a private key and its certificate | as A | A, plus certificates |

**Who steals the volume** can act as every service account the credential may impersonate, from anywhere, in A, B, E and F, until it is
revoked at Google. In C and D the thief has all that *you* may do in Google Cloud, not the sandbox's service accounts alone, until the
session ends or you revoke it. An organisation can also limit the data services it chooses to requests from trusted networks, with VPC
Service Controls [vpc-sc].

**Without a browser on the machine:** A, B, E and F need none at all. C and D need one anywhere, to open a link and copy a code back.

## A. The sandbox as its own identity provider: recommended

- **Fact.** A provider's key set can be uploaded "when the IdP's OIDC metadata endpoint URL isn't publicly accessible", at most 8 keys. The
  signed token must have the provider as its audience, and at most 24 h between issue and expiry [wif-other].
- **Fact.** `roles/iam.workloadIdentityUser` holds `iam.serviceAccounts.getAccessToken` [iam-roles], and can be granted to a single subject
  of the pool (`principal://…/subject/SUBJECT`) [wif-other]. So each authentication gets a subject of its own, bound to its own service
  account ([why](03-stage-6.md#one-subject-for-each-authentication)).
- **Fact.** An organisation can limit the providers in two ways: with `iam.workloadIdentityPoolProviders`, where all are allowed by default
  [orgpol], and with custom constraints on the provider's fields, `resource.oidc.issuerUri` among them; Google's own example requires one
  issuer [wif-custom]. The first can be open while the second refuses the sandbox.
- **Fact, local.** google-auth 2.62.2 loads such a credential as the default one and impersonates from it, with stand-ins for Google's two
  addresses ([tried](../experiments/local-tries.md)).
- **Once, at Google:** create a pool, a provider with the key set and a mapping `google.subject=assertion.sub`, and one role binding for each
  authentication, on its service account. The General sheet can show these commands filled in.
- **Counter-evidence.** Google recommends federation to be rid of stored secrets. Here one stays, so this is in substance a service account
  key under another name. What it gains is real but modest: the private key is made in the stack and never downloaded or uploaded; one key
  serves all service accounts; only one service ever holds it, and a run sees one-hour tokens of its own authentications; it is not subject to the key creation
  policy. **That last point is no way around a ban:** ask whoever set it.
- **Limit.** A route without a `serviceAccount` would act as the pool's own identity, which some APIs do not take [wif]. Such an entry should
  name a service account.

## B. A service account key

Google advises to avoid these keys "whenever possible" [key-bp]. They have no session limit and do not expire by themselves [dev-cred].
An organisation can set an expiry of 1 h to 90 days for new ones [orgpol]. Worth taking because it costs nearly nothing, and the
second choice where keys are allowed: no session ends, so unattended runs go on, which the sign-in cannot promise. Give each service account
a key of its own; one key that may impersonate them all would let any run that has it do so too.

**Inference.** Where the key is that of the very service account asked for, the code should use it directly. Google says that the calling and
the called account "can't be the same" in most cases [short-lived].

## C. The Google sign-in

- **It can run in a container, up to the point where a person signs in.** `gcloud auth application-default login --no-launch-browser`, without
  a terminal, prints the link and waits for the code on its input: the pattern of the agent's sign-in (SBX-57). The program unpacks to
  524 MB ([tried](../experiments/local-tries.md)).
- **It lapses.** Google: session control covers the console, gcloud and "any third party OAuth application that requires the Cloud Platform
  scope", with sessions of 1 to 24 h, and "you must not use … user credentials for server-to-server deployment" [oauth2]. When it ends,
  google-auth raises an error that asks for a new login (`google/oauth2/reauth.py`); nothing in a container can answer it. An admin can
  exempt apps or groups [session].
- **Does the 16 h default reach this sign-in? Not settled.** The session page names "Google Cloud console and Google Cloud SDK" [session].
  Application default logins use another client, "Google Auth Library"; the OAuth page's wording covers it, and one user reports such a
  login lapsing, cured when an admin trusted that client and exempted trusted apps [aidevops]. ASM-43.
- **Own OAuth client instead of gcloud's.** It would save the gcloud image, but the copied code no longer exists for such clients [native-app],
  so it needs a redirect to the web UI, a consent screen and, while that is external and in "Testing", a new sign-in every 7 days [oauth2].
  Session control applies all the same.
- **Impersonation on top is what the code does already.** It limits the tokens that are handed out, not what the stored login can do.

## D. Workforce identity federation

- The same command works with a login configuration, also without a browser ([tried](../experiments/local-tries.md)). Google issues a refresh token
  [dev-cred], but the gcloud session lasts 1 h by default and 12 h at most [wf-manage].
- Extended sessions of up to 90 days exist [wf-extended], for the Gemini Enterprise apps and for OAuth apps that a project of yours owns.
  gcloud is not on that list, so they would take an OAuth client of your own.
- google-auth takes a new refresh token when Google sends one and keeps it in memory alone (`external_account_authorized_user.py`,
  `_perform_refresh_token`). If Google replaces it each time, the stored one goes stale. ASM-44.

## E. Your company's identity provider

A container can fetch a token where it needs only a secret of its own (OAuth client credentials, say). Google's library can read a token
from a URL by itself, but only by a GET with fixed headers (`identity_pool.py`, `_UrlSupplier`), which a usual token endpoint does not
serve. So this takes the planned renewers. Worth it only if policy demands that provider.

## F and today's host-bound set-ups: can a container do the same?

| Today's credential rests on | In a container? |
|---|---|
| a certificate file issued to the machine | a copy works until the certificate ends; its renewal stays on the host. A CA made for the sandbox does work [wif-x509], but gives nothing that A does not |
| a key in a TPM, or a domain login | no: not without a device or files of the host |
| an agent of the host (a socket, SPIFFE's for one) | no: not without a mount |
| a program (`credential_source.executable`) | only if it needs nothing but the network and a secret; then it is E |
| the metadata address of a cloud VM | often yes: it is a network address, no file. On a Google VM google-auth asks it by itself; Azure's gives a token that federation takes, by a configuration of Google's own making [wif-clouds]. Containers may be kept from it, so it has to be tried |

## Ruled out

- **OAuth device flow:** Google allows it for a short list of scopes, and `cloud-platform` is not among them [device].
- **A copied code with a client of your own:** no longer supported [native-app].
- **gcloud's own client for wider scopes** (Drive, Sheets, Analytics): gcloud warns that these will be blocked for it. `cloud-platform` is not on
  that list (gcloud 596.0.2, `surface/auth/application_default/login.py`).
- **Longer or chained tokens:** a delegation chain of several service accounts [short-lived] and tokens of 12 h [orgpol] still need a first
  credential, which is the question here (inference).
