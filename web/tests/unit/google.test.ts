import { describe, expect, it } from 'vitest';
import type { GoogleState } from '@ui/api/types';
import { changing, checked, granting, names, registering } from '@ui/components/settings/google';

const PROVIDER = 'projects/123/locations/global/workloadIdentityPools/my-pool/providers/my-provider';
const fresh: GoogleState = { issuer: 'https://0123456789abcdef.claude-sandbox.invalid', provider: null, key_sets: [], subjects: {} };
const registered = { ...fresh, provider: PROVIDER };
const words = (text: string) => text.replaceAll(/\\\n\s*/g, '');

describe('the commands at Google', () => {
  it('make a pool of this sandbox alone, and in it the provider with its issuer and its key set, and print its name (AUTH-41)', () => {
    const [project, on, pool, provider, name] = words(registering(fresh, 'keys.json')).split('\n');
    expect(project).toContain('PROJECT=');
    expect(on).toBe('gcloud services enable iam.googleapis.com cloudresourcemanager.googleapis.com iamcredentials.googleapis.com sts.googleapis.com --project "$PROJECT"');
    expect(pool).toBe('gcloud iam workload-identity-pools create claude-sandbox-01234567 --project "$PROJECT" --location global');
    expect(provider).toBe('gcloud iam workload-identity-pools providers create-oidc sandbox --project "$PROJECT" --location global --workload-identity-pool claude-sandbox-01234567 '
      + '--issuer-uri https://0123456789abcdef.claude-sandbox.invalid --attribute-mapping google.subject=assertion.sub --jwk-json-path keys.json');
    expect(name).toBe(`gcloud iam workload-identity-pools providers describe sandbox --project "$PROJECT" --location global --workload-identity-pool claude-sandbox-01234567 --format 'value(name)'`);
    expect(registering(registered, 'keys.json')).toBe(registering(fresh, 'keys.json'));
  });

  it('change the key set of the provider that is registered', () => {
    expect(names(registered)).toEqual({ project: '123', pool: 'my-pool', provider: 'my-provider' });
    expect(words(changing(registered, 'new.json'))).toBe('gcloud iam workload-identity-pools providers update-oidc my-provider --project 123 --location global --workload-identity-pool my-pool --jwk-json-path new.json');
  });

  it("let an entry's subject alone act as its account, in that one's project (AUTH-42)", () => {
    const member = '--role roles/iam.workloadIdentityUser --member "principal://iam.googleapis.com/projects/123/locations/global/workloadIdentityPools/my-pool/subject/cloud"';
    expect(words(granting(registered, 'cloud', { serviceAccount: 'a@p-1.iam.gserviceaccount.com' })))
      .toBe('gcloud iam service-accounts add-iam-policy-binding a@p-1.iam.gserviceaccount.com --project p-1 ' + member);
    expect(words(granting(registered, 'cloud', { serviceAccount: '1@developer.gserviceaccount.com', project: 'q' }))).toContain('--project q ');
    expect(words(granting(registered, 'cloud', { serviceAccount: '1@developer.gserviceaccount.com' }))).not.toContain('--project ');
  });
});

describe('checked', () => {
  it("says that Google gave a token, or at which step it ended with Google's words, or that it did not answer (AUTH-44)", () => {
    expect(checked({ ok: true })).toBe('Google gave an access token for the service account.');
    expect(checked({ ok: false, step: 'exchange', status: 400, said: 'invalid_grant: no' })).toBe('It ended at the exchange of the signed token. Google answered 400: invalid_grant: no');
    expect(checked({ ok: false, step: 'service account', status: null, said: 'timed out' })).toBe("It ended at the service account's token. Google did not answer: timed out");
  });
});
