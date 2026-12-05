import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { GroupPanel } from '@ui/components/dashboard/GroupPanel';
import { onBoard } from './board';
import { session } from './fixtures';

describe('GroupPanel', () => {
  it("is a project group's panel, marked as one, listing its ended sessions to read, resume and delete", () => {
    const o = session({ id: 'o', project: '', group: 'work', title: 'Split it up', exit: 0 });
    const { container } = onBoard(<GroupPanel group="work" ended={[{ session: o, items: [], resumable: true }]} />);
    expect(container.querySelector('h3')!.textContent).toBe('workproject group');
    expect(container.querySelector('h4')!.textContent).toBe('Sessions1');
    expect(screen.getByRole('button', { name: 'Split it up' })).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Resume session' })).toBeTruthy();
  });
});
