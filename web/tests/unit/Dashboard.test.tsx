import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import Dashboard from '@ui/pages/Dashboard';
import { fireEvent } from '@testing-library/react';
import { item, project, REFUSED, refusal, serve, session, state } from './fixtures';
import { shown } from './notices';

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

  it("shows the project groups' runs in a band of their own, and the projects under their project groups' headings (WEB-167, WEB-171, WEB-172, WEB-34)", async () => {
    const { container } = render(<Dashboard />);
    await screen.findByText('Running now');
    expect([...container.querySelectorAll('h2.band')].map(h => h.textContent)).toEqual(['Orchestrators', 'Running now', 'Projects']);
    // Running and ended, under their group's heading; "quiet" has none.
    expect([...container.querySelectorAll('.orchestrators .cluster')].map(c => [c.querySelector('h3')!.textContent, [...c.querySelectorAll('.open')].map(o => o.textContent)]))
      .toEqual([['work', ['Split it up', 'Earlier']]]);
    expect(container.querySelector('.running .badge.parent')!.getAttribute('aria-label')).toBe('Started by orchestrator ffffff');  // its run alone (WEB-322)
    expect([...container.querySelectorAll('.running .group > h3')].map(h => h.textContent)).toEqual(['demo']);
    // The start box: a group ("demo" is in none, so not offered: WEB-154), then one of its projects.
    fireEvent.click(screen.getByRole('button', { name: 'Group' }));
    expect(screen.getAllByRole('option').map(o => o.textContent)).toEqual(['work', 'quiet']);
    expect(screen.getByRole('option', { selected: true }).textContent).toBe('work');
  });

  it("orders the project groups as settings list them, their projects by name, those of none last; no band while no group has a run (WEB-172, WEB-171)", async () => {
    const server = serve({
      'GET /api/state': state([session({ project: 'b', branch: 'main' }), session({ id: 'x', project: 'z', branch: 'main' })],
        ['a', 'b', 'c', 'z'], ['work', 'play'], { a: 'play', b: 'work', c: 'play', z: '' }),
      'GET /api/projects/a': project(), 'GET /api/projects/b': project(), 'GET /api/projects/c': project(), 'GET /api/projects/z': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const { container } = render(<Dashboard />);
    await screen.findByText('Running now');
    expect(container.querySelector('.orchestrators')).toBeNull();
    expect([...container.querySelectorAll('aside.projects h3.cluster, aside.projects .project h3')].map(h => h.textContent)).toEqual(['work', 'b', 'play', 'a', 'c', 'z']);
    expect([...container.querySelectorAll('.running h3')].map(h => h.textContent)).toEqual(['work', 'b', 'z']);
  });

  it("lists a project of no defined project group after the groups' projects with an error naming its group, its running sessions after the groups' too (WEB-173, WEB-174, CFG-19)", async () => {
    const server = serve({
      'GET /api/state': state([session({ project: 'gone', branch: 'main' }), session({ id: 'y', project: 'b', branch: 'main' })],
        ['a', 'b', 'gone', 'none'], ['work', 'play'], { a: 'play', b: 'work', gone: 'old', none: '' }),
      'GET /api/projects/a': project(), 'GET /api/projects/b': project(), 'GET /api/projects/gone': project(), 'GET /api/projects/none': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const { container } = render(<Dashboard />);
    await screen.findByText('Running now');
    expect([...container.querySelectorAll('aside.projects h3.cluster, aside.projects .project h3')].map(h => h.textContent)).toEqual(['work', 'b', 'play', 'a', 'gone', 'none']);
    const errors = [...container.querySelectorAll('aside.projects .project')].map(p => p.querySelector('.problem')?.textContent ?? null);
    expect(errors).toEqual([null, null,
      "Its file's group must name one of the project groups in settings.json (there: work, play); it names 'old'.",
      "Its file's group must name one of the project groups in settings.json (there: work, play); it names none."]);
    expect([...container.querySelectorAll('.running h3')].map(h => h.textContent)).toEqual(['work', 'b', 'gone']);
  });

  it("shows a running session's demo as a tag on its branch's heading beside the pull request, opening the demo, never on its window, nowhere while its branch is not known, and what else it publishes on its window (WEB-229..WEB-231, WEB-32)", async () => {
    const demo = (run: string) => item({ url: `//${run}-5173.{hostport}/`, ref: 'demo', title: 'The demo', port: 5173, run_id: run, demo: true });
    const port = (run: string) => item({ url: `http://{host}:3000/${run}`, ref: ':3000', title: 'Another server', port: 3000, run_id: run });
    const pr = item({ url: 'https://example.com/pr/3', ref: '#3', branch: 'fix/login', status: 'ok' });
    const server = serve({
      'GET /api/state': state([
        session({ id: 'on', run_id: 'aaaaaa', branch: 'fix/login', title: 'On the branch', items: [demo('aaaaaa'), port('aaaaaa')] }),
        session({ id: 'new', run_id: 'bbbbbb', title: 'New branch', items: [demo('bbbbbb'), port('bbbbbb')] }),
      ], ['demo']),
      'GET /api/projects/demo': project({ lists: [{ title: 'Pull requests', items: [pr] }] }),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const opened = { location: { replace: vi.fn(), href: 'about:blank' }, focus: vi.fn(), close: vi.fn(), closed: false, name: '' };
    vi.stubGlobal('open', vi.fn(() => opened));
    const { container } = render(<Dashboard />);
    await screen.findByText('#3');
    const heading = container.querySelector('.running .branch h4')!;
    expect([...heading.querySelectorAll('a.chip')].map(a => a.textContent)).toEqual(['✓#3', 'demo']);
    const tag = heading.querySelectorAll<HTMLAnchorElement>('a.chip')[1]!;
    expect(tag.getAttribute('href')).toBe(`http://aaaaaa-5173.${location.host}/`);  // the chat's demo button's address (WEB-230)
    // Never on a window (WEB-32); what else a session publishes stays on its own, its branch known or not.
    expect([...container.querySelectorAll('.running .window a.badge')].map(a => a.getAttribute('aria-label'))).toEqual(['Server :3000, starting', 'Server :3000, starting']);
    expect(container.querySelector('.running .branch.none')!.textContent).not.toContain('demo');  // branch not known (WEB-231)
    expect([...container.querySelectorAll('.running a.chip.live')].filter(a => a.textContent === 'demo')).toHaveLength(1);
    fireEvent.click(tag, { button: 0 });
    expect(opened.location.replace).toHaveBeenCalledWith(`http://aaaaaa-5173.${location.host}/`);
  });

  it("leaves out the running-now side while only a project group's run is running, letting the projects take the width (WEB-33)", async () => {
    const server = serve({
      'GET /api/state': state([session({ id: 'o', project: '', group: 'work', run_id: 'ffffff' }), session({ id: 'e', exit: 0 })], ['demo'], ['work']),
      'GET /api/projects/demo': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const { container } = render(<Dashboard />);
    await screen.findByText('Orchestrators');
    expect(container.querySelector('.running')).toBeNull();
    expect(container.querySelector('.board')!.className).toBe('board quiet');
    expect([...container.querySelectorAll('h2.band')].map(h => h.textContent)).toEqual(['Orchestrators', 'Projects']);
  });

  it("opens the start box from a project's + with its group and the project picked, starting nothing; a role orchestrating that group gives way (WEB-34)", async () => {
    const server = serve({
      'GET /api/state': { ...state([], ['demo', 'away'], ['work', 'home'], { demo: 'work', away: 'home' }),
        roles: [{ name: 'lead', orchestrates: ['work'] }, { name: 'coder' }] },
      'GET /api/projects/demo': project(), 'GET /api/projects/away': project(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const { container } = render(<Dashboard />);
    await screen.findByRole('button', { name: 'Group' });
    fireEvent.click(screen.getByRole('button', { name: 'Group' }));
    fireEvent.click(screen.getByRole('option', { name: 'home' }));
    const demo = [...container.querySelectorAll('section.project')].find(p => p.querySelector('h3')!.textContent!.startsWith('demo'))!;
    fireEvent.click(demo.querySelector('button[aria-label="New session"]')!);
    expect(screen.getByRole('button', { name: 'Group' }).textContent).toBe('work');
    expect(screen.getByRole('button', { name: 'Role' }).textContent).toBe('coder');  // lead orchestrates work: no project to pick
    expect(container.querySelector('.starter .project')!.textContent).toBe('demo');
    expect(server.calls.filter(([key]) => key === 'POST /api/sessions')).toEqual([]);
  });

  it("opens the start box from a pull request's Start from this branch on a new branch cut from its branch, which the run is started with (WEB-274, GW-40)", async () => {
    const pr = item({ url: 'https://example.com/pr/4', ref: '#4', title: 'By hand', branch: 'fix/by-hand', section: 'Pull requests' });
    const server = serve({
      'GET /api/state': state([], ['demo'], ['work'], { demo: 'work' }),
      'GET /api/projects/demo': project({ run_items: [pr] }),
      'POST /api/sessions': session({ id: 'new1' }),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    vi.stubGlobal('open', vi.fn(() => ({ close: vi.fn(), location: { replace: vi.fn() } })));
    render(<Dashboard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Start from this branch' }));
    expect(screen.getByRole('button', { name: 'Branch' }).textContent).toBe('New branch from fix/by-hand');
    expect(server.calls.filter(([key]) => key === 'POST /api/sessions')).toEqual([]);
    fireEvent.change(screen.getByRole('textbox', { name: 'First message of a new session' }), { target: { value: 'go' } });
    fireEvent.click(screen.getByRole('button', { name: 'Start session' }));
    await vi.waitFor(() => expect(server.calls.filter(([key]) => key === 'POST /api/sessions').map(([, body]) => body))
      .toEqual([{ project: 'demo', kind: 'run', task: 'go', base: 'fix/by-hand' }]));
  });

  it("shows a pull request on the heading of its branch in running now, on the row of each ended run on it, and lists it only while no run is (WEB-161..WEB-163)", async () => {
    const pr = item({ url: 'https://example.com/pr/7', ref: '#7', title: 'Fix the login', branch: 'fix/login', section: 'Pull requests', status: 'fail' });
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
    expect(container.querySelector('.running .branch > h4 a.chip.fail[href="https://example.com/pr/7"]')).toBeTruthy();
    expect(container.querySelector('.running .window a[href="https://example.com/pr/7"]')).toBeNull();
    expect(container.querySelector('ul.ended a[href="https://example.com/pr/7"]')).toBeTruthy();
    expect(container.querySelectorAll('a[href="https://example.com/pr/8"]').length).toBe(1);
  });

  describe("a pull request's Resume (WEB-44, WEB-312..WEB-315)", () => {
    const pr = item({ url: 'https://example.com/pr/9', ref: '#9', title: 'Child work', branch: 'feat/child', section: 'Pull requests', status: 'ok' });
    const runs = [
      { run_id: 'e00001', project: '', group: 'work', branch: 'lead/20261201-e00001', own: true, role: 'lead', parent: '', started: 1, deleted: false },
      { run_id: 'e00002', project: 'demo', group: '', branch: 'feat/child', own: true, role: 'coder', parent: 'e00001', started: 2, deleted: true },
    ];
    const board = (sessions = [] as ReturnType<typeof session>[]) => {
      const server = serve({
        'GET /api/state': { ...state(sessions, ['demo'], ['work'], { demo: 'work' }), runs },
        'GET /api/projects/demo': project({ lists: [{ title: 'Pull requests', items: [pr] }] }),
        'POST /api/sessions': session({ id: 'new1', project: '', group: 'work', run_id: 'e00001' }),
      });
      vi.stubGlobal('fetch', vi.fn(server.fetch));
      const opened = vi.fn((_url?: string, _name?: string) => ({ close: vi.fn(), focus: vi.fn(), location: { replace: vi.fn() } }));
      vi.stubGlobal('open', opened);
      render(<Dashboard />);
      return { server, opened };
    };

    it("resumes the top orchestrator run of the run whose record keeps the pull request's branch, with no Continue on this branch", async () => {
      const { server } = board();
      const resume = await screen.findByRole('button', { name: 'Resume' });
      expect(screen.queryByRole('button', { name: 'Continue on this branch' })).toBeNull();
      fireEvent.click(resume);
      await vi.waitFor(() => expect(server.calls.filter(([key]) => key === 'POST /api/sessions').map(([, body]) => body))
        .toEqual([{ group: 'work', kind: 'resume', run_id: 'e00001', role: 'lead' }]));
    });

    it("opens the chat of the top run's running session instead of starting another", async () => {
      const live = session({ id: 'live1', project: '', group: 'work', run_id: 'e00001' });
      const { server, opened } = board([live]);
      fireEvent.click(await screen.findByRole('button', { name: 'Resume' }));
      await vi.waitFor(() => expect(opened).toHaveBeenCalled());
      expect(String(opened.mock.calls.at(-1)?.[0] ?? '') + String(opened.mock.calls.at(-1)?.[1] ?? '')).toContain('live1');
      expect(server.calls.filter(([key]) => key === 'POST /api/sessions')).toEqual([]);
    });
  });

  describe("an issue's Resolve", () => {
    const issue = (role?: string) => item({ url: 'https://example.com/issues/7', ref: '#7', title: 'Login fails',
      start: { label: 'Resolve', task: 'Resolve GitHub issue #7.', ...(role ? { role } : {}) } });
    const roles = [{ name: 'coder', label: 'Coder', description: 'Codes.', orchestrates: [] }, { name: 'lead', label: 'Lead', orchestrates: ['work'] }];
    const board = (role?: string, them = roles) => {
      const server = serve({
        'GET /api/state': { ...state([], ['demo'], ['work'], { demo: 'work' }), roles: them },
        'GET /api/projects/demo': project({ lists: [{ title: 'Issues', items: [issue(role)] }], repo: 'https://github.com/o/demo' }),
        'POST /api/sessions': session({ id: 'new1' }),
      });
      vi.stubGlobal('fetch', vi.fn(server.fetch));
      vi.stubGlobal('open', vi.fn(() => ({ close: vi.fn(), location: { replace: vi.fn() } })));
      render(<Dashboard />);
      return server;
    };
    const started = (server: ReturnType<typeof serve>) => server.calls.filter(([key]) => key === 'POST /api/sessions').map(([, body]) => body);
    const resolveIt = async () => fireEvent.click(await screen.findByRole('button', { name: 'Resolve' }));

    it('asks which role while none is set, starts nothing on Cancel, and a session on the project as a role picked (WEB-177, WEB-178, WEB-183)', async () => {
      const server = board();
      await resolveIt();
      const prompt = await screen.findByRole('dialog', { name: 'Resolve: as which role?' });
      expect([...prompt.querySelectorAll('li')].map(li => li.textContent)).toEqual(['CoderCodes.', 'Lead']);
      fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
      await vi.waitFor(() => expect(screen.queryByRole('dialog', { name: 'Resolve: as which role?' })).toBeNull());
      expect(started(server)).toEqual([]);
      await resolveIt();
      fireEvent.click(await screen.findByRole('button', { name: /Coder/ }));
      await vi.waitFor(() => expect(started(server)).toEqual([{ project: 'demo', kind: 'run', role: 'coder', task: 'Resolve GitHub issue #7.' }]));
    });

    it("starts the project group's run on the project, told the project and its repo, as a role orchestrating it, set or picked (WEB-176, WEB-181, WEB-182)", async () => {
      const server = board('lead');
      await resolveIt();
      await vi.waitFor(() => expect(started(server)).toEqual([{ group: 'work', project: 'demo', kind: 'run', role: 'lead',
        task: 'This is for the project demo (repo: https://github.com/o/demo): start the sessions on it there.\n\nResolve GitHub issue #7.' }]));
      expect(screen.queryByRole('dialog', { name: 'Resolve: as which role?' })).toBeNull();  // set: not asked
    });

    it('runs as the one role there is without asking (WEB-179)', async () => {
      const server = board(undefined, [roles[0]!]);
      await resolveIt();
      await vi.waitFor(() => expect(started(server)).toEqual([{ project: 'demo', kind: 'run', role: 'coder', task: 'Resolve GitHub issue #7.' }]));
    });

    it('starts nothing on a role there is not, saying so (WEB-180)', async () => {
      const server = board('ghost');
      await resolveIt();
      await vi.waitFor(() => expect(shown()).toEqual([expect.stringMatching(/'ghost'.*General settings/)]));  // in the page (Notices)
      expect(started(server)).toEqual([]);
    });

    it("says why the server refused the start, at the issue, and opens no session (DEV-85)", async () => {
      const server = board('coder');
      server.routes['POST /api/sessions'] = refusal();
      await resolveIt();
      await vi.waitFor(() => expect(shown()).toEqual([REFUSED]));
      expect(started(server)).toHaveLength(1);
      const tab = vi.mocked(open).mock.results[0]!.value as { close: () => void };
      expect(tab.close).toHaveBeenCalled();  // the tab it opened for the session goes again
      expect(screen.getByRole('button', { name: 'Resolve' })).toBeTruthy();  // still there, to start again
    });
  });

  it("says why the server refused to resume an ended session, at that session, which stays to resume later (DEV-85)", async () => {
    const ended = session({ id: 'gone', run_id: 'r1', title: 'Fix the board', exit: 0, resumable: true });
    const server = serve({
      'GET /api/state': state([ended], ['demo']),
      'GET /api/projects/demo': project(),
      'POST /api/sessions': refusal(),
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const tab = { close: vi.fn(), location: { replace: vi.fn() } };
    vi.stubGlobal('open', vi.fn(() => tab));
    render(<Dashboard />);
    fireEvent.click(await screen.findByRole('button', { name: 'Resume session' }));
    await vi.waitFor(() => expect(shown()).toEqual([REFUSED]));
    expect(server.calls.filter(([key]) => key === 'POST /api/sessions').map(([, body]) => body)).toEqual([
      { project: 'demo', kind: 'resume', run_id: 'r1' }]);
    expect(tab.close).toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Resume session' })).toBeTruthy();
  });
});
