import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { JsonObject, PluginManifest, ProjectConfig } from '@ui/api/types';
import { SettingsCards } from '@ui/components/settings/SettingsCards';
import { inForm } from './controls';

const plugin = (over: Partial<PluginManifest>): PluginManifest => ({ name: 'p', settings: [], defaultEnabled: false, ...over });
const declared: ProjectConfig = {
  file: '', exists: true, config: {}, migrated: [],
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
    expect([...card('general').querySelectorAll('label')].map(l => l.textContent)).toEqual(['Repository', 'Memory']);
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
});
