// A role's github-app token, its permissions for the run's repository one by one (TOK-41..TOK-51):
// a row per repository permission with a Read and a Write box (its access's until one is
// ticked), a warning while something the sandbox needs is below read, and the
// allowed and the denied files under contents while it is written (TOK-51, TOK-62). What is listed is what the App's installations
// on the group's repos accepted (the plugin's `suggest`, github-app/permissions.py), and what is saved.
import { useEffect, useState } from 'react';
import { message } from '@ui/api/client';
import { pluginSuggestions } from '@ui/api/sessions';
import type { Json, JsonObject } from '@ui/api/types';
import type { ControlProps } from '@ui/components/settings/Control';
import { Field } from '@ui/components/settings/Field';
import { isObject } from '@ui/components/settings/slots';
import KNOWN from '../github-app/permissions.json';
import './permissions.css';

type Level = 'read' | 'write';
type Map = Record<string, Level>;
interface Offered { permissions?: Record<string, { name: string; lacking: string[] }>; error?: string }

const ACCESS = KNOWN.access as Record<string, Map>;
const NAMES = KNOWN.names as Record<string, string>;
const levels = (spec: ControlProps['spec']) => (spec.choices as Level[] | undefined) ?? ['read', 'write'];

/** The project group a role's setting is made for: its place in the file, groupSettings.<group>.… */
export const groupOf = (name: string) => /^groupSettings\.([^.]+)\./.exec(name)?.[1] ?? '';

/** Whether a setting sits in a group's tokens without a role (hostTokens): its path fields do nothing (TOK-64). */
export const isHostTokens = (name: string) => /(^|\.)hostTokens\./.test(name);

/** What the installations accepted, asked again whenever the token's authentication changes: on a
 *  role's sheet alone (TOK-41..TOK-44). A group's tokens without a role (hostTokens) ask nothing. */
function useOffered(group: string, auth: string): Offered | undefined {
  const [got, setGot] = useState<Offered>();
  useEffect(() => {
    let live = true;
    setGot(undefined);
    if (!group) return () => { live = false; };
    pluginSuggestions<Offered>('token-auth', group, { kind: 'github-app', auth } as Json).then(
      r => live && setGot(r), e => live && setGot({ error: message(e) }));
    return () => { live = false; };
  }, [group, auth]);
  return got;
}

/** A map's value set to `level` for `key`, or unset: Write ticks Read too, unticking Read unticks Write. */
export function tick(map: Map, key: string, level: Level, on: boolean): Map {
  const next = { ...map };
  if (on) next[key] = level === 'write' || next[key] === 'write' ? 'write' : 'read';
  else if (level === 'read') delete next[key];
  else next[key] = 'read';
  return next;
}

/** The names of what the sandbox needs at read at least that `map` leaves below it. */
export const missing = (map: Map) => (KNOWN.needs as string[]).filter(k => !map[k]);

export function PermissionsControl({ spec, slot, name, set, id, parent, sibling }: ControlProps) {
  const entry: JsonObject = parent?.() ?? {};
  const auth = typeof entry.auth === 'string' ? entry.auth : '';
  const access = typeof entry.access === 'string' && entry.access in ACCESS ? entry.access : 'write';
  const saved = isObject(slot.get()) ? (slot.get() as Map) : undefined;
  // Unset: what its access names, shown as such; a box ticked writes the whole map.
  const map: Map = saved ?? ACCESS[access];
  const group = groupOf(name);
  const offered = useOffered(group, auth);
  const keys = [...new Set([...Object.keys(offered?.permissions ?? {}), ...Object.keys(map), 'metadata'])]
    .filter(k => k in NAMES || k in map)
    .sort((a, b) => (NAMES[a] ?? a).localeCompare(NAMES[b] ?? b));
  const lacking = (k: string) => offered?.permissions?.[k]?.lacking ?? [];
  const short = missing(map);
  const paths = (['allowedPaths', 'deniedPaths'] as const).flatMap(key => {
    const found = sibling?.(key);
    return found ? [{ key, ...found }] : [];
  });
  const [lv0, lv1] = levels(spec);
  const withoutRole = isHostTokens(name);

  return (
    <div className="permissions" id={id}>
      {!group && <p className="note">What the App’s installations accepted is listed on a role’s sheet, under its tokens for this group.</p>}
      {group && offered === undefined && <p className="note">Asking GitHub what the App’s installations accepted…</p>}
      {offered?.error && <p className="note problem" role="status">Could not list every permission: {offered.error}. The saved ones are shown.</p>}
      {!!short.length && (
        <p className="note warn" role="status">
          Below read: {short.map(k => NAMES[k] ?? k).join(', ')}. <code>gh</code> and the dashboard’s pull requests and CI need them.
        </p>
      )}
      <table>
        <thead><tr><th scope="col">Permission</th><th scope="col">Read</th><th scope="col">Write</th></tr></thead>
        <tbody>
          {keys.map(k => {
            const fixed = k === 'metadata';
            const gone = lacking(k);
            return [
              <tr key={k} className={gone.length ? 'lacking' : undefined}>
                <th scope="row" title={k}>
                  <span className="name">{NAMES[k] ?? k}</span>
                  {!!gone.length && <span className="gone">Not accepted on {gone.join(', ')}</span>}
                </th>
                {[lv0, lv1].map(level => (
                  <td key={level}>
                    <input type="checkbox" name={`${name}.${k}.${level}`} aria-label={`${NAMES[k] ?? k}: ${level}`}
                      checked={fixed ? level === 'read' : level === 'read' ? !!map[k] : map[k] === 'write'}
                      disabled={fixed}
                      onChange={e => set(tick(map, k, level, e.target.checked))} />
                  </td>
                ))}
              </tr>,
              ...(k === 'contents' && map.contents === 'write' && withoutRole && paths.length ? [
                <tr key="paths-note" className="paths-note">
                  <td colSpan={3}><p className="note">The allowed and denied files have no effect without a role: only a run’s pushes are limited by them.</p></td>
                </tr>,
              ] : []),
              ...(k === 'contents' && map.contents === 'write' ? paths.map(p => (
                <tr key={p.key} className="paths">
                  <td colSpan={3}>
                    <Field spec={p.spec} slot={p.slot} name={name.replace(/permissions$/, p.key)} />
                  </td>
                </tr>
              )) : []),
            ];
          })}
        </tbody>
      </table>
    </div>
  );
}
