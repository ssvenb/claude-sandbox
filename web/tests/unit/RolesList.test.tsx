import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ProjectConfig } from '@ui/api/types';
import { RolesList } from '@ui/components/settings/RolesList';
import { answering } from '@testing/notices';

const roles = (config: ProjectConfig['config']): ProjectConfig => ({ file: '/c/roles.json', exists: true, config, kernel: { sections: [{ key: 'general', title: 'General' }], settings: [] }, agents: [], plugins: [] });

function answer(status: number, body: unknown) {
  return vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify(body), { status }));
}

describe('RolesList', () => {
  afterEach(() => vi.restoreAllMocks());

  it('is the list alone: no file path, no prose', () => {
    const { container } = render(<RolesList roles={roles({ coder: {} })} onEdit={vi.fn()} onClose={vi.fn()} />);
    expect(container.textContent).not.toContain('/c/roles.json');
    expect(container.querySelectorAll('header p, .body > p')).toHaveLength(0);
  });

  it('lists each role by its label alone (its name without one), what it is for behind an ⓘ; a click opens it', () => {
    const onEdit = vi.fn();
    render(<RolesList roles={roles({ coder: { label: 'Coder', description: 'Codes.' }, bare: {} })} onEdit={onEdit} onClose={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Edit role coder' }).textContent).toBe('Coder');
    expect(screen.getByRole('button', { name: 'Edit role bare' }).textContent).toBe('bare');
    const info = screen.getByRole('button', { name: 'About Coder' });
    expect(document.getElementById(info.getAttribute('popovertarget')!)!.textContent).toBe('CoderCodes.');
    expect(screen.queryByRole('button', { name: 'About bare' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Edit role bare' }));
    expect(onEdit).toHaveBeenCalledWith('bare');
  });

  it('adds a role at once, then opens it', async () => {
    const fetch = answer(200, roles({ new: {} }));
    const onEdit = vi.fn();
    render(<RolesList roles={roles({})} onEdit={onEdit} onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole('textbox', { name: "New role's name" }), { target: { value: ' new ' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Add role' })); });
    expect(fetch).toHaveBeenCalledWith('/api/roles/new', expect.objectContaining({ method: 'PUT', body: '{}' }));
    expect(onEdit).toHaveBeenCalledWith('new');
  });

  it('says why a role was not deleted', async () => {
    answer(409, { error: "'coder' is still a role of app" });
    const { asked } = answering(true);
    render(<RolesList roles={roles({ coder: {} })} onEdit={vi.fn()} onClose={vi.fn()} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Delete role coder' })); });
    expect(asked).toEqual(['Delete the role coder?']);
    expect(screen.getByRole('alert').textContent).toBe("'coder' is still a role of app");
    expect(screen.getByRole('button', { name: 'Edit role coder' })).toBeTruthy();
  });

  it('keeps a role you said no to', async () => {
    const fetch = answer(200, roles({}));
    answering(false);
    render(<RolesList roles={roles({ coder: {} })} onEdit={vi.fn()} onClose={vi.fn()} />);
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Delete role coder' })); });
    expect(fetch).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Edit role coder' })).toBeTruthy();
  });

  it('refuses a name it has already', async () => {
    const fetch = answer(200, {});
    render(<RolesList roles={roles({ coder: {} })} onEdit={vi.fn()} onClose={vi.fn()} />);
    fireEvent.change(screen.getByRole('textbox', { name: "New role's name" }), { target: { value: 'coder' } });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Add role' })); });
    expect(fetch).not.toHaveBeenCalled();
    expect(screen.getByRole('alert').textContent).toBe("There is a role 'coder' already");
  });
});
