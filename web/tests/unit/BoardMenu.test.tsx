import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { BoardMenu, BoardMenuButton } from '@ui/components/dashboard/BoardMenu';
import { onBoard } from './board';

describe('BoardMenu', () => {
  it("opens the general settings, putting the menu away first", () => {
    const { actions } = onBoard(<><BoardMenuButton /><BoardMenu /></>);
    const menu = document.getElementById('board-menu')!;
    const hide = vi.fn();
    Object.assign(menu, { hidePopover: hide });  // jsdom has no popovers
    fireEvent.click(screen.getByRole('button', { name: 'General settings', hidden: true }));
    expect(hide).toHaveBeenCalled();
    expect(actions.configureSandbox).toHaveBeenCalled();
    // The window opens at once and shows its own spinner: the button keeps its icon.
    expect(screen.getByRole('button', { name: 'General settings', hidden: true }).className).toBe('term');
    expect(screen.getByRole('button', { name: 'Menu' }).getAttribute('popovertarget')).toBe('board-menu');
  });

  it('opens the projects, the agents and the roles, each from an entry of its own', () => {
    const { actions } = onBoard(<BoardMenu />);
    Object.assign(document.getElementById('board-menu')!, { hidePopover: vi.fn() });
    const entries = [...document.querySelectorAll('#board-menu button.term')].map(b => b.getAttribute('aria-label'));
    expect(entries).toEqual(['General settings', 'Agents', 'Projects', 'Roles']);  // signing in and updating are in the sheets
    for (const [name, action] of [['Projects', actions.configureProjects], ['Agents', actions.configureAgents], ['Roles', actions.configureRoles]] as const) {
      fireEvent.click(screen.getByRole('button', { name, hidden: true }));
      expect(action).toHaveBeenCalled();
    }
    expect(screen.queryByRole('button', { name: 'This machine', hidden: true })).toBeNull();
  });

  it("holds what the agents keep on the page and the colour mode", () => {
    onBoard(<BoardMenu />);
    const menu = document.getElementById('board-menu')!;
    expect(menu.getAttribute('popover')).toBe('auto');
    expect(menu.textContent).toContain('Sandbox');
    expect(menu.querySelector('.theme')).toBeTruthy();
    expect(document.querySelector('dialog')).toBeTruthy();  // Claude's sign-in, asked for when the server is signed out
  });
});
