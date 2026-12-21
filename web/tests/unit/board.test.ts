import { describe, expect, it } from 'vitest';
import { branchesIn, endedFor, endedIn, holder, isLive, listedIn, onBranch, runningFor, runGroups, rowItems, runningIn, runsFor } from '@ui/lib/board';
import { item, project, session, state } from './fixtures';

describe('board', () => {
  it("finds the run's live session to hold its items, else its latest", () => {
    const first = session({ id: 'a', exit: 0 }), second = session({ id: 'b', exit: 0 }), live = session({ id: 'c' });
    expect(holder(state([first, live, second]), 'demo', '0a1b2c')).toBe(live);
    expect(holder(state([first, second]), 'demo', '0a1b2c')).toBe(second);
    expect(holder(state([first]), 'other', '0a1b2c')).toBeUndefined();
  });

  it('says whether any session of a run is running, in any project', () => {
    expect(isLive(state([session({ project: 'other' })]), '0a1b2c')).toBe(true);
    expect(isLive(state([session({ exit: 1 })]), '0a1b2c')).toBe(false);
    expect(isLive(state([session({ run_id: 'ffff' })]), '0a1b2c')).toBe(false);
  });

  it("puts on the holder's row what plugins put on its run's session and what a running one publishes, but never its demo (WEB-32)", () => {
    const preview = item({ url: 'preview', run_id: '0a1b2c' }), other = item({ url: 'other', run_id: 'ffff' });
    const demo = item({ url: 'demo', ref: 'demo', port: 5173, demo: true });
    const port = item({ url: 'port', ref: ':3000', port: 3000 });  // another plugin's live item: stays on its window
    const old = session({ id: 'a', exit: 0 }), live = session({ id: 'b', items: [demo, port] });
    const plugins = { demo: project({ session_items: [preview, other] }) };
    const s = state([old, live]);
    expect(rowItems(s, plugins, live).map(i => i.url)).toEqual(['preview', 'port']);
    expect(rowItems(s, plugins, old)).toEqual([]);
    expect(rowItems(s, {}, live).map(i => i.url)).toEqual(['port']);
  });

  it("puts a pull request on the row of every ended run whose record keeps its head branch, once per run, and no item a plugin names a run for (WEB-161, PLG-67)", () => {
    const pr = item({ url: 'pr', branch: 'claude-code/20261201-0a1b2c' });
    const named = item({ url: 'named', run_id: '0a1b2c' });  // a pull request naming a run: no tie any more
    const theirs = item({ url: 'theirs', branch: 'fix/login' }), other = item({ url: 'other', branch: 'elsewhere' });
    const plugins = { demo: project({ lists: [{ title: 'Pull requests', items: [pr, named, theirs, other] }] }) };
    const own = session({ id: 'own', branch: 'claude-code/20261201-0a1b2c', exit: 0 });
    const onIt = session({ id: 'on', run_id: 'beef01', branch: 'claude-code/20261201-0a1b2c', exit: 0 });
    const older = session({ id: 'older', run_id: 'beef02', branch: 'fix/login', exit: 0, started: 1 });
    const latest = session({ id: 'latest', run_id: 'beef02', branch: 'fix/login', exit: 0, started: 2 });
    const s = state([own, onIt, older, latest]);
    expect(rowItems(s, plugins, own).map(i => i.url)).toEqual(['pr']);
    expect(rowItems(s, plugins, onIt).map(i => i.url)).toEqual(['pr']);
    expect(rowItems(s, plugins, latest).map(i => i.url)).toEqual(['theirs']);
    expect(rowItems(s, plugins, older)).toEqual([]);
    // No listed run on its branch: in the project's list (WEB-162).
    expect(listedIn(s, 'demo', plugins.demo)).toEqual([{ title: 'Pull requests', items: [named, other] }]);
    expect(listedIn(state([]), 'demo', plugins.demo)).toEqual([{ title: 'Pull requests', items: [pr, named, theirs, other] }]);
  });

  it("puts a pull request listed for runs only on the row of the run whose branch it is on (WEB-161)", () => {
    const pr = item({ url: 'pr', branch: 'fix/login', section: 'Pull requests' });
    const plugins = { demo: project({ run_items: [pr] }) };
    const onIt = session({ id: 'b', run_id: 'bbbbbb', branch: 'fix/login', exit: 0 });
    const s = state([onIt]);
    expect(rowItems(s, plugins, onIt).map(i => i.url)).toEqual(['pr']);
    expect(listedIn(s, 'demo', plugins.demo)).toEqual([]);
  });

  it("leaves a running run's pull requests on its branch off its row, for the branch's heading, and off the project's list (WEB-161, WEB-163)", () => {
    const pr = item({ url: 'pr', branch: 'fix/login' }), theirs = item({ url: 'theirs', branch: 'fix/login' });
    const preview = item({ url: 'preview', run_id: '0a1b2c' }), port = item({ url: 'port' });
    const plugins = { demo: project({ lists: [{ title: 'Pull requests', items: [pr, theirs] }], session_items: [preview] }) };
    const live = session({ branch: 'fix/login', items: [port] });
    const s = state([live]);
    expect(rowItems(s, plugins, live).map(i => i.url)).toEqual(['preview', 'port']);
    expect(onBranch(plugins.demo, 'fix/login').map(i => i.url)).toEqual(['pr', 'theirs']);
    expect(listedIn(s, 'demo', plugins.demo)).toEqual([]);
    // Its branch not known yet: nothing on a branch is its; its demo nowhere (WEB-231).
    const unknown = session({ items: [port, item({ url: 'demo', demo: true, port: 5173 })] });
    expect(rowItems(state([unknown]), plugins, unknown).map(i => i.url)).toEqual(['preview', 'port']);
  });

  it("puts a running session's demo on its branch's heading, after the pull requests, and nowhere while its branch is not known (WEB-229..WEB-231)", () => {
    const pr = item({ url: 'pr', branch: 'fix/login', ref: '#3' });
    const demo = (run: string) => item({ url: `http://{host}:4917${run}/`, ref: 'demo', port: 5173, run_id: run, demo: true });
    const port = item({ url: 'port', ref: 'demo', port: 3000 });  // named like one, but not marked: not the demo
    const plugins = { demo: project({ lists: [{ title: 'Pull requests', items: [pr] }] }) };
    const s = state([
      session({ id: 'on', run_id: 'bbbbbb', branch: 'fix/login', items: [demo('bbbbbb'), port], started: 3 }),
      session({ id: 'own', run_id: 'aaaaaa', branch: 'claude-code/20261209-aaaaaa', items: [demo('aaaaaa')], started: 2 }),  // its record's branch
      session({ id: 'new', run_id: 'cccccc', items: [demo('cccccc')], started: 1 }),  // no branch known
    ]);
    const shown = branchesIn(s, plugins, 'demo');
    expect(shown.map(b => [b.branch, b.items.map(i => i.ref)])).toEqual([
      ['fix/login', ['#3', 'demo']], ['claude-code/20261209-aaaaaa', ['demo']], ['', []]]);
    expect(shown[0]!.items[1]!.url).toBe(`http://${location.hostname}:4917bbbbbb/`);  // where the chat's demo button opens (WEB-230)
    for (const x of s.sessions) expect(rowItems(s, plugins, x).filter(i => i.demo)).toEqual([]);  // never on a window
    expect(rowItems(s, plugins, s.sessions[0]!).map(i => i.url)).toEqual(['port']);  // what else it publishes: on its window
  });

  it("lists a project's running sessions by branch, the latest started on first, waiting on you first within, no known branch last (WEB-164..WEB-166)", () => {
    const pr = item({ url: 'pr', branch: 'b', status: 'ok' });
    const plugins = { demo: project({ lists: [{ title: 'Pull requests', items: [pr, pr] }] }) };
    const s = state([
      session({ id: 'nowhere', run_id: null, started: 9 }),
      session({ id: 'a-old', run_id: '1', branch: 'a', started: 1 }),
      session({ id: 'b-idle', run_id: '2', branch: 'b', started: 3, status: 'idle' }),
      session({ id: 'b-ask', run_id: '3', branch: 'b', started: 2, status: 'question' }),
      session({ id: 'a-new', run_id: '4', branch: 'a', started: 4 }),
      session({ id: 'ended', run_id: '5', branch: 'c', started: 8, exit: 0 }),
    ]);
    expect(branchesIn(s, plugins, 'demo').map(b => [b.branch, b.sessions.map(x => x.id), b.items.map(i => i.url)])).toEqual([
      ['a', ['a-new', 'a-old'], []],
      ['b', ['b-ask', 'b-idle'], ['pr']],
      ['', ['nowhere'], []],
    ]);
  });

  it("lists a project group's runs once each, the running ones first, then the ended ones the latest first (WEB-169)", () => {
    const g = { project: '', group: 'work' };
    const s = state([
      session({ ...g, id: 'old', run_id: 'r1', exit: 0, started: 1 }),
      session({ ...g, id: 'r1-latest', run_id: 'r1', exit: 0, started: 2 }),
      session({ ...g, id: 'r2-ended', run_id: 'r2', exit: 0, started: 3 }),
      session({ ...g, id: 'r2-live', run_id: 'r2', started: 4, status: 'idle' }),
      session({ ...g, id: 'r3-ask', run_id: 'r3', started: 5, status: 'question' }),
      session({ ...g, id: 'r4', run_id: 'r4', exit: 1, started: 6 }),
      session({ id: 'project', run_id: 'r5', exit: 0 }),
    ]);
    expect(runsFor(s, 'work').map(x => x.id)).toEqual(['r3-ask', 'r2-live', 'r4', 'r1-latest']);
  });

  it("shows the runs of a project group settings.json does not define too, after the defined ones, by name (WEB-167)", () => {
    const run = (group: string, id: string) => session({ project: '', group, id, run_id: id });
    const s = state([run('old', 'o1'), run('work', 'w1'), run('gone', 'g1'), session({ id: 'p' })]);
    expect(runGroups(s, ['quiet', 'work']).map(({ group, runs }) => [group, runs.map(r => r.id)]))
      .toEqual([['work', ['w1']], ['gone', ['g1']], ['old', ['o1']]]);
  });

  it("lists a project group's ended runs by start time, whatever order the server lists them in (WEB-169)", () => {
    const g = { project: '', group: 'work', exit: 0 };
    const s = state([session({ ...g, id: 'first', run_id: 'r1', started: 1 }), session({ ...g, id: 'last', run_id: 'r3', started: 3 }),
      session({ ...g, id: 'second', run_id: 'r2', started: 2 })]);
    expect(runsFor(s, 'work').map(x => x.id)).toEqual(['last', 'second', 'first']);
  });

  it("keeps a pull request in its project's list while the only session on its branch has no run to show it on (WEB-162)", () => {
    const pr = item({ url: 'pr', branch: 'fix/login' });
    const plugins = { demo: project({ lists: [{ title: 'Pull requests', items: [pr] }] }) };
    const runless = session({ run_id: null, branch: 'fix/login' });
    const s = state([runless]);
    expect(rowItems(s, plugins, runless)).toEqual([]);
    expect(listedIn(s, 'demo', plugins.demo)).toEqual([{ title: 'Pull requests', items: [pr] }]);
  });

  it('puts the sessions waiting on you first, then the busiest, the latest first among equals', () => {
    const s = state([
      session({ id: 'idle', status: 'idle', started: 5 }),
      session({ id: 'working-old', status: 'working', started: 1 }),
      session({ id: 'working-new', status: 'working', started: 2 }),
      session({ id: 'question', status: 'question' }),
      session({ id: 'starting', status: 'starting' }),
      session({ id: 'unsaid', status: null, started: 9 }),
      session({ id: 'ended', exit: 0 }),
      session({ id: 'elsewhere', project: 'other' }),
    ]);
    expect(runningIn(s, 'demo').map(x => x.id)).toEqual(['question', 'working-new', 'working-old', 'starting', 'unsaid', 'idle']);
  });

  it("lists a project's ended sessions, the latest first", () => {
    const s = state([session({ id: 'a', exit: 0 }), session({ id: 'live' }), session({ id: 'b', exit: 1 }), session({ id: 'c', project: 'x', exit: 0 })]);
    expect(endedIn(s, 'demo').map(x => x.id)).toEqual(['b', 'a']);
  });

  it("leaves out of a project's panel the items on a session's row, and the sections that leaves empty", () => {
    const said = project({
      lists: [
        { title: 'Pull requests', items: [item({ url: 'mine', branch: 'b1' }), item({ url: 'theirs' })] },
        { title: 'Only mine', items: [item({ url: 'mine too', branch: 'b1' })] },
      ],
      run_items: [item({ url: 'gone run', branch: 'b2', section: 'Orphans' })],
    });
    const listed = listedIn(state([session({ exit: 0, branch: 'b1' })]), 'demo', said);
    expect(listed).toEqual([
      { title: 'Pull requests', items: [item({ url: 'theirs' })] },
      { title: 'Orphans', items: [item({ url: 'gone run', branch: 'b2', section: 'Orphans' })] },
    ]);
  });

  it("lists a project group's sessions (its orchestrators) apart from any project's, the ones waiting on you first", () => {
    const s = state([
      session({ id: 'idle', project: '', group: 'work', status: 'idle' }),
      session({ id: 'question', project: '', group: 'work', status: 'question' }),
      session({ id: 'ended', project: '', group: 'work', exit: 0 }),
      session({ id: 'other', project: '', group: 'play' }),
      session({ id: 'project', project: 'demo' }),
    ]);
    expect(runningFor(s, 'work').map(x => x.id)).toEqual(['question', 'idle']);
    expect(endedFor(s, 'work').map(x => x.id)).toEqual(['ended']);
    expect(runningIn(s, 'demo').map(x => x.id)).toEqual(['project']);
    expect(rowItems(s, { '': project({ run_items: [item({ run_id: '0a1b2c' })] }) }, s.sessions[0]!)).toEqual([]);  // no plugins
  });

  it("keeps a project group's run started on a project in the orchestrators band, out of the project's running and ended (ORC-232)", () => {
    const s = state([session({ id: 'on', project: 'demo', group: 'work', run_id: 'r1', status: 'idle' }),
                     session({ id: 'gone', project: 'demo', group: 'work', run_id: 'r2', exit: 0 }),
                     session({ id: 'own', project: 'demo', run_id: 'r3', status: 'idle' })]);
    expect(runsFor(s, 'work').map(x => x.id)).toEqual(['on', 'gone']);
    expect(runningIn(s, 'demo').map(x => x.id)).toEqual(['own']);
    expect(endedIn(s, 'demo')).toEqual([]);
    expect(holder(s, 'demo', 'r1')).toBeUndefined();
  });
});
