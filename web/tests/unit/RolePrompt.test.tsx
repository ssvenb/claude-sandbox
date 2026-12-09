import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { RolePrompt } from '@ui/components/dashboard/RolePrompt';

describe('RolePrompt', () => {
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };  // jsdom has no dialogs
  });

  const roles = [{ name: 'coder', label: 'Coder', description: 'Codes, tests first.' }, { name: 'reviewer' }];

  it('lists every role by its label and description, and answers the one clicked (WEB-177)', () => {
    const onPick = vi.fn();
    render(<RolePrompt what="Resolve" roles={roles} onPick={onPick} />);
    expect(screen.getByRole('dialog').hasAttribute('open')).toBe(true);
    expect(screen.getByRole('heading').textContent).toBe('Resolve: as which role?');
    expect(screen.getAllByRole('listitem').map(li => li.textContent)).toEqual(['CoderCodes, tests first.', 'reviewer']);
    expect(onPick).not.toHaveBeenCalled();  // nothing before one is picked
    fireEvent.click(screen.getByRole('button', { name: /Coder/ }));
    expect(onPick).toHaveBeenCalledWith('coder');
  });

  it('answers none on Cancel and on Escape (WEB-178)', () => {
    const onPick = vi.fn();
    render(<RolePrompt what="Resolve" roles={roles} onPick={onPick} />);
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    fireEvent(screen.getByRole('dialog'), new Event('cancel', { cancelable: true }));
    expect(onPick.mock.calls).toEqual([[null], [null]]);
  });
});
