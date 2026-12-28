// The sandbox as its own identity at Google (AUTH-37 to AUTH-46): what the General sheet shows of it, and the commands that the user runs there.
import { createContext, useContext } from 'react';
import type { GoogleChecked, GoogleState, JsonObject } from '../../api/types';

/** The type of the authentications that a Google token is minted with, and the field of a credential of their own (AUTH-38). */
export const GOOGLE_TYPE = 'gcp-service-account', CREDENTIAL = 'credentialFile';
/** What Google takes of the sandbox and of its tokens, switched on in the project of the pool. */
const SERVICES = ['iam', 'cloudresourcemanager', 'iamcredentials', 'sts'].map(s => s + '.googleapis.com').join(' ');

/** What the server says of it, and how to have what it says by now. */
export interface Google {
  state: GoogleState;
  set: (state: GoogleState) => void;
}

export const GoogleContext = createContext<Google | null>(null);

export function useGoogle(): Google {
  const google = useContext(GoogleContext);
  if (!google) throw new Error("not inside the General sheet's form");
  return google;
}

/** The pool and the provider: those that are registered, else those the commands make, the pool this sandbox's alone by its issuer. */
export function names({ provider, issuer }: GoogleState): { project: string; pool: string; provider: string } {
  const [, project, pool, name] = /^projects\/(\d+)\/locations\/global\/workloadIdentityPools\/([^/]+)\/providers\/([^/]+)$/.exec(provider ?? '') ?? [];
  return project ? { project, pool: pool!, provider: name! } : { project: '"$PROJECT"', pool: 'claude-sandbox-' + issuer.replace('https://', '').slice(0, 8), provider: 'sandbox' };
}

const command = (...parts: string[]) => parts.join(' \\\n  ');

/** The commands that register the sandbox: the pool and in it the provider, whose name the last prints. `file`: that of the key set, downloaded before. */
export function registering(google: GoogleState, file: string): string {
  const made = names({ ...google, provider: null });
  const at = [`--project ${made.project} --location global`, `--workload-identity-pool ${made.pool}`];
  return [
    'PROJECT=my-sandbox-identity  # a Google project of its own, which is there already',
    command(`gcloud services enable ${SERVICES}`, `--project ${made.project}`),
    command(`gcloud iam workload-identity-pools create ${made.pool}`, at[0]!),
    command(`gcloud iam workload-identity-pools providers create-oidc ${made.provider}`, ...at, `--issuer-uri ${google.issuer}`,
      '--attribute-mapping google.subject=assertion.sub', `--jwk-json-path ${file}`),
    command(`gcloud iam workload-identity-pools providers describe ${made.provider}`, ...at, "--format 'value(name)'"),
  ].join('\n');
}

/** The command that puts a key set in the place of the one there. */
export function changing(google: GoogleState, file: string): string {
  const { project, pool, provider } = names(google);
  return command(`gcloud iam workload-identity-pools providers update-oidc ${provider}`, `--project ${project} --location global`, `--workload-identity-pool ${pool}`, `--jwk-json-path ${file}`);
}

/** The command that lets an entry's subject, and no other, act as its service account (AUTH-42). */
export function granting(google: GoogleState, subject: string, entry: JsonObject): string {
  const { project, pool } = names(google), account = String(entry.serviceAccount ?? '');
  const its = /@([a-z0-9-]+)\.iam\.gserviceaccount\.com$/.exec(account)?.[1] ?? (typeof entry.project === 'string' ? entry.project : '');
  return command(`gcloud iam service-accounts add-iam-policy-binding ${account}`, ...(its ? [`--project ${its}`] : []), '--role roles/iam.workloadIdentityUser',
    `--member "principal://iam.googleapis.com/projects/${project}/locations/global/workloadIdentityPools/${pool}/subject/${subject}"`);
}

const STEPS: Record<string, string> = {
  exchange: 'the exchange of the signed token', credential: "the uploaded credential's own token", 'service account': "the service account's token",
};

/** What came of a check, in words (AUTH-44). */
export function checked({ ok, step, status, said }: GoogleChecked): string {
  if (ok) return 'Google gave an access token for the service account.';
  const where = STEPS[step ?? ''] ?? 'the check';
  return status ? `It ended at ${where}. Google answered ${status}: ${said}` : `It ended at ${where}. Google did not answer: ${said}`;
}
