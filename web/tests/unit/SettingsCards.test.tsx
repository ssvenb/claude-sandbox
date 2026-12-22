import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import type { JsonObject, PluginManifest, ProjectConfig } from '@ui/api/types';
import { Card } from '@ui/components/settings/Card';
import { actionRow, SettingsCards } from '@ui/components/settings/SettingsCards';
import { inForm } from './controls';
import { serve } from './fixtures';

const plugin = (over: Partial<PluginManifest>): PluginManifest => ({ name: 'p', settings: [], ...over });
const sections = [{ key: 'general', title: 'General' }, { key: 'agent', title: 'Agent' }, { key: 'agents', title: 'Agents' }];
const declared: ProjectConfig = {
  file: '', exists: true, config: {},
  kernel: { sections, settings: [{ key: 'agent', label: 'Agent', section: 'agent' }, { key: 'memory', label: 'Memory' }] },
  agents: [{ name: 'claude', title: 'Claude Code', section: 'agents', settings: [{ key: 'model', label: 'Model', section: 'agent' }, { key: 'home', label: 'Home' }] }],
  plugins: [
    plugin({ name: 'kvm', title: 'Virtual machines', section: 'Machines', settings: [{ key: 'briefing', label: 'Briefing' }, { key: 'token', label: 'Token', env: 'KVM_TOKEN' }], requiredEnv: ['KVM_TOKEN'] }),
    plugin({ name: 'gh', title: 'GitHub' }),
    plugin({ name: 'claude-only', requiredAgent: 'claude' }),  // no readable name: its own
    // Asks for kvm's Machines section: it gets one of its own of that title.
    plugin({ name: 'grabby', section: 'Machines', settings: [{ key: 'x', label: 'X' }] }),
    // Lives in the sandbox's Agent section: its switch is a field there, and so is its setting.
    plugin({ name: 'hooks', title: 'Hooks', section: 'agent', settings: [{ key: 'hook', label: 'Hook' }] }),
  ],
};
const cards = (draft: JsonObject) => inForm(() => <SettingsCards declared={declared} draft={draft} query="" />);
const card = (key: string) => document.querySelector(`[data-card=${key}]`)!;
const titles = () => [...document.querySelectorAll('.card > .head h3')].map(b => b.textContent);
const nav = () => [...document.querySelectorAll<HTMLElement>('.nav button')];
const labels = (key: string) => [...card(key).querySelectorAll('.fields > .field > .label label')].map(l => l.textContent);
const groups = (key: string) => [...card(key).querySelectorAll('.fields > h4.group')].map(h => h.textContent);

