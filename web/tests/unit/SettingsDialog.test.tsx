import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { saveAuth, saveGroup, saveMachine } from '@ui/api/sessions';
import { SettingsDialog, type OpenSettings } from '@ui/components/settings/SettingsDialog';
import type { ProjectConfig } from '@ui/api/types';

const declared: ProjectConfig = { file: '/c/demo.json', exists: true, config: {}, kernel: { sections: [{ key: 'general', title: 'General' }], settings: [] }, agents: [], plugins: [] };
const project = (opening: number): OpenSettings => ({ opening, project: '/p/demo', declared, groups: ['work'] });
vi.mock('@ui/api/sessions', async real => ({ ...await real(), saveAuth: vi.fn(async () => ({})), saveMachine: vi.fn(async () => ({})),
  saveGroup: vi.fn(async () => ({})) }));

const machine: ProjectConfig = { ...declared, file: '/c/settings.json', config: { groups: ['work'], plugins: { 'ca-certs': { dir: '/certs' } }, agents: { claude: { homeDir: '/h' } } },
  kernel: { sections: [{ key: 'general', title: 'General' }, { key: 'agents', title: 'Agents' }], settings: [] },
  agents: [{ name: 'claude', title: 'Claude Code', section: 'agents', settings: [{ key: 'homeDir', label: 'Config directory', scope: 'system' }] }],
  plugins: [{ name: 'ca-certs', description: 'Certs', scope: 'system', defaultEnabled: false, settings: [{ key: 'dir', label: 'Certificates directory', scope: 'system' }] },
    { name: 'git-workspace', description: 'Git', scope: 'project', defaultEnabled: true, settings: [{ key: 'branchPrefix', label: 'Branch prefix', scope: 'group' }, { key: 'baseBranch', label: 'Base branch', scope: 'project' }] }] } as ProjectConfig;
const sandbox: OpenSettings = { opening: 1, auth: { file: '/c/auth.json', exists: true, config: { gh: { type: 'pat', token: '***' } }, files: {}, types: {} }, machine };
const cards = (c: Element) => [...c.querySelectorAll('[data-card]')].map(e => e.getAttribute('data-card'));

