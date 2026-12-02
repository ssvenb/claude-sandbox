import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { JsonObject, PluginManifest, ProjectConfig } from '@ui/api/types';
import { SettingsCards } from '@ui/components/settings/SettingsCards';
import { inForm } from './controls';

const plugin = (over: Partial<PluginManifest>): PluginManifest => ({ name: 'p', settings: [], defaultEnabled: false, ...over });
const sections = [{ key: 'general', title: 'General' }, { key: 'agent', title: 'Agent' }, { key: 'agents', title: 'Agents' }];
const declared: ProjectConfig = {
  file: '', exists: true, config: {},
  kernel: { sections, settings: [{ key: 'agent', label: 'Agent', section: 'agent' }, { key: 'memory', label: 'Memory' }] },
  agents: [{ name: 'claude', title: 'Claude Code', section: 'agents', settings: [{ key: 'model', label: 'Model', section: 'agent' }, { key: 'home', label: 'Home' }] }],
  plugins: [
    plugin({ name: 'kvm', title: 'Virtual machines', section: 'Machines', settings: [{ key: 'briefing', label: 'Briefing' }, { key: 'token', label: 'Token', env: 'KVM_TOKEN' }], requiredEnv: ['KVM_TOKEN'] }),
    plugin({ name: 'gh', title: 'GitHub', defaultEnabled: true }),
    plugin({ name: 'claude-only', requiredAgent: 'claude' }),  // no readable name: its own
    // Asks for kvm's Machines section: it gets one of its own of that title.
    plugin({ name: 'grabby', section: 'Machines', settings: [{ key: 'x', label: 'X' }] }),
    // Lives in the sandbox's Agent section: its switch is a field there, and so is its setting.
    plugin({ name: 'hooks', title: 'Hooks', section: 'agent', defaultEnabled: true, settings: [{ key: 'hook', label: 'Hook' }] }),
  ],
};
const cards = (draft: JsonObject) => inForm(() => <SettingsCards declared={declared} draft={draft} query="" />);
const card = (key: string) => document.querySelector(`[data-card=${key}]`)!;
const titles = () => [...document.querySelectorAll('.card > .head b')].map(b => b.textContent);
const labels = (key: string) => [...card(key).querySelectorAll('.fields > .field > .label label')].map(l => l.textContent);
const groups = (key: string) => [...card(key).querySelectorAll('.fields > h5.group')].map(h => h.textContent);

describe('SettingsCards', () => {
  it("is one list of sections, the sandbox's first, then the agents' and plugins' own, by their readable names", () => {
    cards({});
    expect(titles()).toEqual(['General', 'Agent', 'Agents', 'Machines', 'GitHub', 'claude-only', 'Machines']);
    expect(document.querySelectorAll('h4')).toHaveLength(0);
    expect(document.querySelectorAll('.stack')).toHaveLength(1);
  });

  it("puts each setting in the section its owner names: the sandbox's by key, there under the owner's name", () => {
    cards({});
    expect(labels('general')).toEqual(['Repository', 'Group*', 'Memory']);  // the sandbox's, unnamed: General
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
    expect([...document.querySelectorAll('[data-card=agent] h5.group')].map(h => [h.textContent, h.className]))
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

  it("switches a plugin on and off on its section's head, dimmed while off, its switch at its default unset", () => {
    const draft: JsonObject = { plugins: { gh: { enabled: 'false' } } };
    cards(draft);
    expect(card('plugin-gh').className).toContain('off');
    fireEvent.click(screen.getByRole('switch', { name: 'gh enabled' }));
    expect(draft).toEqual({ plugins: { gh: {} } });
    expect(card('plugin-gh').className).not.toContain('off');
    fireEvent.click(screen.getByRole('switch', { name: 'kvm enabled' }));
    expect(draft).toEqual({ plugins: { gh: {}, kvm: { enabled: true } } });
  });

  it("a plugin in the sandbox's section has its switch there, and its settings go while it is off", () => {
    const draft: JsonObject = {};
    cards(draft);
    fireEvent.click(screen.getByRole('switch', { name: 'hooks enabled', hidden: true }));
    expect(draft).toEqual({ plugins: { hooks: { enabled: false } } });
    expect(labels('agent')).toEqual(['Agent', 'Model', 'Enabled']);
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
        { key: 'memory', label: 'Memory', scope: 'project' }] },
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
      expect(labels('general')).toEqual(['Label', 'Description', 'Briefing']);
      expect(labels('group-work')).toEqual(['Tokens', 'Prefix']);
      expect(groups('group-home')).toEqual(['tokens', 'git']);  // each owner's under its name
      expect(card('group-home').textContent).toContain('Minted.');
      expect(screen.queryByRole('switch', { hidden: true })).toBeNull();
      fireEvent.click(card('group-home').querySelector<HTMLButtonElement>('button.add')!);
      fireEvent.change(card('group-work').querySelector<HTMLInputElement>("input[name='groupSettings.work.plugins.git.prefix']")!,
        { target: { value: 'bot' } });
      expect(draft).toEqual({ groupSettings: {  // each group's in the project file's shape, under its name
        home: { plugins: { tokens: { tokens: [''] } } }, work: { plugins: { git: { prefix: 'bot' } } } } });
    });

    it("a project's form names its repo and its group, of those there are, and has every setting but a role's", () => {
      const draft: JsonObject = { group: 'home' };
      at('project', draft);
      expect(labels('general')).toEqual(['Repository', 'Group*', 'Memory']);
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
