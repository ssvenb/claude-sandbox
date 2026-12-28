**Feasibility:** no assumptions

# Sources

All accessed 2026-12-27. "Updated" is the date the page itself gives. Text in quotation marks on the pages was checked against the page's own text.

| Name | Source | Updated |
|---|---|---|
| oauth2 | https://developers.google.com/identity/protocols/oauth2 | 2026-11-19 |
| native-app | https://developers.google.com/identity/protocols/oauth2/native-app | 2026-12-10 |
| device | https://developers.google.com/identity/protocols/oauth2/limited-input-device | 2026-11-19 |
| session | https://docs.cloud.google.com/access-context-manager/docs/session-controls-for-reauthentication | 2026-12-10 |
| orgpol | https://docs.cloud.google.com/resource-manager/docs/organization-policy/restricting-service-accounts | 2026-12-10 |
| key-bp | https://docs.cloud.google.com/iam/docs/best-practices-for-managing-service-account-keys | 2026-12-16 |
| dev-cred | https://docs.cloud.google.com/docs/security/bps-for-protecting-developer-credentials | 2026-12-17 |
| wif | https://docs.cloud.google.com/iam/docs/workload-identity-federation | 2026-12-16 |
| wif-other | https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-other-providers | 2026-12-16 |
| wif-x509 | https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-x509-certificates | 2026-12-16 |
| wif-custom | https://docs.cloud.google.com/iam/docs/workload-identity-federation-custom-constraints | 2026-12-17 |
| wif-clouds | https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-other-clouds | 2026-12-16 |
| short-lived | https://docs.cloud.google.com/iam/docs/create-short-lived-credentials-direct | 2026-12-16 |
| vpc-sc | https://docs.cloud.google.com/vpc-service-controls/docs/overview | 2026-12-22 |
| org-policies | https://docs.cloud.google.com/sdk/gcloud/reference/org-policies/describe and https://docs.cloud.google.com/sdk/gcloud/reference/org-policies/list-custom-constraints (the commands of the index page) | 2026-05-27 |
| iam-roles | https://docs.cloud.google.com/iam/docs/roles-permissions/iam | 2026-12-16 |
| wf-manage | https://docs.cloud.google.com/iam/docs/manage-workforce-identity-pools-providers | 2026-12-16 |
| wf-extended | https://docs.cloud.google.com/access-context-manager/docs/extended-session-length-for-workforce-identity-federation | 2026-12-14 |
| aidevops | https://github.com/marcusquinn/aidevops/issues/36898 (third party, one user's report; low confidence) | |
| gcloud | https://dl.google.com/dl/cloudsdk/channels/rapid/downloads/google-cloud-cli-linux-x86_64.tar.gz, version 596.0.2 | 2026-12-23 |
| google-auth | https://pypi.org/project/google-auth/, and the installed source of 2.62.2 | |

**The library.** google-auth: latest 2.63.7 (2026-12-15), in `uv.lock` 2.62.2, Apache 2.0, Python 3.10 and later, eight releases between
2026-11-20 and 2026-12-15. Its old repository is archived; it lives in https://github.com/googleapis/google-cloud-python, which counts
760 open issues and pull requests for all its packages together. gcloud: Apache 2.0 by its `LICENSE`. No new library is needed for the recommendation.

**Where sources differ**

- Whom the 16 h session default reaches: "Google Cloud console and Google Cloud SDK" [session], against "any third party OAuth application that
  requires the Cloud Platform scope" for session control as a whole [oauth2]. ASM-43.
- How long a workforce session can be: 12 h for gcloud [wf-manage], 90 days for certain apps [wf-extended]. No contradiction: they are different apps.

**Not verified:** anything that takes a Google account; the policies of the user's organisation; whether an admin's block on unlisted apps
reaches gcloud's sign-in client.
