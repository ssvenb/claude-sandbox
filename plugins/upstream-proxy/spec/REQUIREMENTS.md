# Requirements of `plugins/upstream-proxy`

What `plugins/upstream-proxy` shall do. What holds of more than one component is in [the root's requirements](../../../spec/REQUIREMENTS.md).

## Plugins

### upstream-proxy

- **UPX-01** Where the run's configuration gives the upstream-proxy plugin a `routes` setting that is not empty, the sandbox shall run the plugin, whichever agent runs.
- **UPX-02** If the run's configuration gives the upstream-proxy plugin no routes (none, or an empty list), then the sandbox shall not run the plugin, so that it starts no host proxy and serves a container no route and hands it no variable, whether or not the plugin's settings hold `grants`.
- **UPX-32** While the upstream-proxy plugin runs (UPX-01), if its settings hold `grants`, then the sandbox's run shall stop with an error message, saying to move each grant's `auth`, `allowMethods` and `allowPaths` onto the route it names, before it starts the host proxy.
- **UPX-31** If the plugin's `routes` is not a list, or one of its routes is not an object, lacks a `name` or an `upstream`, has a `name` of other characters than letters, digits, `_`, `.` and `-` or one starting with `.` or `-`, a `containers` other than `sandbox`, `siblings` and `both`, an `upstream` that is not an absolute `http` or `https` URL once its `${VAR}`s are expanded from the environment of the sandbox's run, a `port` that is not a number, or an empty `allowMethods` or `allowPaths`, then the sandbox's run shall stop with an error message before its container starts.
- **UPX-03** The upstream-proxy plugin shall have the credential proxy serve each route to each container the route is for (CPX-01), and have the sandbox bridge it there to the loopback port the route's `port` names (CPX-08).
- **UPX-04** Where a route's `auth.credential` names an `api-key`, the proxy shall send the entry's `key`, as it is, in the header the route's `auth.header` names, or as `Authorization: Bearer <key>` where `auth.header` is not set.
- **UPX-37** Where a route's `auth.credential` names an `oauth2-client`, the proxy shall send `Authorization: Bearer <token>`, with a client-credentials token it obtains from the entry's `tokenUrl` (with the entry's `audience`, where set) and keeps until a minute before it expires.

A route's `auth.credential` names one of the user's [authentications](../../../src/interfaces/driver/spec/REQUIREMENTS.md#authentications), whose type
says how the proxy authenticates (UPX-04, UPX-37, UPX-13):

| Type | Sent as |
|------|---------|
| `api-key` (a model provider's key, say) | `Authorization: Bearer <key>` (OpenAI and most others), or as it is in the header `auth.header` names (`x-api-key` for Anthropic, `api-key` for Azure OpenAI) |
| `oauth2-client` | `Authorization: Bearer <token>`, a client-credentials token from its `tokenUrl` (with its `audience`), kept until a minute before it expires |
| `gcp-service-account` | `Authorization: Bearer <token>`, minted on the host for its `serviceAccount`, which it has to name (UPX-08), with its `credentialFile`, else on the sandbox's own identity (AUTH-38) |

```json
{ "name": "azure-openai", "port": 8082, "upstream": "https://my-resource.openai.azure.com",
  "auth": { "credential": "azure-openai", "header": "api-key" },
  "containerEnv": { "AZURE_OPENAI_ENDPOINT": "http://127.0.0.1:8082" },
  "credentialEnv": ["AZURE_OPENAI_API_KEY"] }
```

- **UPX-05** The upstream-proxy plugin shall set the variables a route's `containerEnv` gives in each container the route is for, with each `${VAR}` in a value replaced by that variable's value in the environment of the sandbox's run (empty where it is unset).
  A Cloud Storage route points the storage clients at the proxy through its `containerEnv`, as the
  example project file does: `STORAGE_EMULATOR_HOST` (the Python, Go and Node clients, which then
  send no credential of their own) set to the route's local URL, and
  `CLOUDSDK_API_ENDPOINT_OVERRIDES_STORAGE` (`gcloud storage`) to its `/storage/v1/`. Plain
  `curl http://127.0.0.1:<port>/storage/v1/b/my-bucket/o` works without either.
- **UPX-06** The upstream-proxy plugin shall set each variable a route's `credentialEnv` names to the placeholder `proxied-on-the-host` in each container the route is for.
- **UPX-08** If a route's `auth.credential` names an authentication the authentication file lacks, one of a type other than `api-key`, `oauth2-client` and `gcp-service-account`, or one without a field its type requires (a `gcp-service-account` without a `serviceAccount`), then the sandbox's run shall stop with an error message before its container starts, before the credential proxy serves its routes (CPX-01).
- **UPX-42** The upstream-proxy plugin shall declare the authentication types that a route's `auth.credential` names (AUTH-12): `api-key` with the field `key` (a secret); `oauth2-client` with `tokenUrl`, `clientId`, `clientSecret` (a secret) and, optional, `audience`; and `gcp-service-account` with `serviceAccount`, the account whose tokens the sandbox mints, and, optional, `project` and `credentialFile` (an uploaded Google credential that needs nothing of the host, a key of the service account say, used in place of the sandbox's own identity: AUTH-38, AUTH-43).
- **UPX-09** Where a route has no `auth.credential`, the proxy shall add no credential to the requests it relays.
- **UPX-36** The proxy shall not relay a request's own `Authorization`, `api-key`, `x-api-key` and `Host` headers.
- **UPX-10** The upstream-proxy plugin shall hand a route to the containers its `containers` names: the sandbox for `sandbox`, the siblings (the run's containers beside the sandbox, a demo, say) for `siblings`, and both for `both` or where it is not set.
- **UPX-11** The upstream-proxy plugin shall give the sandbox and the siblings each a route set of its own, holding their routes alone, and the `containerEnv` and `credentialEnv` of their routes alone, so that two routes, one for each side, may share a port and a variable.

```json
{ "routes": [
  { "name": "api-agent", "containers": "sandbox", "port": 8082, "upstream": "https://api.example.com",
    "auth": { "credential": "api-test" }, "containerEnv": { "API_URL": "http://127.0.0.1:8082" } },
  { "name": "api-demo", "containers": "siblings", "port": 8082, "upstream": "https://api.example.com",
    "allowMethods": ["GET"], "auth": { "credential": "api-demo" },
    "containerEnv": { "API_URL": "http://127.0.0.1:8082" } } ] }
```

- **UPX-12** The separation of sandbox and sibling routes shall be treated as access separation, not a boundary against the agent: whatever a demo route reaches the agent reaches too, one restart later, so a demo shall be given different or less access, never more.
- **UPX-13** Where a route's `auth.credential` names a `gcp-service-account`, the host proxy shall mint an access token itself, with the entry's `credentialFile`, or on the sandbox's own identity the credential of USR-12, by having it act as the entry's `serviceAccount`, or directly where it is that account's own, send it as `Authorization: Bearer <token>`, and mint a new one 10 minutes before it expires.
- **UPX-14** The identity the host proxy mints with for a route's `gcp-service-account` entry shall need on the entry's `serviceAccount`, unless it is that account itself, `roles/iam.workloadIdentityUser` where it is the sandbox's own, and `roles/iam.serviceAccountTokenCreator` where it is another.
- **UPX-15** Where a `gcp-service-account` route sets `auth.accessBoundary`, the host proxy shall exchange each token it mints at `sts.googleapis.com` for one downscoped by that [Credential Access Boundary](https://cloud.google.com/iam/docs/downscoping-short-lived-credentials) (Cloud Storage only), and send that one.
- **UPX-23** If a `gcp-service-account` route's token cannot be minted (the credential is refused or has ended, the grant of UPX-14 is missing, or the access-boundary exchange is refused), then the sandbox's run shall stop with an error message before its container starts, before the credential proxy serves its routes (CPX-01).
- **UPX-16** Where a route sets `allowMethods`, `allowPaths` or both, the proxy shall relay only a request whose method is one of `allowMethods` and whose path lies under a prefix of `allowPaths` (each where set) and that UPX-19 does not refuse, and answer any other with 403 without relaying it.
- **UPX-17** Where a route sets neither `allowMethods` nor `allowPaths`, the proxy shall refuse no request for its method or its path, but one UPX-19 refuses.
- **UPX-18** The proxy shall take a request's path, its query left out, as lying under an `allowPaths` prefix where the prefix's segments, each percent-decoded, begin the path's (`/v1/models` covers `/v1/models` and `/v1/models/x`, not `/v1/modelsX`).
- **UPX-19** If a request's path has a `.` or `..` segment once it is percent-decoded until nothing changes, with `\` taken as `/` and a segment's `;` parameters left out, then the proxy shall answer it with 403 without relaying it, whatever the route's `allowMethods` and `allowPaths`.
- **UPX-33** If a request the route's `allowMethods` and `allowPaths` permit has a body larger than the route's `maxBodyBytes` (8 MiB where it is not set), then the proxy shall answer it with 413 without relaying it.
- **UPX-39** When the proxy relays a request, it shall send the upstream the request's whole body, whether the client framed it by `Content-Length` or sent it chunked (`Transfer-Encoding: chunked`).
- **UPX-40** If a request that UPX-16, UPX-19 and UPX-33 do not refuse has a body that ends before the length its `Content-Length` gives, or a chunked body that is framed wrong or ends before its last chunk, then the proxy shall answer it with 400 without relaying any of it.
- **UPX-41** Where the environment of the run that serves a route set (CPX-02) sets `HTTPS_PROXY` or `HTTP_PROXY` (or their lower-case names), the credential proxy shall send each request it relays for that route set to an `https` or `http` upstream respectively through that proxy, unless `NO_PROXY` names the upstream's host, the upstream's host remaining the request's only destination (UPX-20).
- **UPX-34** If the proxy cannot read a route's credential, or cannot obtain its token, for a request it would relay, then the proxy shall answer the request with 502 without relaying it.
- **UPX-35** If the proxy cannot reach a route's upstream, or the upstream sends nothing for 120 seconds (600 where the route sets `stream`) before its answer, then the proxy shall answer the request with 502.
- **UPX-20** The proxy shall send each request it relays, and the credential with it, to the host of its route's `upstream` alone, whatever host the request's target, its headers or its body name.
- **UPX-38** When the upstream answers a relayed request, the proxy shall hand the answer back with the upstream's status, headers and body, the upstream's address in the headers and in a text body (JSON, XML, `text/…`) replaced by the route's local URL (its `localUrl`, else `http://127.0.0.1:<port>`), unless the route sets `rewriteUrls` to `false` or sets `stream`.
- **UPX-21** When the upstream answers a relayed request with a 3xx, the proxy shall not follow it but hand it back as UPX-38 says, its `Location` rewritten like any other header, so that the credential goes to no host the `Location` names.
- **UPX-24** Each run's routes shall be a route set of the run's own in the one credential proxy (CPX-01), served from the run's `serve` until the run stops them or closes: no two runs share a route set.
- **UPX-25** The credential proxy shall take a route set's `upstream`s' `${VAR}`s from the environment of the run that serves it, at its `serve` (CPX-02), so that a changed variable takes effect from the run's next start.
- **UPX-29** The host proxy shall take a route's credential, for each request it relays, from the authentication file as it is then (USR-04, USR-05), so that a changed `api-key` takes effect with the next request.
