import { useState } from 'react';
import type { JsonObject, PluginManifest, ProjectConfig, SettingSpec } from '../../api/types';
import { CardGroup } from './Card';
import type { CardSpec } from './cards';
import { Field, type FieldProps } from './Field';
import { useForm } from './FormContext';
import { isObject, ON, slot, type Holder, type Slot } from './slots';

/** Which file the form edits: this machine's settings, a role's, or a project's (each setting is
 *  made in one of them, as its manifest says). */
export type Scope = 'system' | 'role' | 'project';

interface Props {
  /** What the sandbox, the agents and the plugins declare. */
  declared: ProjectConfig;
  /** The file's scope: only the settings made in it get a control. A project's by default. */
  scope?: Scope;
  /** The roles there are, for a project to name the ones it may be started as. */
  roles?: string[];
  /** The file as it is being edited: the controls write into it. */
  draft: JsonObject;
  /** What the filter holds, in lower case. */
  query: string;
}

/** A card with anything to set: a field, a switch, or a card of its own. */
const used = (c: CardSpec) => !!(c.fields.length || c.right || c.cards?.length);

const object = (v: unknown): JsonObject | undefined => (isObject(v as JsonObject) ? (v as JsonObject) : undefined);

const ROLE_FIELDS: SettingSpec[] = [
  { key: 'label', label: 'Label', description: 'What the page calls it where a session picks its role.' },
  { key: 'description', label: 'Description', description: 'What it is for, shown beside its label.' },
  { key: 'briefing', type: 'text', label: 'Briefing', description: "The text its agent starts with, before the sandbox's own briefing: what it is there to do, and how." },
];

/** The settings as a form: each setting the sandbox, an agent or a plugin declares in `scope` gets
 *  a control of its type, each plugin of the scope a switch; a card with none of them is left out.
 *  Whatever the form has no control for stays as it is. */
export function SettingsCards({ declared, draft, query, scope = 'project', roles = [] }: Props) {
  const mine = (s: SettingSpec) => (s.scope ?? 'project') === scope;
  const form = useForm();
  const [gen, setGen] = useState(0);  // the plugins reset: their controls are drawn anew
  // Where an owner's settings sit: the sandbox's at the top, an agent's or a plugin's in its section.
  const section = (group: 'agents' | 'plugins', name: string): Holder => create => {
    if (create) {
      const all = (draft[group] ??= {}) as JsonObject;
      all[name] ??= {};
    }
    return object(object(draft[group])?.[name]);
  };
  const field = (at: Holder, path: string, spec: SettingSpec, required?: boolean): FieldProps =>
    ({ spec, slot: slot(at, spec.key!), name: path ? `${path}.${spec.key}` : spec.key!, required });
  const top: Holder = () => draft;

  const isAgent = (s: SettingSpec) => s.key === 'agent' || s.key === 'agentVersion';  // the Agents card's own
  const own: FieldProps[] = scope === 'project' ? [
    { spec: { type: 'string', label: 'Repository', description: 'The repo the agent works on: a path on this machine, or a git URL (cloned only in the container). Empty: a new, empty repo in the container.', placeholder: 'https://github.com/owner/repo', monospace: true },
      slot: slot(() => draft, 'repo'), name: 'repo' },
    { spec: { type: 'list', label: 'Roles', description: 'The roles a session of it may be started as, in the order ticked; the first unless another is picked: what its agent may do and who it is. Made in the sandbox\'s Roles.', items: { type: 'enum', choices: roles } },
      slot: slot(() => draft, 'roles'), name: 'roles' },
  ] : scope === 'role' ? ROLE_FIELDS.map(s => field(top, '', s)) : [];
  const sandbox: CardSpec[] = [
    {
      key: 'general', title: 'General', description: declared.kernel.description, fields: [
        ...own, ...declared.kernel.settings.filter(s => !isAgent(s) && mine(s)).map(s => field(top, '', s)),
      ],
    },
    {
      key: 'agents', title: 'Agents', fields: declared.kernel.settings.filter(s => isAgent(s) && mine(s)).map(s => field(top, '', s)),
      cards: declared.agents.map(a => ({
        key: 'agent-' + a.name, title: a.name, description: a.description,
        fields: a.settings.filter(mine).map(s => field(section('agents', a.name), 'agents.' + a.name, s)),
        // Its own plugins: kept in the file whichever agent runs, applied only with this one.
        cardsTitle: 'Plugins', cards: declared.plugins.filter(p => p.requiredAgent === a.name).map(plugin).filter(used),
      })).filter(used),
    },
  ].filter(used);

  function plugin(p: PluginManifest): CardSpec {
    const switched = (p.scope ?? 'project') === scope;  // its switch is in this file
    const sec = section('plugins', p.name);
    const enabled: Slot = {
      get: () => { const e = sec()?.enabled; return e === undefined ? undefined : ON.includes(e); },
      set: v => {
        if (v !== undefined) sec(true)!.enabled = v;
        else if (sec()) delete sec()!.enabled;
      },
    };
    const on = enabled.get() ?? p.defaultEnabled;
    const declaredKeys = new Set(['enabled', ...p.settings.filter(s => s.key).map(s => s.key!)]);
    const kept = Object.keys(sec() ?? {}).filter(k => !declaredKeys.has(k));
    const settings = p.settings.filter(mine);
    return {
      key: 'plugin-' + p.name, title: p.name, description: p.description, off: switched && !on,
      more: ' ' + settings.map(s => [s.label, s.key].join(' ')).join(' ').toLowerCase(),
      right: switched ? <Field spec={{ type: 'boolean', label: 'Enabled', default: p.defaultEnabled }} slot={enabled}
        name={'enabled-' + p.name} ariaLabel={p.name + ' enabled'} head /> : undefined,
      fields: settings.map(spec => field(sec, 'plugins.' + p.name, spec, (p.requiredEnv ?? []).includes(spec.env ?? ''))),
      after: kept.length ? <p className="kept">Also holds {kept.join(', ')}: kept as is (edit it in the JSON view).</p> : undefined,
    };
  }

  // Every plugin back to its defaults: what it declares unset (what the form has no control for stays).
  const resetPlugins = () => {
    for (const p of declared.plugins) {
      const sec = section('plugins', p.name)();
      if (sec) for (const k of [...((p.scope ?? 'project') === scope ? ['enabled'] : []), ...p.settings.filter(mine).map(s => s.key!)]) delete sec[k];
    }
    setGen(g => g + 1);
    form.changed();
  };
  const agentNames = new Set(declared.agents.map(a => a.name));

  return (
    <>
      <CardGroup key={'sandbox' + gen} title="Sandbox" cards={sandbox} query={query} />
      <CardGroup key={'plugins' + gen} title="Plugins" query={query}
        cards={declared.plugins.filter(p => !p.requiredAgent || !agentNames.has(p.requiredAgent)).map(plugin).filter(used)}
        action={<button type="button" className="reset-all" onClick={resetPlugins}>Reset all</button>} />
    </>
  );
}
