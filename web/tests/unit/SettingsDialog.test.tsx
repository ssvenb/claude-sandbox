import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { saveAuth, saveMachine } from '@ui/api/sessions';
import { SettingsDialog, type OpenSettings } from '@ui/components/settings/SettingsDialog';
import type { ProjectConfig } from '@ui/api/types';

const declared: ProjectConfig = { file: '/c/demo.json', exists: true, config: {}, kernel: { sections: [{ key: 'general', title: 'General' }], settings: [] }, agents: [], plugins: [] };
const project = (opening: number): OpenSettings => ({ opening, project: '/p/demo', declared, groups: ['work'] });
vi.mock('@ui/api/sessions', async real => ({ ...await real(), saveAuth: vi.fn(async () => ({})), saveMachine: vi.fn(async () => ({})) }));

const machine: ProjectConfig = { ...declared, file: '/c/settings.json', config: { plugins: { 'ca-certs': { dir: '/certs' } } },
  plugins: [{ name: 'ca-certs', description: 'Certs', scope: 'system', defaultEnabled: false, settings: [{ key: 'dir', label: 'Certificates directory', scope: 'system' }] }] } as ProjectConfig;
const sandbox: OpenSettings = { opening: 1, auth: { file: '/c/auth.json', exists: true, config: { gh: { type: 'pat', token: '***' } }, files: {}, types: {} }, machine, groups: [{ name: 'work', projects: ['demo'] }] };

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

  it("is the sandbox's own settings without a project: the projects, your authentications and this machine's", () => {
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Sandbox settings' })).toBeTruthy();
    expect(container.textContent).not.toContain('/c/auth.json');  // no file paths
    expect(container.textContent).not.toContain('/c/settings.json');
    expect(container.querySelector("[data-card='auth'] .head b")!.textContent).toBe('Authentication Methods');
    for (const card of ['projects', 'auth', 'plugin-ca-certs']) expect(container.querySelector(`[data-card='${card}']`)).toBeTruthy();
  });

  it('saves both files, each to its own place', async () => {
    const onSaved = vi.fn();
    const { container } = render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={onSaved} />);
    await act(async () => fireEvent.submit(container.querySelector('form')!));
    expect(saveMachine).toHaveBeenCalledWith({ plugins: { 'ca-certs': { dir: '/certs' } } });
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
