// Your authentications, as this form edits them.
import { useMemo, useRef, useState } from 'react';
import type { AuthConfig, Json, JsonObject, SettingSpec } from '../../api/types';
import { AuthFilesContext, type AuthFiles } from './AuthFiles';
import { Card } from './Card';
import { UnderItem } from './fields/ListControl';
import { useForm } from './FormContext';
import { GOOGLE_TYPE } from './google';
import { GoogleEntry } from './GoogleEntry';
import { isObject, type Slot } from './slots';

interface Props {
  auth: AuthConfig;
  /** The entries as they are being edited: name → entry. */
  draft: JsonObject;
  query: string;
}

/** An entry as a form: its name, its type, and the fields of that type. */
function entrySpec(types: AuthConfig['types']): SettingSpec {
  const fields = new Map<string, { of: string[]; requiredIn: number }>();
  for (const [type, { required, optional }] of Object.entries(types))
    for (const f of [...required, ...optional]) {
      const seen = fields.get(f) ?? { of: [], requiredIn: 0 };
      seen.of.push(type);
      if (required.includes(f)) seen.requiredIn++;
      fields.set(f, seen);
    }
  return {
    type: 'object', title: 'name', groupBy: 'type', fields: [
      { key: 'name', label: 'Name', required: true, monospace: true },
      { key: 'type', type: 'enum', label: 'Type', required: true, choices: Object.keys(types) },
      ...[...fields].map(([key, { of, requiredIn }]): SettingSpec => ({
        key, label: key, type: key.endsWith('File') ? 'file' : 'string', monospace: true,
        required: requiredIn === of.length, when: { type: of },
      })),
    ],
  };
}

/** What the section is called, in the sheet and in its nav. */
export const AUTH_TITLE = 'Authentications';

export function AuthCards({ auth, draft, query }: Props) {
  const form = useForm();
  const token = useMemo(() => ({}), []);
  // The entries as a list while they are edited: one just added has no name yet, so no place in the file.
  const rows = useRef<JsonObject[]>(Object.entries(draft).map(([name, e]) => ({ name, ...(isObject(e) ? e : {}) })));
  const entries: Slot = {
    get: () => (rows.current.length ? rows.current : undefined),
    set: v => {
      rows.current = (v as JsonObject[] | undefined) ?? [];
      for (const k of Object.keys(draft)) delete draft[k];
      let twice = false;
      for (const { name, ...e } of rows.current) {
        if (typeof name !== 'string' || !name) continue;
        twice ||= name in draft;
        draft[name] = e as Json;
      }
      form.mark(token, twice);  // two of one name: one would be lost
    },
  };

  const [present, setPresent] = useState(auth.files ?? {});
  const files: AuthFiles = {
    get: (n, f) => present[n]?.[f] ?? null,
    put: (n, f, info) => setPresent(p => {
      const { [f]: _, ...rest } = p[n] ?? {};
      return { ...p, [n]: info ? { ...rest, [f]: info } : rest };
    }),
  };

  const saved = (name: unknown) => (typeof name === 'string' && isObject(auth.config[name]) ? auth.config[name] : undefined);
  const under = (entry: JsonObject) => entry.type === GOOGLE_TYPE && <GoogleEntry entry={entry} saved={saved(entry.name)} />;

  return (
    <AuthFilesContext.Provider value={files}><UnderItem.Provider value={under}>
      <Card query={query} card={{
        key: 'auth', title: AUTH_TITLE,
        description: 'Every identity, key and token a sandbox may use, each under a name; projects and plugins only name one. A saved key, token or client secret is never shown again, and kept while you leave it as it is. A file (a private key, a credentials JSON) is uploaded at once.',
        more: ' ' + Object.keys(draft).join(' ').toLowerCase(),
        fields: [{ spec: { type: 'list', label: 'Entries', items: entrySpec(auth.types) }, slot: entries, name: 'auth' }],
      }} />
    </UnderItem.Provider></AuthFilesContext.Provider>
  );
}
