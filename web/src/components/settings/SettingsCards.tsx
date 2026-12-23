import { Fragment, type ReactNode } from 'react';
import type { JsonObject, PluginManifest, ProjectConfig, SettingSpec } from '../../api/types';
import { Card } from './Card';
import type { CardField, CardSpec } from './cards';
import { navEntry, Sections, type NavEntry } from './Sections';
import { Field, type FieldProps } from './Field';
import { isObject, ON, slot, type Holder, type Slot } from './slots';

/** Which file the form edits: this machine's settings, a project group's, a role's, or a project's
 *  (each setting is made in one of them, as its manifest says; a role's are made per project group). */
export type Scope = 'system' | 'group' | 'role' | 'project';

interface Props {
  /** What the sandbox, the agents and the plugins declare. */
  declared: ProjectConfig;
  /** The file's scope: only the settings made in it get a control. A project's by default. */
  scope?: Scope;
  /** The project groups there are: one a project is part of, each one a role sets its authentication methods for. */
  groups?: string[];
  /** The agent each project group runs (a role's form: its model and effort are offered only where
   *  the group's agent takes them); a group not named runs the sandbox's default agent. */
  groupAgents?: Record<string, string>;
  /** The file as it is being edited: the controls write into it. */
  draft: JsonObject;
  /** What the filter holds, in lower case. */
  query: string;
  /** Sections of the sheet's own (your authentications, the server): each one's place in the nav
   *  (what the filter finds it by in `search`, lower case) and the section itself, before the
   *  declared ones or (`last`) after them. */
  extras?: Extra[];
  /** Which of its sections the sheet shows, by key (all by default): this machine's settings are
   *  split between the menu's Agents and its General. */
  shows?: (card: string) => boolean;
  /** A section whose rows are headed by their owners' names becomes a section per owner (the
   *  Agents sheet: one per agent), keyed `<section>-<owner's name, in lower case and dashes>`. */
  byOwner?: boolean;
  /** Rows an agent adds under its name, by agent: an action (signing it in). */
  agentRows?: Record<string, CardField[]>;
}

export interface Extra {
  entry: Pick<NavEntry, 'key' | 'title'> & { search?: string };
  node: ReactNode;
  last?: boolean;
}

/** A row that is an action, not a setting: `node` drawn as it is; the filter finds it by its label. */
export const actionRow = (name: string, label: string, node: ReactNode): CardField =>
  ({ name, spec: { label }, slot: { get: () => undefined, set: () => {} }, node });

const object = (v: unknown): JsonObject | undefined => (isObject(v as JsonObject) ? (v as JsonObject) : undefined);

const ROLE_FIELDS: SettingSpec[] = [
  { key: 'label', label: 'Label', description: 'What the page calls it where a session picks its role.' },
  { key: 'description', label: 'Description', description: 'What it is for, shown beside its label.' },
  { key: 'briefing', type: 'text', label: 'Briefing', description: "The text its agent starts with, before the sandbox's own briefing: what it is there to do, and how." },
  { key: 'demo', type: 'boolean', label: 'Demo', default: false,
    description: "Its sessions get a demo: the project's dev server (dev-server's command, with its port set) in a container of its own beside the sandbox, shown on the session's branch. At most one session per branch has one: a second one on that branch is refused while the first runs." },
];

/** A role's triggers (ORC-269, WEB-326): a list of {event, message}, the event names offered `events`
 *  and any other typed in. */
const triggers = (events: string[]): SettingSpec => ({
  key: 'triggers', type: 'list', label: 'Triggers',
  description: 'The messages its sessions are sent when an event comes: each one an event\'s name (a plugin\'s, such as github.pr.ci-passed) and the text sent, in which {name} is the event\'s field of that name ({branch} its branch).',
  items: { type: 'object', title: 'event', fields: [
    { key: 'event', label: 'Event', monospace: true, choices: events, placeholder: 'e.g. github.pr.ci-passed' },
    { key: 'message', type: 'text', label: 'Message' },
  ] },
});

/** A section of the form being filled: a card once it has anything to set. */
interface Section extends CardSpec { owner?: string }

/** The settings as a form, a card per section: first those the sandbox defines (General, Agent,
 *  Agents), then each agent's and plugin's own. A role's form is its own fields and a card per
 *  project group with its settings there (those of scope "role": where its work lands, the sandbox's
 *  own, first; its authentication methods), each agent's and plugin's under its name, a plugin it
 *  switches on per group (the orchestrator) with its switch there (WEB-275); a project group's form is its settings of scope "group" (who works on the repo). An agent or a plugin puts each of its settings in one
 *  of the sandbox's (by its key), there under its readable name, or in one of its own (by its title;
 *  its readable name by default), never in another's. Only the settings made in `scope` get a control, each plugin switched in it a switch.
 *  Whatever the form has no control for stays as it is. */
