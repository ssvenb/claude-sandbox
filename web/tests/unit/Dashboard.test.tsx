import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Dashboard from '@ui/pages/Dashboard';
import { fireEvent } from '@testing-library/react';
import { item, project, serve, session, state } from './fixtures';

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
    // The start box: a group ("demo" is in none, so not offered: WEB-154), then one of its projects.
    fireEvent.click(screen.getByRole('button', { name: 'Group' }));
    expect(screen.getAllByRole('option').map(o => o.textContent)).toEqual(['work', 'quiet']);
    expect(screen.getByRole('option', { selected: true }).textContent).toBe('work');
  });

  it("continues on an ended session's branch, from its row or asked by its page (WEB-153)", async () => {
    const done = session({ id: 'd', run_id: 'abcdef', title: 'Done', exit: 0 });
    const server = serve({
      'GET /api/state': state([done], ['demo', 'other']),
      'GET /api/projects/demo': project({ branches: [{ branch: 'claude-code/20261201-abcdef', run_id: 'abcdef' }] }),
      'GET /api/projects/other': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    history.replaceState(null, '', '/?continue=d');
    render(<Dashboard />);
    await vi.waitFor(() => expect(screen.getByRole('button', { name: 'Branch' }).textContent).toBe('claude-code/20261201-abcdef'));
    expect(screen.getByRole('button', { name: 'Project' }).textContent).toBe('demo');
    expect(location.search).toBe('');
    fireEvent.click(screen.getByRole('button', { name: 'Project' }));
    fireEvent.click(screen.getByRole('option', { name: 'other' }));
    fireEvent.click(screen.getByRole('button', { name: /Continue on this branch/ }));
    expect(screen.getByRole('button', { name: 'Branch' }).textContent).toBe('claude-code/20261201-abcdef');
  });

  it("shows a pull request on the row of each run on its head branch, running or ended, and lists it only while none is (WEB-161, WEB-162)", async () => {
    const pr = item({ url: 'https://example.com/pr/7', ref: '#7', title: 'Fix the login', branch: 'fix/login', section: 'Pull requests' });
    const lone = item({ url: 'https://example.com/pr/8', ref: '#8', title: 'Lone', branch: 'lone', section: 'Pull requests' });
    const server = serve({
      'GET /api/state': state([
        session({ id: 'r', run_id: 'aaaaaa', branch: 'fix/login', title: 'Running on it' }),
        session({ id: 'd', run_id: 'bbbbbb', branch: 'fix/login', title: 'Ended on it', exit: 0 }),
      ]),
      'GET /api/projects/demo': project({ lists: [{ title: 'Pull requests', items: [pr, lone] }] }),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const { container } = render(<Dashboard />);
    await vi.waitFor(() => expect(container.querySelectorAll('a[href="https://example.com/pr/7"]').length).toBe(2));
    expect(container.querySelector('.running a[href="https://example.com/pr/7"]')).toBeTruthy();
    expect(container.querySelectorAll('a[href="https://example.com/pr/8"]').length).toBe(1);
  });
});
