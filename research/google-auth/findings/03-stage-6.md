**Feasibility:** open

# What changes in the stage 6 plan

Against the plan at `cae07c70`. This is our inference from the code and that plan; a requirements engineer decides the wording.

## How it fits what is there

The plan has a default Google credential for the machine (AUTH-30), kept by the credentials service, and a way to put a renewed further file
into an open run (USR-12, USR-13). The own identity uses both. The default credential is an ordinary federated one that names a token file;
the credentials service writes that file's content itself, signed for one hour and renewed every 30 minutes, say, where the plan had a renewer
push it. So `mint.py`, the broker and the proxy see what they see today, and the private key stays in the credentials service. (If the key
went into a run's plan, as a GitHub App's does, plugin code could sign for ever.)

## What becomes of today's credentials

| Today | Then |
|---|---|
| application default credentials from gcloud's directory (USR-11) | **replaced** by the machine's default credential: the own identity, or an uploaded file. Nothing is read from the host |
| `credentialFile` of an entry | **kept**, as an upload, for one entry that needs another identity: a service account key, a login file, or a federated credential whose token comes from a URL that containers reach |
| federated files that something on the host renews (USR-12) | **dropped**. The one further file left is the token that the credentials service signs |
| certificates (`certificate_config.json`, `trust_chain_path`) | **dropped** |
| programs and loopback addresses (USR-14) | **refused**, as now, but at the upload already |

## Requirements

| Requirement | Change |
|---|---|
| AUTH-30 | the default credential is the own identity or an uploaded file |
| AUTH-31, AUTH-33 to AUTH-36, NET-12, SEC-139 | **not built**: there are no renewers |
| AUTH-32 | the credentials service renews the signed token itself; nobody pushes |
| new | make the key pair; show the public key set and the commands for Google; make a new key, with the old one valid until you say so; no op, page or export gives the private key |
| USR-11 | stays |
| USR-12, USR-13 | narrowed to the signed token |
| USR-14 | also refuses a credential that names any file or certificate; checked at the upload and at an import |
| AUTH-04, TOK-28, VM-59 | `credentialFile` may be of any type that needs no host, so token-auth and gcp-vm load it as the proxy does |
| UPX-13, UPX-14, TOK-28 | the role: for the own identity `roles/iam.workloadIdentityUser` is enough |
| UPX-07, UPX-29, USR-15 | stay |
| MIG-17, MIG-19 | a login or a key is imported. For a credential that names host files the script says to set up the own identity |
| CFG-31, SEC-126, SEC-136 | the export leaves the signing key out: each machine makes its own, with a provider of its own at Google |
| SVC-25, SVC-27, SEC-124, STK-11, USR-05, NET-06, the images' table | lose their mention of renewers or pushes |

**If the answer to question 1 or 2 is no**, the sign-in joins AUTH-30 as a third source: a container like the agent's sign-in (SBX-57, SEC-132)
from an image with gcloud, whose result the credentials service keeps, and a notice on the dashboard once Google refuses it. **If only your
company's provider is allowed**, the renewers stay as planned.

## Open for the design

- Which library signs. PyJWT is in the project already, and the services' image would need it.
- One subject for the sandbox, or one for each authentication. One is simpler. With several, the role binding at Google says which entry may
  use which service account, but whoever has the key can sign for all of them.
- The machine's clock: Google refuses a token issued in the future [wif-other].
