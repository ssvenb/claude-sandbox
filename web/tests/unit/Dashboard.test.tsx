import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Dashboard from '@ui/pages/Dashboard';
import { project, serve, session, state } from './fixtures';

describe('Dashboard', () => {
  beforeEach(() => {
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };  // jsdom has no dialogs
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
    const orchestrator = session({ id: 'o', project: '', group: 'work', run_id: 'ffffff', title: 'Split it up' });
    const ended = session({ id: 'e', project: '', group: 'work', run_id: 'eeeeee', title: 'Earlier', exit: 0 });
    const child = session({ id: 'c', run_id: 'cccccc', parent: 'ffffff', title: 'Fix the login' });
    const server = serve({
      'GET /api/state': state([orchestrator, ended, child], ['demo'], ['work', 'quiet']),
      'GET /api/projects/demo': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
  });
  afterEach(() => vi.unstubAllGlobals());

  it("lists a project group's running orchestrators before the projects, and its ended ones in a panel after theirs", async () => {
    const { container } = render(<Dashboard />);
    await screen.findByText('Running now');
    expect([...container.querySelectorAll('.running .group > h3')].map(h => h.textContent)).toEqual(['work · project group', 'demo']);
    expect(container.querySelector('.running .parent')!.getAttribute('title')).toBe('Started by orchestrator ffffff (Split it up)');
    // A panel for each project, then one for each project group with ended sessions ("quiet" has none).
    expect([...container.querySelectorAll('aside .project h3')].map(h => h.textContent)).toEqual(['demo', 'workproject group']);
    expect(screen.getByRole('button', { name: 'Earlier' })).toBeTruthy();
    expect([...container.querySelectorAll('optgroup option')].map(o => o.textContent)).toEqual(['work', 'quiet']);
  });
});