export function SettingsCards({ declared, draft, query, scope = 'project', groups = [], groupAgents = {}, extras = [], shows = () => true, agentRows = {}, byOwner = false }: Props) {
  const mine = (s: SettingSpec) => (s.scope ?? 'project') === scope;
  const field = (at: Holder, path: string, spec: SettingSpec, required?: boolean): FieldProps =>
    ({ spec, slot: slot(at, spec.key!), name: path ? `${path}.${spec.key}` : spec.key!, required });
  const section = (group: 'agents' | 'plugins', name: string): Holder => create => {
    if (create) {
      const all = (draft[group] ??= {}) as JsonObject;
      all[name] ??= {};
    }
    return object(object(draft[group])?.[name]);
  };

  // The sandbox's sections, then the owners' own as they ask for them.
  const sections: Section[] = declared.kernel.sections.map(s => ({ key: s.key, title: s.title, description: s.description, fields: [] }));
  const core = new Map(sections.map(s => [s.key, s]));
  const own = (owner: string, title: string, description?: string): Section => {
    let found = sections.find(s => s.owner === owner && s.title === title);
    if (!found) sections.push(found = { key: owner + (sections.some(s => s.owner === owner) ? '-' + title : ''), title, description, fields: [], owner });
    return found;
  };
  /** Where an owner puts a setting: a section of the sandbox's, else one of its own. */
  const place = (owner: string, name: string, wanted?: string): Section => core.get(wanted ?? '') ?? own(owner, wanted ?? name);

  const top: Holder = () => draft;
  const general = core.get('general')!;
  if (scope === 'project')
    general.fields.push(
      { spec: { type: 'enum', label: 'Group', description: 'The project group it is part of: a session of it takes the group\'s settings (who works on the repo) and what its role sets for the group (its authentication methods). Groups are made in the menu\'s Projects.', choices: groups },
        slot: slot(top, 'group'), name: 'group', required: true },
    );
  else if (scope === 'role') {
    // Its triggers' event names offered: those every plugin's manifest declares, enabled or not (WEB-326).
    const events = [...new Set(declared.plugins.flatMap(p => Object.values(p.events ?? {}).flat()))].sort();
    general.fields.push(...[...ROLE_FIELDS, triggers(events)].map(s => field(top, '', s)));
    // A card per project group: what the role sets there, each agent's and plugin's under its name.
    const owners = [...declared.agents.map(a => ['agents', a] as const), ...declared.plugins.map(p => ['plugins', p] as const)];
    const fallback = String(declared.kernel.settings.find(k => k.key === 'agent')?.default ?? '');
    // The sandbox's own that only an agent taking it has (its model, its effort): there where the
    // group's agent takes it; the model a dropdown of what the agent's API lists for the group.
    const taken = (g: string, s: SettingSpec) =>
      !s.agentTakes || !!declared.agents.find(a => a.name === (groupAgents[g] ?? fallback))?.takes?.includes(s.key!);
    const forGroup = (g: string, s: SettingSpec): SettingSpec => (s.agentTakes && s.key === 'model' ? { ...s, modelsOf: g } : s);
    for (const g of groups) {
      const at = (kind: 'agents' | 'plugins', name: string): Holder => create => {
        let o: JsonObject | undefined = draft;
        for (const k of ['groupSettings', g, kind, name]) {
          if (create) o = ((o![k] ??= {}) as JsonObject);
          else if (!(o = object(o?.[k]))) return undefined;
        }
        return o;
      };
      // The sandbox's own first (where the work lands), at the part's top level, under no owner's name.
      const part: Holder = create => {
        if (create) ((draft.groupSettings ??= {}) as JsonObject)[g] ??= {};
        return object(object(draft.groupSettings)?.[g]);
      };
      sections.push({ key: 'group-' + g, title: `Group ${g}`, description: `What a session of this role holds, and how it works, in a project of group ${g}.`,
        fields: [...declared.kernel.settings.filter(s => mine(s) && taken(g, s)).map(s => field(part, `groupSettings.${g}`, forGroup(g, s))),
          ...owners.flatMap(([kind, o]) => [
            // A plugin a role switches on per project group (the orchestrator, ORC-03): its switch first (WEB-275).
            ...(kind === 'plugins' && (o as PluginManifest).scope === 'role' && (o as PluginManifest).enabledBy !== 'settings'
              ? [{ spec: { type: 'boolean', key: 'enabled', label: 'Enabled', description: o.description, default: false },
                  slot: slot(at(kind, o.name), 'enabled'), name: `groupSettings.${g}.${kind}.${o.name}.enabled`,
                  ariaLabel: `${o.name} enabled for ${g}`, group: o.title ?? o.name } satisfies CardField] : []),
            ...o.settings.filter(mine).map(s =>
              ({ ...field(at(kind, o.name), `groupSettings.${g}.${kind}.${o.name}`, s), group: o.title ?? o.name }))])] });
    }
    return render();
  }
  /** A setting whose choices the value of another beside it picks (a group's agent profile: its agent's profiles). */
  const picked = (s: SettingSpec): SettingSpec => {
    if (!s.choicesOf) return s;
    const of = draft[s.choicesOf] ?? declared.kernel.settings.find(k => k.key === s.choicesOf)?.default;
    return { ...s, choices: s.choicesBy?.[String(of)] ?? [] };
  };
  for (const s of declared.kernel.settings.filter(mine)) (core.get(s.section ?? '') ?? general).fields.push(field(top, '', picked(s)));

  for (const a of declared.agents) {
    const at = section('agents', a.name), owner = 'agent-' + a.name, title = a.title ?? a.name;
    const home = place(owner, title, a.section);
    if (home.owner === owner) home.description ??= a.description;
    for (const s of a.settings.filter(mine)) {
      const where = place(owner, title, s.section ?? a.section);
      where.fields.push({ ...field(at, 'agents.' + a.name, s), group: where.owner ? undefined : title });
    }
    if (scope === 'system') home.fields.push(...(agentRows[a.name] ?? []).map(r => ({ ...r, group: home.owner ? undefined : title })));
  }

  for (const p of declared.plugins) plugin(p);

  function plugin(p: PluginManifest) {
    const key = 'plugin-' + p.name;
    const sec = section('plugins', p.name);
    // Its switch is in this file; one run by its settings has none (it runs once any of them is set).
    const switched = (p.scope ?? 'project') === scope && p.enabledBy !== 'settings';
    const enabled: Slot = {
      get: () => { const e = sec()?.enabled; return e === undefined ? undefined : ON.includes(e); },
      set: v => {
        if (v !== undefined) sec(true)!.enabled = v;
        else if (sec()) delete sec()!.enabled;
      },
    };
    const off = switched && !enabled.get();  // off until switched on
    const settings = p.settings.filter(mine);
    const declaredKeys = new Set(['enabled', ...p.settings.filter(s => s.key).map(s => s.key!)]);
    const kept = Object.keys(sec() ?? {}).filter(k => !declaredKeys.has(k));
    const title = p.title ?? p.name;
    const home = place(key, title, p.section);
    const ownHome = home.owner === key;
    const toggle = <Field spec={{ type: 'boolean', label: 'Enabled', default: false }} slot={enabled}
      name={'enabled-' + p.name} ariaLabel={p.name + ' enabled'} head />;
    if (ownHome) {
      home.description ??= p.description;
      home.off = off;
      home.more = ' ' + settings.map(s => [s.label, s.key].join(' ')).join(' ').toLowerCase();
      if (switched) home.right = toggle;
      if (kept.length) home.after = <p className="kept">Also holds {kept.join(', ')}: kept as is (edit it in the JSON view).</p>;
    } else if (switched) {
      home.fields.push({ spec: { type: 'boolean', key: 'enabled', label: 'Enabled', description: p.description, default: false },
        slot: enabled, name: 'enabled-' + p.name, ariaLabel: p.name + ' enabled', group: title });
    }
    for (const s of settings) {
      const at = place(key, title, s.section ?? p.section);
      // Switched off, its settings in others' sections stay, greyed out (its own section greys all of its).
      at.fields.push({ ...field(sec, 'plugins.' + p.name, s, (p.requiredEnv ?? []).includes(s.env ?? '')), group: at.owner ? undefined : title,
        disabled: off && at.owner !== key });
    }
  }

  return render();

  function render() {
    const used = (c: CardSpec) => !!(c.fields.length || c.right) && shows(c.key);
    const split = (c: CardSpec): CardSpec[] => {
      const owners = [...new Set(c.fields.map(f => f.group))];
      if (!byOwner || owners.includes(undefined)) return [c];
      return owners.map(o => ({ ...c, key: `${c.key}-${o!.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`, title: o!,
        fields: c.fields.filter(f => f.group === o).map(f => ({ ...f, group: undefined })) }));
    };
    const shownSections = sections.filter(used).flatMap(split);
    const extra = (e: Extra): NavEntry => ({ ...e.entry, found: (e.entry.title.toLowerCase() + ' ' + (e.entry.search ?? '')).includes(query) });
    // The sandbox's own General card leads, before the extras (this machine's defaultRole, WEB-309).
    const lead = shownSections.filter(c => c.key === 'general'), rest = shownSections.filter(c => c.key !== 'general');
    const entries = [...lead.map(c => navEntry(c, query)), ...extras.filter(e => !e.last).map(extra), ...rest.map(c => navEntry(c, query)), ...extras.filter(e => e.last).map(extra)];
    return (
      <Sections entries={entries} query={query}>
        {lead.map(card => <Card key={card.key} card={card} query={query} />)}
        {extras.filter(e => !e.last).map(e => <Fragment key={e.entry.key}>{e.node}</Fragment>)}
        {rest.map(card => <Card key={card.key} card={card} query={query} />)}
        {extras.filter(e => e.last).map(e => <Fragment key={e.entry.key}>{e.node}</Fragment>)}
      </Sections>
    );
  }
}