describe('SettingsCards', () => {
  it("is one list of sections, the sandbox's first, then the agents' and plugins' own, by their readable names", () => {
    cards({});
    expect(titles()).toEqual(['General', 'Agent', 'Agents', 'Machines', 'GitHub', 'claude-only', 'Machines']);
    expect(nav().map(b => b.textContent)).toEqual(['General', 'Agent', 'Agents', 'Machines', 'GitHub', 'claude-only', 'Machines']);  // each in the nav, by its name alone
    expect(document.querySelector('.nav .lamp, .nav .state')).toBeNull();
  });

  it('shows the section picked in its nav, the first to begin with; the others stay in the form', () => {
    cards({});
    const shown = () => [...document.querySelectorAll('.card:not(.hidden)')].map(c => c.getAttribute('data-card'));
    expect(shown()).toEqual(['general']);
    expect(nav()[0]!.getAttribute('aria-current')).toBe('true');
    fireEvent.click(document.querySelector("[data-nav='plugin-kvm']")!);
    expect(shown()).toEqual(['plugin-kvm']);
    expect(document.querySelector("[data-nav='plugin-kvm']")!.getAttribute('aria-current')).toBe('true');
    expect(card('general')).toBeTruthy();  // what was typed there is kept
  });

  it('names a plugin switched off in the nav like any other', () => {
    cards({ plugins: { kvm: { enabled: true }, gh: { enabled: false } } });
    expect(document.querySelector("[data-nav='plugin-gh']")!.className).toBe('');
    expect(document.querySelector("[data-nav='plugin-gh']")!.textContent).toBe('GitHub');
  });

  it('shows every section the filter found something in, the nav keeping those', () => {
    inForm(() => <SettingsCards declared={declared} draft={{}} query="briefing" />);
    expect([...document.querySelectorAll('.card:not(.hidden)')].map(c => c.getAttribute('data-card'))).toEqual(['plugin-kvm']);
    expect(nav().map(b => b.dataset.nav)).toEqual(['plugin-kvm']);
  });

  it('has no nav for a single section, and says so when the filter finds nothing', () => {
    const one = { ...declared, agents: [], plugins: [], kernel: { sections, settings: [{ key: 'memory', label: 'Memory' }] } };
    inForm(() => <SettingsCards declared={one} draft={{}} query="" />);
    expect(document.querySelector('.nav')).toBeNull();
    inForm(() => <SettingsCards declared={declared} draft={{}} query="zzz" />);
    expect(screen.getByText('No setting matches the filter.')).toBeTruthy();
  });

  it("puts each setting in the section its owner names: the sandbox's by key, there under the owner's name", () => {
    cards({});
    expect(labels('general')).toEqual(['Group*', 'Memory']);  // the sandbox's, unnamed: General (the repo is a plugin's)
    expect(labels('agent')).toEqual(['Agent', 'Model', 'Enabled', 'Hook']);
    expect(groups('agent')).toEqual(['Claude Code', 'Hooks']);  // the sandbox's own: no heading
    expect(labels('agents')).toEqual(['Home']);
    expect(groups('agents')).toEqual(['Claude Code']);
  });

  it("never puts a setting in another owner's section", () => {
    cards({});
    expect(labels('plugin-kvm')).toEqual(['Briefing', 'Token*']);  // * required
    expect(labels('plugin-grabby')).toEqual(['X']);  // its own card, though titled alike
  });

  it("finds an agent's settings by its name, its heading going with those the filter leaves out", () => {
    inForm(() => <SettingsCards declared={declared} draft={{}} query="claude code" />);
    expect(card('agents').className).not.toContain('hidden');
    inForm(() => <SettingsCards declared={declared} draft={{}} query="hook" />);
    expect([...document.querySelectorAll('[data-card=agent] h4.group')].map(h => [h.textContent, h.className]))
      .toContainEqual(['Claude Code', 'group hidden']);
  });

  it("writes the sandbox's settings at the top of the file, an agent's and a plugin's in their sections", () => {
    const draft: JsonObject = {};
    cards(draft);
    fireEvent.change(screen.getByRole('textbox', { name: 'Memory', hidden: true }), { target: { value: '4g' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Model', hidden: true }), { target: { value: 'opus' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Briefing', hidden: true }), { target: { value: 'b' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Hook', hidden: true }), { target: { value: 'h' } });
    expect(draft).toEqual({ memory: '4g', agents: { claude: { model: 'opus' } }, plugins: { kvm: { briefing: 'b' }, hooks: { hook: 'h' } } });
  });

  it("switches a plugin on and off on its section's head: off until switched on, switched off again unset", () => {
    const draft: JsonObject = {};
    cards(draft);
    expect(card('plugin-gh').className).toContain('off');  // every plugin is off until a file switches it on
    fireEvent.click(screen.getByRole('switch', { name: 'gh enabled' }));
    expect(draft).toEqual({ plugins: { gh: { enabled: true } } });
    expect(card('plugin-gh').className).not.toContain('off');
    fireEvent.click(screen.getByRole('switch', { name: 'gh enabled' }));
    expect(draft).toEqual({ plugins: { gh: {} } });
    expect(card('plugin-gh').className).toContain('off');
  });

  it("reads a plugin's switch as written in the file", () => {
    cards({ plugins: { gh: { enabled: 'true' }, kvm: { enabled: 0 } } });
    expect(card('plugin-gh').className).not.toContain('off');
    expect(card('plugin-kvm').className).toContain('off');
  });

  it("a plugin in the sandbox's section has its switch there, and its settings stay, greyed out, while it is off", () => {
    const draft: JsonObject = {};
    cards(draft);
    expect(labels('agent')).toEqual(['Agent', 'Model', 'Enabled', 'Hook']);
    const disabled = [...card('agent').querySelectorAll('.field.disabled label')].map(l => l.textContent);
    expect(disabled).toEqual(['Hook']);  // its switch still takes a click
    expect(screen.getByRole('textbox', { name: 'Hook', hidden: true }).closest('.control')!.hasAttribute('inert')).toBe(true);
    fireEvent.click(screen.getByRole('switch', { name: 'hooks enabled', hidden: true }));
    expect(draft).toEqual({ plugins: { hooks: { enabled: true } } });
    expect(card('agent').querySelectorAll('.field.disabled')).toHaveLength(0);
  });

  it("shows every setting of a plugin switched off in its own section, greyed out", () => {
    cards({});
    expect(card('plugin-kvm').className).toContain('off');  // off by default
    expect(labels('plugin-kvm')).toEqual(['Briefing', 'Token*']);
    expect(card('plugin-kvm').querySelectorAll('.fields > .field.disabled')).toHaveLength(2);
    fireEvent.click(screen.getByRole('switch', { name: 'kvm enabled', hidden: true }));
    expect(card('plugin-kvm').querySelectorAll('.field.disabled')).toHaveLength(0);
  });

  it("has no switch for a plugin its settings run, and no section where it has none of them to set", () => {
    const by = { ...declared, plugins: [
      plugin({ name: 'proxy', title: 'Proxy', enabledBy: 'settings', settings: [{ key: 'routes', label: 'Routes', type: 'list' }] }),
      plugin({ name: 'tokens', title: 'Tokens', enabledBy: 'settings', settings: [{ key: 'tokens', label: 'Tokens', scope: 'role' }] }),
    ] };
    inForm(() => <SettingsCards declared={by} draft={{}} query="" />);
    expect(screen.queryByRole('switch', { name: 'proxy enabled', hidden: true })).toBeNull();
    expect(card('plugin-proxy').className).toBe('card hidden');  // shown when picked; never off: nothing to grey
    expect(labels('plugin-proxy')).toEqual(['Routes']);
    expect(card('plugin-tokens')).toBeNull();  // a role's settings alone: not in a project's form
    expect(nav().map(b => b.dataset.nav)).not.toContain('plugin-tokens');
  });

  it("marks a setting the plugin needs in the environment as required", () => {
    cards({});
    expect(card('plugin-kvm').querySelectorAll('.req')).toHaveLength(1);
  });

  it('says what a plugin section holds that the form has no control for', () => {
    cards({ plugins: { kvm: { briefing: 'b', legacy: 1 } } });
    expect(card('plugin-kvm').querySelector('.kept')!.textContent).toBe('Also holds legacy: kept as is (edit it in the JSON view).');
  });

  describe('in a scope', () => {
    const scoped: ProjectConfig = {
      file: '', exists: true, config: {},
      kernel: { sections, settings: [{ key: 'agent', label: 'Agent', scope: 'project', section: 'agent', type: 'enum', choices: ['claude', 'copilot'], default: 'claude' },
        { key: 'memory', label: 'Memory', scope: 'project' }, { key: 'target', label: 'Target', scope: 'role' }] },
      agents: [
        { name: 'claude', title: 'Claude Code', section: 'agents', settings: [{ key: 'model', label: 'Model', scope: 'project', section: 'agent' }, { key: 'mirror', label: 'Mirror', scope: 'system' }] },
        { name: 'copilot', title: 'GitHub Copilot', section: 'agents', settings: [{ key: 'tone', label: 'Tone', scope: 'project', section: 'agent' }, { key: 'dir', label: 'Copilot dir', scope: 'system' }] },
      ],
      plugins: [
        plugin({ name: 'tokens', scope: 'project', settings: [{ key: 'tokens', label: 'Tokens', description: 'Minted.', scope: 'role', type: 'list', items: { type: 'string' } }] }),
        plugin({ name: 'proxy', scope: 'project', settings: [{ key: 'routes', label: 'Routes', scope: 'project' }] }),
        plugin({ name: 'git', scope: 'project', settings: [{ key: 'prefix', label: 'Prefix', scope: 'role' }, { key: 'base', label: 'Base', scope: 'project' }] }),
        plugin({ name: 'certs', scope: 'system', settings: [{ key: 'dir', label: 'Dir', scope: 'system' }] }),
        plugin({ name: 'status', scope: 'project', requiredAgent: 'claude', settings: [{ key: 'hook', label: 'Webhook', scope: 'project' }] }),
      ],
    };
    const at = (scope: 'role' | 'project' | 'system', draft: JsonObject = {}) =>
      inForm(() => <SettingsCards declared={scoped} scope={scope} groups={['work', 'home']} draft={draft} query="" />);

    it("a role's form has its own fields and a card per project group with its settings there; nothing else", () => {
      const draft: JsonObject = {};
      at('role', draft);
      expect(titles()).toEqual(['General', 'Group work', 'Group home']);
      expect(labels('general')).toEqual(['Label', 'Description', 'Briefing', 'Demo', 'Triggers']);
      expect(labels('group-work')).toEqual(['Target', 'Tokens', 'Prefix']);  // the sandbox's own first
      expect(groups('group-home')).toEqual(['tokens', 'git']);  // each owner's under its name; the sandbox's under none
      expect(card('group-home').textContent).toContain('Minted.');
      // No plugin switched in a role: its one switch is its own, whether its sessions get a demo.
      expect(screen.getAllByRole('switch', { hidden: true }).map(s => s.getAttribute('name'))).toEqual(['demo']);
      fireEvent.click(card('group-home').querySelector<HTMLButtonElement>('button.add')!);
      fireEvent.change(card('group-work').querySelector<HTMLInputElement>("input[name='groupSettings.work.plugins.git.prefix']")!,
        { target: { value: 'bot' } });
      fireEvent.change(card('group-work').querySelector<HTMLInputElement>("input[name='groupSettings.work.target']")!,
        { target: { value: 'develop' } });
      expect(draft).toEqual({ groupSettings: {  // each group's in the project file's shape, under its name
        home: { plugins: { tokens: { tokens: [''] } } }, work: { target: 'develop', plugins: { git: { prefix: 'bot' } } } } });
    });

    it("a role's group card has a switch for each plugin a role switches on per group, saved under the group (WEB-275)", () => {
      const lead = { ...scoped, plugins: [...scoped.plugins,
        plugin({ name: 'orchestrator', title: 'Orchestrator', scope: 'role', settings: [{ key: 'maxSessions', label: 'Sessions at once', scope: 'role', type: 'integer' }] })] };
      const draft: JsonObject = { groupSettings: { work: { plugins: { orchestrator: { enabled: true } } } } };
      inForm(() => <SettingsCards declared={lead} scope="role" groups={['work', 'home']} draft={draft} query="" />);
      const sw = (g: string) => card('group-' + g).querySelector<HTMLButtonElement>(`button[name='groupSettings.${g}.plugins.orchestrator.enabled']`)!;
      expect([sw('work').getAttribute('aria-checked'), sw('home').getAttribute('aria-checked')]).toEqual(['true', 'false']);
      expect(labels('group-home')).toContain('Sessions at once');
      fireEvent.click(sw('home'));
      fireEvent.click(sw('work'));
      expect(draft).toEqual({ groupSettings: { work: { plugins: { orchestrator: {} } }, home: { plugins: { orchestrator: { enabled: true } } } } });  // off, its default: unset
    });

    it("a role's form switches its sessions' demo, off until switched on, unset again when switched off (WEB-74, DEV-74)", () => {
      const draft: JsonObject = {};
      at('role', draft);
      const demo = () => card('general').querySelector<HTMLButtonElement>("button[name='demo']")!;
      expect(demo().getAttribute('aria-checked')).toBe('false');
      fireEvent.click(demo());
      expect(draft).toEqual({ demo: true });
      expect(demo().getAttribute('aria-checked')).toBe('true');
      fireEvent.click(demo());
      expect(draft).toEqual({});
    });

    it("a role's form lists its triggers, adds, changes and removes one, offering every plugin's event names (WEB-74, WEB-326)", () => {
      const eventful = { ...scoped, plugins: [...scoped.plugins,
        plugin({ name: 'forge', events: { pulls: ['forge.pr.merged', 'forge.pr.opened'] } }),
        plugin({ name: 'ci', scope: 'system', events: { runs: ['ci.passed', 'forge.pr.merged'] } })] };
      const draft: JsonObject = { triggers: [{ event: 'ci.passed', message: 'Green.' }] };
      inForm(() => <SettingsCards declared={eventful} scope="role" groups={['work']} draft={draft} query="" />);
      const field = (n: string) => card('general').querySelector<HTMLInputElement>(`[name='triggers.${n}']`)!;
      expect([field('0.event').value, field('0.message').value]).toEqual(['ci.passed', 'Green.']);
      // Every plugin's, enabled or not, once each.
      expect([...field('0.event').list!.options].map(o => o.value)).toEqual(['ci.passed', 'forge.pr.merged', 'forge.pr.opened']);
      fireEvent.click(card('general').querySelector<HTMLButtonElement>('.entries > button.add')!);
      fireEvent.change(field('1.event'), { target: { value: 'my.own' } });  // a name no plugin declares
      fireEvent.change(field('1.message'), { target: { value: 'Mine.' } });
      expect(draft.triggers).toEqual([{ event: 'ci.passed', message: 'Green.' }, { event: 'my.own', message: 'Mine.' }]);
      fireEvent.click(screen.getByRole('button', { name: 'Remove ci.passed' }));
      expect(draft.triggers).toEqual([{ event: 'my.own', message: 'Mine.' }]);
    });

    it("a role's group card offers the model and the effort only where the group's agent takes them (WEB-186, WEB-187, SET-64)", () => {
      const taking: ProjectConfig = {
        ...scoped,
        kernel: { sections, settings: [...scoped.kernel.settings,
          { key: 'model', label: 'Model', scope: 'role', type: 'string', agentTakes: true },
          { key: 'effort', label: 'Reasoning effort', scope: 'role', type: 'enum', agentTakes: true, choices: ['low', 'medium', 'high', 'xhigh', 'max'], default: 'medium' }] },
        agents: [{ ...scoped.agents[0]!, takes: ['model', 'effort'] }, { ...scoped.agents[1]!, takes: [] }, { name: 'deepseek', settings: [], takes: ['model'] }],
      };
      vi.stubGlobal('fetch', vi.fn(serve({}).fetch));
      const draft: JsonObject = { groupSettings: { work: { effort: 'high' } } };
      inForm(() => <SettingsCards declared={taking} scope="role" groups={['work', 'home', 'ds']} groupAgents={{ home: 'copilot', ds: 'deepseek' }} draft={draft} query="" />);
      expect(labels('group-work')).toEqual(['Target', 'Model', 'Reasoning effort', 'Tokens', 'Prefix']);  // claude, the default agent: both
      expect(labels('group-home')).toEqual(['Target', 'Tokens', 'Prefix']);  // copilot: neither
      expect(labels('group-ds')).toEqual(['Target', 'Model', 'Tokens', 'Prefix']);  // deepseek: a model
      const effort = card('group-work').querySelector<HTMLSelectElement>("select[name='groupSettings.work.effort']")!;
      expect([...effort.options].map(o => o.value)).toEqual(['low', 'medium', 'high', 'xhigh', 'max']);
      expect(effort.value).toBe('high');
      fireEvent.change(effort, { target: { value: 'max' } });
      expect(draft).toEqual({ groupSettings: { work: { effort: 'max' } } });
      expect(card('group-ds').querySelector("select[name='groupSettings.ds.model']")).not.toBeNull();  // the agent's list, not a field to type in
      vi.unstubAllGlobals();
    });

    it("a project's form names its group, of those there are, and has every setting but a role's", () => {
      const draft: JsonObject = { group: 'home' };
      at('project', draft);
      expect(labels('general')).toEqual(['Group*', 'Memory']);  // not Target: a role's
      const group = document.querySelector<HTMLSelectElement>('select[name=group]')!;
      expect(group.value).toBe('home');
      expect([...group.options].map(o => o.value)).toContain('work');
      fireEvent.change(group, { target: { value: 'work' } });
      expect(draft).toEqual({ group: 'work' });
      expect(labels('agent')).toEqual(['Agent', 'Model', 'Tone']);  // which agent runs, and how: the project's
      expect(labels('plugin-proxy')).toEqual(['Routes']);
      expect(labels('plugin-git')).toEqual(['Base']);  // its prefix is a role's
      expect(card('plugin-status')).toBeTruthy();
      expect(card('plugin-tokens').querySelector('.fields .field')).toBeNull();  // its switch only: its tokens are a role's
    });

    it("a group's agent profile is a choice of its agent's profiles, the agent's default while it is unset (WEB-158)", () => {
      const withProfiles: ProjectConfig = { ...declared, kernel: { sections, settings: [
        { key: 'agent', label: 'Agent', type: 'enum', choices: ['claude', 'copilot'], default: 'claude', section: 'agent', scope: 'group' },
        { key: 'agentProfile', label: 'Agent profile', type: 'enum', section: 'agent', scope: 'group', choicesOf: 'agent',
          choices: ['a', 'b', 'c'], choicesBy: { claude: ['a', 'b'], copilot: ['c'] } }] }, agents: [], plugins: [] };
      const draft: JsonObject = {};
      inForm(() => <SettingsCards declared={withProfiles} scope="group" draft={draft} query="" />);
      const options = () => [...document.querySelector<HTMLSelectElement>('select[name=agentProfile]')!.options].map(o => o.value);
      expect(options()).toEqual(['', 'a', 'b']);
      fireEvent.change(document.querySelector<HTMLSelectElement>('select[name=agent]')!, { target: { value: 'copilot' } });
      expect(options()).toEqual(['', 'c']);
      fireEvent.change(document.querySelector<HTMLSelectElement>('select[name=agentProfile]')!, { target: { value: 'c' } });
      expect(draft).toEqual({ agent: 'copilot', agentProfile: 'c' });
    });

    it("splits a section by owner into one each, an agent's own rows (an action) under its settings", () => {
      const rows = { claude: [actionRow('agents.claude.row-0', 'Sign in', <button type="button">Sign in</button>)] };
      inForm(() => <SettingsCards declared={scoped} scope="system" draft={{}} query="" shows={c => c === 'agents'} agentRows={rows} byOwner />);
      expect(titles()).toEqual(['Claude Code', 'GitHub Copilot']);
      expect(nav().map(b => b.dataset.nav)).toEqual(['agents-claude-code', 'agents-github-copilot']);
      expect(labels('agents-claude-code')).toEqual(['Mirror']);
      expect(card('agents-claude-code').querySelector('.field.action button')!.textContent).toBe('Sign in');
      expect(card('agents-github-copilot').querySelector('.field.action')).toBeNull();
      expect(card('agents-claude-code').querySelector('h4.group')).toBeNull();  // its name is the section's
    });

    it("gives the sheet's own sections their place in the nav, before the declared ones or after", () => {
      const extra = (key: string, last?: boolean) => ({ entry: { key, title: key, search: 'coder' }, last,
        node: <Card query="" card={{ key, title: key, fields: [] }} /> });
      inForm(() => <SettingsCards declared={scoped} scope="system" draft={{}} query="" shows={c => c !== 'agents'} extras={[extra('auth'), extra('server', true)]} />);
      expect(nav().map(b => b.dataset.nav)).toEqual(['auth', 'plugin-certs', 'server']);
      expect([...document.querySelectorAll('.card:not(.hidden)')].map(c => c.getAttribute('data-card'))).toEqual(['auth']);
    });

    it("leads with the sandbox's General card, before the sheet's own sections, where it has a setting there (WEB-309)", () => {
      const extra = (key: string, last?: boolean) => ({ entry: { key, title: key }, last,
        node: <Card query="" card={{ key, title: key, fields: [] }} /> });
      const withRole = { ...scoped, kernel: { ...scoped.kernel, settings: [...scoped.kernel.settings,
        { key: 'defaultRole', label: 'Start sessions as', scope: 'system' as const, section: 'general', type: 'role' as const }] } };
      inForm(() => <SettingsCards declared={withRole} scope="system" draft={{}} query="" shows={c => c !== 'agents'} extras={[extra('auth'), extra('server', true)]} />);
      expect(nav().map(b => b.dataset.nav)).toEqual(['general', 'auth', 'plugin-certs', 'server']);
      expect([...document.querySelectorAll('.card:not(.hidden)')].map(c => c.getAttribute('data-card'))).toEqual(['general']);
      expect(document.querySelector('select[name=defaultRole]')).not.toBeNull();
    });

    it("this machine's form has only its own, every agent's in one Agents block under its name", () => {
      at('system');
      expect(card('general')).toBeNull();  // its project groups are made in the sandbox's Projects card
      expect(labels('agents')).toEqual(['Mirror', 'Copilot dir']);
      expect(groups('agents')).toEqual(['Claude Code', 'GitHub Copilot']);
      expect(card('agent-claude')).toBeNull();
      expect(labels('plugin-certs')).toEqual(['Dir']);
      expect(card('plugin-proxy')).toBeNull();
    });
  });
});
