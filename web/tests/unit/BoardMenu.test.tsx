import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { BoardMenu, BoardMenuButton } from '@ui/components/dashboard/BoardMenu';
import { onBoard } from './board';

describe('BoardMenu', () => {
  it("opens the sandbox's settings, putting the menu away first", () => {
    const { actions } = onBoard(<><BoardMenuButton /><BoardMenu /></>);
    const menu = document.getElementById('board-menu')!;
    const hide = vi.fn();
    Object.assign(menu, { hidePopover: hide });  // jsdom has no popovers
    fireEvent.click(screen.getByRole('button', { name: 'Sandbox settings', hidden: true }));
    expect(hide).toHaveBeenCalled();
    expect(actions.configureSandbox).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Menu' }).getAttribute('popovertarget')).toBe('board-menu');
  });

  it('opens the roles, and this machine\'s settings', () => {
    const { actions } = onBoard(<BoardMenu />);
    Object.assign(document.getElementById('board-menu')!, { hidePopover: vi.fn() });
    fireEvent.click(screen.getByRole('button', { name: 'Roles', hidden: true }));
    fireEvent.click(screen.getByRole('button', { name: 'This machine', hidden: true }));
    expect(actions.configureRoles).toHaveBeenCalled();
    expect(actions.configureMachine).toHaveBeenCalled();
  });

  it("holds what the agents add, the server's update and the colour mode", () => {
    onBoard(<BoardMenu />);
    const menu = document.getElementById('board-menu')!;
    expect(menu.getAttribute('popover')).toBe('auto');
    expect(menu.textContent).toContain('Sandbox');
    expect(menu.querySelectorAll('button').length).toBeGreaterThan(2);  // settings, an agent's sign-in, the update, …
  });
});
