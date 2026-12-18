import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { saveAuth, saveGroup, saveMachine } from '@ui/api/sessions';
import { rolesOf, SettingsDialog, type OpenSettings } from '@ui/components/settings/SettingsDialog';
import type { ProjectConfig, RoleInfo } from '@ui/api/types';
import { Notices } from '@ui/components/common/Notices';
import { notify } from '@ui/lib/notices';
import './notices';

const declared: ProjectConfig = { file: '/c/demo.json', exists: true, config: {}, kernel: { sections: [{ key: 'general', title: 'General' }], settings: [] }, agents: [], plugins: [] };
const project = (opening: number): OpenSettings => ({ opening, project: '/p/demo', declared: { ...declared, config: { group: 'work' } }, groups: ['work'] });
const path = () => [...document.querySelectorAll('.path .crumb, .path h2')].map(e => e.textContent);
vi.mock('@ui/api/sessions', async real => ({ ...await real(), saveAuth: vi.fn(async () => ({})), saveMachine: vi.fn(async () => ({})),
  saveGroup: vi.fn(async () => ({})) }));

const machine: ProjectConfig = { ...declared, file: '/c/settings.json', config: { groups: ['work'], plugins: { 'ca-certs': { dir: '/certs' } }, agents: { claude: { homeDir: '/h' } } },
  kernel: { sections: [{ key: 'general', title: 'General' }, { key: 'agents', title: 'Agents' }], settings: [] },
  agents: [{ name: 'claude', title: 'Claude Code', section: 'agents', settings: [{ key: 'homeDir', label: 'Config directory', scope: 'system' }] }],
  plugins: [{ name: 'ca-certs', description: 'Certs', scope: 'system', settings: [{ key: 'dir', label: 'Certificates directory', scope: 'system' }] },
    { name: 'git-workspace', description: 'Git', scope: 'project', settings: [{ key: 'branchPrefix', label: 'Branch prefix', scope: 'group' }, { key: 'baseBranch', label: 'Base branch', scope: 'project' }] }] } as ProjectConfig;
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
    expect(screen.getByRole('heading', { name: 'demo' })).toBeTruthy();
    rerender(<SettingsDialog settings={null} {...props} />);
    expect(dialog.open).toBe(false);
  });

  it("shows the page's questions and messages in itself while it is open: the page under it is inert", () => {
    const props = { onClose: vi.fn(), onSaved: vi.fn() };
    const { rerender, container } = render(<><Notices /><SettingsDialog settings={project(1)} {...props} /></>);
    act(() => notify('boom'));
    expect(container.querySelector('dialog .notices')!.textContent).toBe('boom');
    rerender(<><Notices /><SettingsDialog settings={null} {...props} /></>);
    expect(container.querySelector('dialog .notices')).toBeNull();
    expect(container.querySelector('.notices')!.textContent).toBe('boom');
  });

  it("is the sandbox's own settings without a project: your authentications and this machine's but its agents'", () => {
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(path()).toEqual(['General']);
    expect(container.textContent).not.toContain('/c/auth.json');  // no file paths
    expect(container.textContent).not.toContain('/c/settings.json');
    expect(container.querySelector("[data-card='auth'] .head h3")!.textContent).toBe('Authentications');
    expect(cards(container)).toEqual(['auth', 'plugin-ca-certs', 'server']);  // the projects and the agents are the menu's own
    expect([...container.querySelectorAll('.nav button')].map(b => b.textContent)).toEqual(['Authentications', 'ca-certs', 'Server']);
    expect(screen.getByRole('button', { name: 'Update and restart', hidden: true })).toBeTruthy();  // the server's update: a row of its section
  });

  it("shows the role Resolve runs as on the General sheet: a dropdown of the roles by label, 'Ask each time' while unset (GH-19, WEB-184)", () => {
    const github = { name: 'github', title: 'GitHub', scope: 'group',
      settings: [{ key: 'resolveRole', type: 'role', label: 'Resolve issues as', scope: 'system', placeholder: 'Ask each time' }] };
    const roles = { ...declared, file: '/c/roles.json', config: { coder: { label: 'Coder' }, reviewer: {} } };
    render(<SettingsDialog settings={{ ...sandbox, machine: { ...machine, plugins: [...machine.plugins, github] } as ProjectConfig, roles }}
      onClose={vi.fn()} onSaved={vi.fn()} />);
    const select = screen.getByRole('combobox', { name: 'Resolve issues as', hidden: true }) as HTMLSelectElement;
    expect([...select.options].map(o => o.textContent)).toEqual(['Ask each time', 'Coder', 'reviewer']);
    expect(select.value).toBe('');
  });

  it("is the agents' settings on this machine alone, saved whole", async () => {
    vi.mocked(saveMachine).mockClear();
    const { container } = render(<SettingsDialog settings={{ opening: 1, agents: machine }} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(path()).toEqual(['Agents']);
    expect(cards(container)).toEqual(['agents-claude-code']);  // a section per agent
    expect(screen.getByRole('button', { name: 'Sign in to Claude' })).toBeTruthy();  // Claude's own row, under its settings
    expect((container.querySelector("input[name='agents.claude.homeDir']") as HTMLInputElement).value).toBe('/h');
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(saveMachine).toHaveBeenCalledWith(machine.config);  // the rest of the file kept as it is
  });

  it("is a project group's settings: those of scope group alone, saved to the group", async () => {
    const group = { ...machine, file: '/c/groups/work.json', config: { plugins: { 'git-workspace': { branchPrefix: 'bot' } } } };
    const onSaved = vi.fn();
    const { container } = render(<SettingsDialog settings={{ opening: 1, group: 'work', declared: group }} onClose={vi.fn()} onSaved={onSaved} />);
    expect(path()).toEqual(['Projects', 'work']);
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
    expect(path()).toEqual(['Roles', 'coder']);
    expect((screen.getByRole('textbox', { name: 'Label', hidden: true }) as HTMLInputElement).value).toBe('Coder');
  });

  it("draws a role's group card for the agent the group runs: an effort only where it takes one (WEB-186)", () => {
    const roles = { ...declared, file: '/c/roles.json', config: { coder: {} },
      kernel: { sections: [{ key: 'general', title: 'General' }], settings: [
        { key: 'effort', label: 'Reasoning effort', scope: 'role' as const, type: 'enum' as const, agentTakes: true, choices: ['low', 'high'] }] },
      agents: [{ name: 'claude', settings: [], takes: ['effort'] }, { name: 'copilot', settings: [], takes: [] }] };
    const { container } = render(<SettingsDialog settings={{ opening: 1, roles, role: 'coder', groups: ['work', 'home'], groupAgents: { work: 'claude', home: 'copilot' } }}
      onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(container.querySelector("select[name='groupSettings.work.effort']")).not.toBeNull();
    expect(container.querySelector("select[name='groupSettings.home.effort']")).toBeNull();
  });

  it("heads a sheet with its path, the layers above it leading back to them", () => {
    const back = { onOpenProjects: vi.fn(), onEditGroup: vi.fn(), onOpenRoles: vi.fn() };
    const { rerender } = render(<SettingsDialog settings={project(1)} onClose={vi.fn()} onSaved={vi.fn()} {...back} />);
    expect(path()).toEqual(['Projects', 'work', 'demo']);
    screen.getByRole('button', { name: 'work' }).click();
    expect(back.onEditGroup).toHaveBeenCalledWith('work');
    screen.getByRole('button', { name: 'Projects' }).click();
    expect(back.onOpenProjects).toHaveBeenCalled();
    const roles = { ...declared, config: { coder: {} } };
    rerender(<SettingsDialog settings={{ opening: 2, roles, role: 'coder' }} onClose={vi.fn()} onSaved={vi.fn()} {...back} />);
    screen.getByRole('button', { name: 'Roles' }).click();
    expect(back.onOpenRoles).toHaveBeenCalled();
  });

  it('is the window being read: where it is, a spinner in its middle, and Close', () => {
    const onClose = vi.fn();
    const { container } = render(<SettingsDialog settings={{ opening: 1, loading: [{ label: 'Projects' }, { label: 'demo' }] }} onClose={onClose} onSaved={vi.fn()} />);
    expect(container.querySelector('dialog')!.open).toBe(true);
    expect(path()).toEqual(['Projects', 'demo']);
    expect(screen.getByRole('status').textContent).toBe('Loading');
    screen.getByRole('button', { name: 'Close' }).click();
    expect(onClose).toHaveBeenCalled();
  });
});

describe('rolesOf', () => {
  it('takes the project groups each role orchestrates from the server\'s answer, reading no role setting (WEB-282, ORC-83)', () => {
    const roles = { config: {
      lead: { groupSettings: { work: { orchestrates: true } } },
      plugged: { groupSettings: { work: { plugins: { orchestrator: { enabled: true } } } } },
      coder: {},
    } } as unknown as ProjectConfig;
    expect(rolesOf(roles).roleOrchestrates).toEqual({});
    const info = [{ name: 'lead', orchestrates: ['work', 'home'] }, { name: 'coder', orchestrates: [] }] as RoleInfo[];
    expect(rolesOf(roles, info).roleOrchestrates).toEqual({ lead: ['work', 'home'] });
  });
});
