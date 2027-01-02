# Requirements of `src/services/tokens`

What the tokens service shall do. It keeps every secret that the user has entered, and makes of them what a run may have. What holds of more than one component is in
[the root's requirements](../../../../spec/REQUIREMENTS.md).

## Authentications

- **AUTH-01** The tokens service shall keep the authentications, the identities that a run may act as, each under a name, with its type and the fields that this type declares: a GitHub App, a service account of Google Cloud, an API key.
- **AUTH-03** The tokens service shall keep each field that is a file (a private key) as a file of its entry and remove it with the entry.
- **AUTH-06** No setting shall hold a secret: a setting names an authentication, and only an authentication holds one.
- **AUTH-12** The types of authentications shall be the sandbox's own two, `api-key` with the secret `key`, and `oauth2-client` with `tokenUrl`, `clientId`, the secret `clientSecret` and, optional, `audience`, and those that the manifests of the plugins and agents declare: of each its fields, which are required, which are files and which are secret.
- **AUTH-27** If a setting names an authentication that there is not, one of another type than it takes, or one without a required field, then the run shall be refused, naming the setting and the authentication.
- **AUTH-48** A changed authentication shall hold, for the runs that are open too, from the next token that is minted and within 60 s for a secret route.

## Tokens

A plugin or an agent declares a token: its type, the code that mints it, and where it goes. It goes to the run's agent container or to a sidecar as a file, to a secret route as a header, or to another plugin's code.

- **CRED-06** When a run starts, the tokens service shall have each token of its grants minted in a job, which is handed the authentication that it is minted from, and again once two thirds of its life are over, as long as the run is open.
- **CRED-02** The tokens service shall put a token for the agent's container and one for a sidecar into `/run/credentials/<name>` there, replaced in one step, and one for a route into the gateway's file of that route.
- **CRED-16** Where a sidecar declares an authentication, the tokens service shall hand it that entry's fields as files in `/run/credentials/<name>/` as it starts.
- **CRED-09** If a token cannot be minted at the run's start, then the run shall be refused with what the job said; if it cannot be minted again later, then the tokens service shall try once a minute and leave the one before in place until its end.
- **CRED-10** When a run is over, the tokens service shall remove its tokens and mint no more for it.
- **PLG-33** When a plugin's code asks for a token of a type, the tokens service shall answer with one that an enabled plugin mints for the same run or, without a run, for the same project, or that there is none and why, so that neither plugin names the other.
- **CRED-12** The tokens service shall answer with a token that it has already as long as 20 minutes of its life are left, and never with one of another run or another project.
- **UPX-04** Where a route names an authentication of the type `api-key`, the tokens service shall take its key as the route's secret; where it names one of the type `oauth2-client`, a token that it gets with the entry's client ID and secret from its `tokenUrl`; and where it names one of another type, a token that an enabled plugin mints from it.

## Agents' logins

- **AGS-08** The tokens service shall keep one login for each agent, which its last sign-in left, the same for every run, and hand it to that agent's own code in a job alone.
- **AGS-13** The tokens service shall run one job at a time that renews an agent's login, and keep what it gives in the place of the login before.
- **AGS-17** When a driver asks whether an agent is signed in, the tokens service shall answer whether it keeps a login of the agent and whether the last renewal of it succeeded.

## Google

The sandbox is its own identity provider at Google, which the user registers there once, so that no key of a service account is needed.

- **AUTH-37** The tokens service shall make itself a signing key and an issuer that is no address of anybody's, and show the user the commands with which the sandbox is registered at Google and each service account let in.
- **AUTH-39** Where an entry of the type `gcp-service-account` has no credential file, the tokens service shall mint from a token that it signs for that entry alone, with the entry's name as its subject and a life of 1 h.
- **AUTH-43** If the credential file of such an entry is none of the types `service_account`, `authorized_user` and, with a `url` as its source, `external_account`, then the tokens service shall refuse it, naming its type.
- **AUTH-44** When the user has an entry checked, the tokens service shall ask Google for a token for it and show within 60 s that it got one, or at which step Google refused it and with which words.
- **AUTH-45** When the user asks for a new signing key, the tokens service shall make one beside the first, and go over to it, removing the first, once the user says so and a check with the new one has passed.
