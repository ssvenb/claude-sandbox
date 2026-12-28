**Feasibility:** open

# What changes in the stage 6 plan

Against the plan at `cae07c70`. This is our inference from the code and that plan; a requirements engineer decides the wording.

## How it fits what is there

The plan gives a run the files of the authentications it names (USR-03), and has a way to put a renewed further file into an open run (USR-12,
USR-13). The own identity uses both. Once it is set up, an entry with a `serviceAccount` and without an uploaded `credentialFile` gets one that the
credentials service makes: an ordinary federated credential that names a token file. The service writes that file's content itself, signed for
one hour and renewed every 30 minutes, say, where the plan had a renewer push it. The private key stays in the credentials service. (If it
went into a run's plan, as a GitHub App's does, plugin code could sign for ever.)

token-auth and gcp-vm then load a `credentialFile` as the proxy does, any type, and impersonate the entry's service account from it, unless
the credential is that account already. The proxy needs that exception too.

<a id="one-subject-for-each-authentication"></a>
## One subject for each authentication: recommended

A signed token lies in the plan of each run that names its entry, and with each plugin's process that is handed it (SBX-38). The agent never has
it. Whoever holds it can mint for every service account that its subject is bound to, while it lasts.

| | One subject for the sandbox | One for each authentication |
|---|---|---|
| A run set up for one service account | can mint for **all** that are registered | can mint for those of the entries it names, and no others |
| Google's records | show the same subject for every use | show which authentication, not which run |
| Role bindings at Google | one for each service account | the same number, each naming its own subject |
| To build | one credential for the machine, as AUTH-30 has it | a credential and a token for each entry |
| Renaming an entry | nothing | its binding has to be made anew, if the subject is the entry's name |

It costs you nothing more at Google and little more to build, so take several. Three limits stay: whoever has the private key can sign for
every subject; two runs of the same entry look the same to Google; and an entry that a run names only for gcp-vm's `vmAuth` needs no token, so
none should be made for that use.

## What becomes of today's credentials

| Today | Then |
|---|---|
| application default credentials from gcloud's directory (USR-11) | **replaced** by the own identity, for each entry with a service account. An uploaded default file (AUTH-30) serves entries that have neither. Nothing is read from the host |
| `credentialFile` of an entry | **kept**, as an upload, for one entry that needs another identity: a service account key, a login file, or a federated credential whose token comes from a URL that containers reach |
| federated files that something on the host renews (USR-12) | **dropped**. The one further file left is the token that the credentials service signs |
| certificates (`certificate_config.json`, `trust_chain_path`) | **dropped** |
| programs and loopback addresses (USR-14) | **refused**, as now, but at the upload already |

## Requirements

| Requirement | Change |
|---|---|
| AUTH-30, USR-11 | stay, for an entry that has neither a `credentialFile` nor the own identity |
| USR-03 | the plan holds, for each entry that the run mints with, the credential and the token made for it, and no other entry's |
| AUTH-31, AUTH-33 to AUTH-36, NET-12, SEC-139 | **not built**: there are no renewers |
| AUTH-32 | the credentials service renews the signed token itself; nobody pushes |
| new | make the key pair; make each entry's credential and token; show the public key set and the commands for Google; make a new key, with the old one valid until you say so; no op, page or export gives the private key |
| USR-12, USR-13 | narrowed to the signed token |
| USR-14 | also refuses a credential that names any file or certificate; checked at the upload and at an import |
| AUTH-04, TOK-28, VM-59 | `credentialFile` may be of any type that needs no host, so token-auth and gcp-vm load it as the proxy does; none impersonates an account from itself |
| UPX-13, UPX-14, TOK-28 | the role: for the own identity `roles/iam.workloadIdentityUser` is enough, for the entry's own subject |
| UPX-07, UPX-29, USR-15 | stay |
| MIG-17, MIG-19 | a login or a key is imported. For a credential that names host files the script says to set up the own identity |
| CFG-31, SEC-126, SEC-136 | the export leaves the signing key out: each machine makes its own, with a provider of its own at Google |
| SVC-25, SVC-27, SEC-124, STK-11, USR-05, NET-06, the images' table | lose their mention of renewers or pushes |

**If the provider cannot be registered** (questions 1 and 2), an uploaded service account key needs nothing beyond this table. **Only where keys
are forbidden too** (question 3) does the sign-in join AUTH-30 as another source: a container like the agent's sign-in (SBX-57, SEC-132)
from an image with gcloud, whose result the credentials service keeps, and a notice on the dashboard once Google refuses it. **If only your
company's provider is allowed**, the renewers stay as planned.

## Open for the design

- Which library signs. PyJWT is in the project already, and the services' image would need it.
- What the subject is: the entry's name, or an identifier that a rename leaves alone.
- The machine's clock: Google refuses a token issued in the future [wif-other].
