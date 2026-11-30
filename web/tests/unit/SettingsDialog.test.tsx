import { act, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsDialog, type OpenSettings } from '@ui/components/settings/SettingsDialog';
import type { ProjectConfig } from '@ui/api/types';

const declared: ProjectConfig = { file: '/c/demo.json', exists: true, config: {}, kernel: { settings: [] }, agents: [], plugins: [] };
const project = (opening: number): OpenSettings => ({ opening, project: '/p/demo', declared });
const sandbox: OpenSettings = { opening: 1, auth: { file: '/c/auth.json', exists: true, config: {}, files: {}, types: {} }, projects: ['demo'] };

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

  it("is the sandbox's own settings without a project", () => {
    render(<SettingsDialog settings={sandbox} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Sandbox settings' })).toBeTruthy();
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

  it("is the list of roles, a role's form, or this machine's settings", () => {
    const onEditRole = vi.fn();
    const roles = { ...declared, file: '/c/roles.json', config: { coder: { label: 'Coder' } } };
    const { rerender } = render(<SettingsDialog settings={{ opening: 1, roles }} onClose={vi.fn()} onSaved={vi.fn()} onEditRole={onEditRole} />);
    expect(screen.getByRole('heading', { name: 'Roles' })).toBeTruthy();
    screen.getByRole('button', { name: 'Edit role coder' }).click();
    expect(onEditRole).toHaveBeenCalledWith('coder');
    rerender(<SettingsDialog settings={{ opening: 2, roles, role: 'coder' }} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'Role coder' })).toBeTruthy();
    expect((screen.getByRole('textbox', { name: 'Label', hidden: true }) as HTMLInputElement).value).toBe('Coder');
    rerender(<SettingsDialog settings={{ opening: 3, machine: { ...declared, file: '/c/settings.json' } }} onClose={vi.fn()} onSaved={vi.fn()} />);
    expect(screen.getByRole('heading', { name: 'This machine' })).toBeTruthy();
  });
});
