**Feasibility:** no assumptions

# What the sandbox needs from Google

Read at `dcf2c92b`. All facts, confidence high.

**In one line:** every use needs a one-hour access token with the scope `cloud-platform`, nearly always for a named service account. Nothing
uses a Google identity token, and nothing needs the user's own identity but a proxy route without a `serviceAccount`.

| Use | Token | Refreshed by | Credential types its code takes |
|---|---|---|---|
| **token-auth**, `gcp-token` for the agent (TOK-28; `plugins/token-auth/gcp-service-account/mint.py`) | the service account's, 3600 s, by `generateAccessToken`. The container's stand-in metadata server hands it on, and serves no identity token (`bin/metadata.py`) | the credentials service, every 40 min (`REFRESH`, `plugin.py:34`) | default credential: any type. `credentialFile`: a federated one alone (`identity_pool.Credentials.from_file`) |
| **credential proxy**, a route's bearer token (UPX-13; `src/services/credproxy/host/proxy.py`, `_gcp_token`) | the service account's where the entry names one, else the credential's own identity; downscoped at `sts.googleapis.com` where the route has an `accessBoundary` (UPX-15) | the proxy, 10 min before the end | any type, in both places |
| **gcp-vm's broker**, for `compute.googleapis.com` (`plugins/gcp-vm/host/broker.py:191`) | the service account's, held by the broker alone | the broker, when it lapses | as token-auth |

- The identity that mints needs a role on each service account that includes `iam.serviceAccounts.getAccessToken` (TOK-28 and UPX-14 name
  `roles/iam.serviceAccountTokenCreator`).
- gcp-vm's `vmAuth` is only a name put on the VM (VM-87). It needs no credential.
- **A gap found on the way:** a service account key, or a login file, uploaded as `credentialFile` works for the proxy and fails for token-auth
  and gcp-vm, since these two load federated files alone ([tried](../experiments/local-tries.md)).
