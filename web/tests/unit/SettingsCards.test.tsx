import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { JsonObject, PluginManifest, ProjectConfig } from '@ui/api/types';
import { SettingsCards } from '@ui/components/settings/SettingsCards';
import { inForm } from './controls';

const plugin = (over: Partial<PluginManifest>): PluginManifest => ({ name: 'p', settings: [], defaultEnabled: false, ...over });
const declared: ProjectConfig = {
  file: '', exists: true, config: {},
  kernel: { settings: [{ key: 'agent', label: 'Agent' }, { key: 'memory', label: 'Memory' }] },
  agents: [{ name: 'claude', settings: [{ key: 'model', label: 'Model' }] }],
  plugins: [
    plugin({ name: 'kvm', settings: [{ key: 'briefing', label: 'Briefing' }, { key: 'token', label: 'Token', env: 'KVM_TOKEN' }], requiredEnv: ['KVM_TOKEN'] }),
    plugin({ name: 'gh', defaultEnabled: true }),
    plugin({ name: 'claude-only', requiredAgent: 'claude' }),
  ],
};
const cards = (draft: JsonObject) => inForm(() => <SettingsCards declared={declared} draft={draft} query="" />);
const card = (key: string) => document.querySelector(`[data-card=${key}]`)!;

describe('SettingsCards', () => {
  it("puts the sandbox's settings in General, the agent's own with the agents, each agent's plugins under it", () => {
    cards({});
    expect([...card('general').querySelectorAll('label')].map(l => l.textContent)).toEqual(['Repository', 'Roles', 'Memory']);
    expect(card('agents').querySelector('label')!.textContent).toBe('Agent');
    expect(card('agent-claude').querySelector('[data-card=plugin-claude-only]')).toBeTruthy();
    expect(document.querySelectorAll('[data-card=plugin-claude-only]')).toHaveLength(1);
  });

  it("writes the sandbox's settings at the top of the file, an agent's and a plugin's in their sections", () => {
    const draft: JsonObject = {};
    cards(draft);
    fireEvent.change(screen.getByRole('textbox', { name: 'Memory', hidden: true }), { target: { value: '4g' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Model', hidden: true }), { target: { value: 'opus' } });
    fireEvent.change(screen.getByRole('textbox', { name: 'Briefing', hidden: true }), { target: { value: 'b' } });
    expect(draft).toEqual({ memory: '4g', agents: { claude: { model: 'opus' } }, plugins: { kvm: { briefing: 'b' } } });
  });

  it("switches a plugin on and off, dimmed while off, its switch at its default unset", () => {
    const draft: JsonObject = { plugins: { gh: { enabled: 'false' } } };
    cards(draft);
    expect(card('plugin-gh').className).toContain('off');
    fireEvent.click(screen.getByRole('switch', { name: 'gh enabled' }));
    expect(draft).toEqual({ plugins: { gh: {} } });
    expect(card('plugin-gh').className).not.toContain('off');
    fireEvent.click(screen.getByRole('switch', { name: 'kvm enabled' }));
    expect(draft).toEqual({ plugins: { gh: {}, kvm: { enabled: true } } });
  });

  it("marks a setting the plugin needs in the environment as required", () => {
    cards({});
    expect(card('plugin-kvm').querySelectorAll('.req')).toHaveLength(1);
  });

  it('says what a plugin section holds that the form has no control for', () => {
    cards({ plugins: { kvm: { briefing: 'b', legacy: 1 } } });
    expect(card('plugin-kvm').querySelector('.kept')!.textContent).toBe('Also holds legacy: kept as is (edit it in the JSON view).');
  });

  it('puts every plugin back to its defaults, keeping what it does not declare', () => {
    const draft: JsonObject = { plugins: { kvm: { enabled: true, briefing: 'b', legacy: 1 }, gh: { enabled: false } } };
    cards(draft);
    fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
    expect(draft).toEqual({ plugins: { kvm: { legacy: 1 }, gh: {} } });
    expect(screen.getByRole('switch', { name: 'gh enabled' }).getAttribute('aria-checked')).toBe('true');
  });

  describe('in a scope', () => {
    const scoped: ProjectConfig = {
      file: '', exists: true, config: {},
      kernel: { settings: [{ key: 'agent', label: 'Agent', scope: 'role' }, { key: 'memory', label: 'Memory', scope: 'project' }] },
      agents: [{ name: 'claude', settings: [{ key: 'model', label: 'Model', scope: 'role' }, { key: 'mirror', label: 'Mirror', scope: 'system' }] }],
      plugins: [
        plugin({ name: 'tokens', scope: 'role', settings: [{ key: 'access', label: 'Access', scope: 'role' }] }),
        plugin({ name: 'proxy', scope: 'project', settings: [{ key: 'routes', label: 'Routes', scope: 'project' }, { key: 'grants', label: 'Grants', scope: 'role' }] }),
        plugin({ name: 'certs', scope: 'system', settings: [{ key: 'dir', label: 'Dir', scope: 'system' }] }),
      ],
    };
    const labels = (key: string) => [...card(key).querySelectorAll(':scope > .fold > div > .inner > .fields > .field > .label label')].map(l => l.textContent);
    const at = (scope: 'role' | 'project' | 'system', draft: JsonObject = {}) =>
      inForm(() => <SettingsCards declared={scoped} scope={scope} roles={['coder', 'reviewer']} draft={draft} query="" />);

    it("a role's form has its own fields and the settings made in a role; a plugin switched elsewhere has no switch", () => {
      at('role');
      expect(labels('general')).toEqual(['Label', 'Description', 'Briefing']);
      expect(labels('agents')).toEqual(['Agent']);
      expect(labels('agent-claude')).toEqual(['Model']);
      expect(screen.getByRole('switch', { name: 'tokens enabled', hidden: true })).toBeTruthy();
      expect(screen.queryByRole('switch', { name: 'proxy enabled', hidden: true })).toBeNull();
      expect(labels('plugin-proxy')).toEqual(['Grants']);
      expect(card('plugin-certs')).toBeNull();  // nothing of it is a role's
    });

    it("a project's form names its repo and its roles, of those there are", () => {
      const draft: JsonObject = { roles: ['reviewer'] };
      at('project', draft);
      expect(labels('general')).toEqual(['Repository', 'Roles', 'Memory']);
      expect(card('agents')).toBeNull();
      expect(labels('plugin-proxy')).toEqual(['Routes']);
      expect(card('plugin-tokens')).toBeNull();
      const ticks = [...card('general').querySelectorAll<HTMLInputElement>('.chips input')];
      expect(ticks.map(t => [t.name, t.checked])).toEqual([['roles.coder', false], ['roles.reviewer', true]]);
      fireEvent.click(ticks[0]!);
      expect(draft).toEqual({ roles: ['reviewer', 'coder'] });  // in the order ticked: the first is a session's own
    });

    it("this machine's form has only its own", () => {
      at('system');
      expect(card('general')).toBeNull();
      expect(labels('agent-claude')).toEqual(['Mirror']);
      expect(labels('plugin-certs')).toEqual(['Dir']);
      expect(card('plugin-proxy')).toBeNull();
    });

    it("resets only what is made in its file", () => {
      const draft: JsonObject = { plugins: { proxy: { enabled: true, routes: [], grants: [] }, tokens: { enabled: false, access: 'x' } } };
      at('role', draft);
      fireEvent.click(screen.getByRole('button', { name: 'Reset all' }));
      expect(draft).toEqual({ plugins: { proxy: { enabled: true, routes: [] }, tokens: {} } });
    });
  });
});
