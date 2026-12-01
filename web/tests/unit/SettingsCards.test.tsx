import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { JsonObject, PluginManifest, ProjectConfig } from '@ui/api/types';
import { SettingsCards } from '@ui/components/settings/SettingsCards';
import { inForm } from './controls';

const plugin = (over: Partial<PluginManifest>): PluginManifest => ({ name: 'p', settings: [], defaultEnabled: false, ...over });
const sections = [{ key: 'general', title: 'General' }, { key: 'agent', title: 'Agent' }];
const declared: ProjectConfig = {
  file: '', exists: true, config: {},
  kernel: { sections, settings: [{ key: 'agent', label: 'Agent', section: 'agent' }, { key: 'memory', label: 'Memory' }] },
  agents: [{ name: 'claude', section: 'Claude Code', settings: [{ key: 'model', label: 'Model', section: 'agent' }, { key: 'home', label: 'Home' }] }],
  plugins: [
    plugin({ name: 'kvm', settings: [{ key: 'briefing', label: 'Briefing' }, { key: 'token', label: 'Token', env: 'KVM_TOKEN' }], requiredEnv: ['KVM_TOKEN'] }),
    plugin({ name: 'gh', defaultEnabled: true }),
    plugin({ name: 'claude-only', requiredAgent: 'claude' }),
    // Asks for the Claude Code section, which is claude's: it gets one of its own of that title.
    plugin({ name: 'grabby', section: 'Claude Code', settings: [{ key: 'x', label: 'X' }] }),
    // Lives in the sandbox's Agent section: its switch is a field there, and so is its setting.
    plugin({ name: 'hooks', section: 'agent', defaultEnabled: true, settings: [{ key: 'hook', label: 'Hook' }] }),
  ],
};
const cards = (draft: JsonObject) => inForm(() => <SettingsCards declared={declared} draft={draft} query="" />);
const card = (key: string) => document.querySelector(`[data-card=${key}]`)!;
const titles = () => [...document.querySelectorAll('.card > .head b')].map(b => b.textContent);
const labels = (key: string) => [...card(key).querySelectorAll('.fields > .field > .label label')].map(l => l.textContent);

describe('SettingsCards', () => {
  it("is one list of sections, the sandbox's first, then the agents' and plugins' own, without group headings", () => {
    cards({});
    expect(titles()).toEqual(['General', 'Agent', 'Claude Code', 'kvm', 'gh', 'claude-only', 'Claude Code']);
    expect(document.querySelectorAll('h4, h5')).toHaveLength(0);
    expect(document.querySelectorAll('.stack')).toHaveLength(1);
  });

  it("puts each setting in the section its owner names: the sandbox's by key, else the owner's own", () => {
    cards({});
    expect(labels('general')).toEqual(['Repository', 'Roles', 'Memory']);  // the sandbox's, unnamed: General
    expect(labels('agent')).toEqual(['Agent', 'Model', 'hooks', 'Hook']);
    expect(labels('agent-claude')).toEqual(['Home']);
    expect(card('agent-claude').querySelector('.head b')!.textContent).toBe('Claude Code');
  });

  it("never puts a setting in another owner's section", () => {
    cards({});
    expect(labels('agent-claude')).toEqual(['Home']);
    expect(labels('plugin-grabby')).toEqual(['X']);  // its own card, though titled alike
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
    fireEvent.click(screen.getByRole('switch', { name: 'hooks', hidden: true }));
    expect(draft).toEqual({ plugins: { hooks: { enabled: false } } });
    expect(labels('agent')).toEqual(['Agent', 'Model', 'hooks']);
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
      kernel: { sections, settings: [{ key: 'agent', label: 'Agent', scope: 'role', section: 'agent', type: 'enum', choices: ['claude', 'copilot'], default: 'claude' },
        { key: 'memory', label: 'Memory', scope: 'project' }] },
      agents: [
        { name: 'claude', settings: [{ key: 'model', label: 'Model', scope: 'role', section: 'agent' }, { key: 'mirror', label: 'Mirror', scope: 'system' }] },
        { name: 'copilot', settings: [{ key: 'tone', label: 'Tone', scope: 'role', section: 'agent' }, { key: 'dir', label: 'Copilot dir', scope: 'system' }] },
      ],
      plugins: [
        plugin({ name: 'tokens', scope: 'role', settings: [{ key: 'access', label: 'Access', scope: 'role' }] }),
        plugin({ name: 'proxy', scope: 'project', settings: [{ key: 'routes', label: 'Routes', scope: 'project' }, { key: 'grants', label: 'Grants', scope: 'role' }] }),
        plugin({ name: 'certs', scope: 'system', settings: [{ key: 'dir', label: 'Dir', scope: 'system' }] }),
        plugin({ name: 'status', scope: 'role', requiredAgent: 'claude', settings: [{ key: 'hook', label: 'Webhook', scope: 'role' }] }),
      ],
    };
    const at = (scope: 'role' | 'project' | 'system', draft: JsonObject = {}) =>
      inForm(() => <SettingsCards declared={scoped} scope={scope} roles={['coder', 'reviewer']} draft={draft} query="" />);

    it("a role's form has its own fields and the settings made in a role; a plugin switched elsewhere has no switch", () => {
      at('role');
      expect(labels('general')).toEqual(['Label', 'Description', 'Briefing']);
      expect(labels('agent')).toEqual(['Agent', 'Model']);
      expect(screen.getByRole('switch', { name: 'tokens enabled', hidden: true })).toBeTruthy();
      expect(screen.queryByRole('switch', { name: 'proxy enabled', hidden: true })).toBeNull();
      expect(labels('plugin-proxy')).toEqual(['Grants']);
      expect(card('plugin-certs')).toBeNull();  // nothing of it is a role's
    });

    it("a role's form shows only what the agent it runs has: its settings, and the plugins of that agent", () => {
      const draft: JsonObject = {};
      at('role', draft);
      expect(labels('agent')).toEqual(['Agent', 'Model']);
      expect(card('plugin-status')).toBeTruthy();
      fireEvent.change(screen.getByRole('combobox', { name: 'Agent', hidden: true }), { target: { value: 'copilot' } });
      expect(draft.agent).toBe('copilot');
      expect(labels('agent')).toEqual(['Agent', 'Tone']);
      expect(card('plugin-status')).toBeNull();
    });

    it("a project's form names its repo and its roles, of those there are", () => {
      const draft: JsonObject = { roles: ['reviewer'] };
      at('project', draft);
      expect(labels('general')).toEqual(['Repository', 'Roles', 'Memory']);
      expect(card('agent')).toBeNull();
      expect(labels('plugin-proxy')).toEqual(['Routes']);
      expect(card('plugin-tokens')).toBeNull();
      const ticks = [...card('general').querySelectorAll<HTMLInputElement>('.chips input')];
      expect(ticks.map(t => [t.name, t.checked])).toEqual([['roles.coder', false], ['roles.reviewer', true]]);
      fireEvent.click(ticks[0]!);
      expect(draft).toEqual({ roles: ['reviewer', 'coder'] });  // in the order ticked: the first is a session's own
    });

    it("this machine's form has only its own, every agent's", () => {
      at('system');
      expect(card('general')).toBeNull();
      expect(labels('agent-claude')).toEqual(['Mirror']);
      expect(labels('agent-copilot')).toEqual(['Copilot dir']);
      expect(labels('plugin-certs')).toEqual(['Dir']);
      expect(card('plugin-proxy')).toBeNull();
    });
  });
});