describe('SettingsDialog', () => {
  beforeEach(() => {
    // jsdom's dialogs neither open nor close.
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) { this.open = true; };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) { this.open = false; };
  });

  it("opens over the page with a project's settings, and closes once there are none", () => {
    const props = { onClose: vi.fn(), onSaved: vi.fn() };
    const { rerender, container } = render(<SettingsDialog settings={project(1)} {...props} />);
    const dialog = container.querySelector('dialog')!;
    expect(dialog.open).toBe(true);
    expect(screen.getByRole('heading', { name: 'demo settings' })).toBeTruthy();
    rerender(<SettingsDialog settings={null} {...props} />);
    expect(dialog.open).toBe(false);
  });

  it("is the sandbox's own settings without a project: your authentications and this machine's but its agents'", () => {
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Sandbox settings' })).toBeTruthy();
    expect(container.textContent).not.toContain('/c/auth.json');  // no file paths
    expect(container.textContent).not.toContain('/c/settings.json');
    expect(container.querySelector("[data-card='auth'] .head b")!.textContent).toBe('Authentication Methods');
    expect(cards(container)).toEqual(['auth', 'plugin-ca-certs']);  // the projects and the agents are the menu's own
  });

  it("is the agents' settings on this machine alone, saved whole", async () => {
    vi.mocked(saveMachine).mockClear();
    const { container } = render(<SettingsDialog settings={{ opening: 1, agents: machine }} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Agents' })).toBeTruthy();
    expect(cards(container)).toEqual(['agents']);
    expect((container.querySelector("input[name='agents.claude.homeDir']") as HTMLInputElement).value).toBe('/h');
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(saveMachine).toHaveBeenCalledWith(machine.config);  // the rest of the file kept as it is
  });

  it("is a project group's settings: those of scope group alone, saved to the group", async () => {
    const group = { ...machine, file: '/c/groups/work.json', config: { plugins: { 'git-workspace': { branchPrefix: 'bot' } } } };
    const onSaved = vi.fn();
    const { container } = render(<SettingsDialog settings={{ opening: 1, group: 'work', declared: group }} onClose={vi.fn()} onSaved={onSaved} />);
    expect(screen.getByRole('heading', { name: 'Group work' })).toBeTruthy();
    expect(cards(container)).toEqual(['plugin-git-workspace']);
    expect([...container.querySelectorAll('.fields label')].map(l => l.textContent)).toEqual(['Branch prefix']);
    expect(container.querySelector('button[role=switch]')).toBeNull();  // switched on or off in a project
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(saveGroup).toHaveBeenCalledWith('work', { plugins: { 'git-workspace': { branchPrefix: 'bot' } } });
    expect(onSaved).toHaveBeenCalled();
  });

  it('is the projects by group, a gear opening a group or a project', () => {
    const onEditGroup = vi.fn(), onEditProject = vi.fn();
    render(<SettingsDialog settings={{ opening: 1, projects: [{ name: 'work', projects: ['demo'] }] }} onClose={vi.fn()} onSaved={vi.fn()}
      onEditGroup={onEditGroup} onEditProject={onEditProject} />);
    expect(screen.getByRole('heading', { name: 'Projects' })).toBeTruthy();
    screen.getByRole('button', { name: 'Settings of group work' }).click();
    expect(onEditGroup).toHaveBeenCalledWith('work');
    screen.getByRole('button', { name: 'Settings of project demo' }).click();
    expect(onEditProject).toHaveBeenCalledWith('demo');
  });

  it('saves both files, each to its own place', async () => {
    const onSaved = vi.fn();
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={onSaved} />);
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(saveMachine).toHaveBeenCalledWith(machine.config);  // its agents' kept as they are
    expect(saveAuth).toHaveBeenCalledWith({ gh: { type: 'pat', token: '***' } });
    expect(onSaved).toHaveBeenCalled();
  });

  it('writes neither file when the JSON lacks one of them', async () => {
    vi.mocked(saveAuth).mockClear();
    vi.mocked(saveMachine).mockClear();
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={vi.fn()} />);
    fireEvent.click(screen.getByRole('button', { name: 'JSON' }));
    fireEvent.change(container.querySelector('textarea')!, { target: { value: '{"machine": {}}' } });
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(screen.getByRole('alert').textContent).toContain('"auth" and "machine"');
    expect(saveAuth).not.toHaveBeenCalled();
    expect(saveMachine).not.toHaveBeenCalled();
  });

  it('starts the form anew from the file on each opening', async () => {
    const props = { onClose: vi.fn(), onSaved: vi.fn() };
    const { rerender, container } = render(<SettingsDialog settings={project(1)} {...props} />);
    const form = container.querySelector('dialog > *');
    await act(async () => rerender(<SettingsDialog settings={project(1)} {...props} />));
    expect(container.querySelector('dialog > *')).toBe(form);  // the same opening: the same form
    await act(async () => rerender(<SettingsDialog settings={project(2)} {...props} />));
    expect(container.querySelector('dialog > *')).not.toBe(form);
  });

  it("is the list of roles, or a role's form", () => {
    const onEditRole = vi.fn();
    const roles = { ...declared, file: '/c/roles.json', config: { coder: { label: 'Coder' } } };
    const { rerender } = render(<SettingsDialog settings={{ opening: 1, roles }} onClose={vi.fn()} onSaved={vi.fn()} onEditRole={onEditRole} />);
    expect(screen.getByRole('heading', { name: 'Roles' })).toBeTruthy();
    screen.getByRole('button', { name: 'Edit role coder' }).click();
    expect(onEditRole).toHaveBeenCalledWith('coder');
    rerender(<SettingsDialog settings={{ opening: 2, roles, role: 'coder' }} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Role coder' })).toBeTruthy();
    expect((screen.getByRole('textbox', { name: 'Label', hidden: true }) as HTMLInputElement).value).toBe('Coder');
  });
});
