import { act, fireEvent, render, renderHook, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Changes, type ChangedFile } from '../../web/Changes';
import { DiffPage } from '../../web/DiffPage';
import { FileDiff, rows as diffRows } from '../../web/FileDiff';
import ui from '../../web/index';
import { serve, session } from '../../../../web/tests/unit/fixtures';

const ROUTE = 'GET /api/sessions/ab12/plugins/git-workspace/commands/changes';
const file = (path: string, added: number | null = 1, removed: number | null = 0, status = 'M'): ChangedFile => ({ path, status, added, removed });

describe('git-workspace', () => {
  let server: ReturnType<typeof serve>;
  beforeEach(() => {
    server = serve({ [ROUTE]: { result: [file('a.ts'), file('b.ts')] } });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
  });
  afterEach(() => vi.unstubAllGlobals());

  const changes = (s = session({ id: 'ab12', workspace: '/mirror' })) => renderHook(({ s }) => ui.useChat!(s), { initialProps: { s } });

  it("shows nothing while the run has no checkout here", async () => {
    const { result } = changes(session({ workspace: null }));
    await act(async () => {});
    expect(result.current).toEqual({});
    expect(server.calls).toEqual([]);
  });

  it('asks for the changed files at once, and shows how many beside the session, and which beside the chat', async () => {
    const { result } = changes();
    await vi.waitFor(() => expect(result.current.aside).toBeTruthy());
    render(<>{result.current.bar}{result.current.aside}</>);
    expect(screen.getByRole('button', { name: '2 changed files' })).toBeTruthy();
    expect(document.getElementById('changes')!.textContent).toContain('a.ts');
  });

  it('shows the panel, without a count, before any file changed', async () => {
    server.routes[ROUTE] = { result: [] };
    const { result } = changes();
    await vi.waitFor(() => expect(result.current.aside).toBeTruthy());
    expect(result.current.bar).toBe(false);
  });

  it("opens a clicked file's diff in a tab of its own, its page diff for the session and the file (WEB-195)", async () => {
    const w = { focus: vi.fn(), location: { href: 'about:blank', replace: vi.fn() } };
    const open = vi.spyOn(window, 'open').mockReturnValue(w as unknown as Window);
    const { result } = changes();
    await vi.waitFor(() => expect(result.current.aside).toBeTruthy());
    expect(result.current).not.toHaveProperty('over');
    const list = render(<>{result.current.aside}</>);
    fireEvent.click(within(list.container).getByText('b.ts'));
    expect(open).toHaveBeenCalledWith('', 'page-ab12-git-workspace-diff-b.ts');
    expect(w.location.replace).toHaveBeenCalledWith('/page#ab12/git-workspace/diff/b.ts');
    expect(ui.pages?.diff).toBe(DiffPage);
    open.mockRestore();
  });

  it("opens the changed files in a tab of their own from the header's button (WEB-97)", async () => {
    const w = { focus: vi.fn(), location: { href: 'about:blank', replace: vi.fn() } };
    const open = vi.spyOn(window, 'open').mockReturnValue(w as unknown as Window);
    const { result } = changes();
    await vi.waitFor(() => expect(result.current.bar).toBeTruthy());
    render(<>{result.current.bar}</>);
    fireEvent.click(screen.getByRole('button', { name: '2 changed files' }));
    expect(open).toHaveBeenCalledWith('', 'panel-ab12-left');
    expect(w.location.replace).toHaveBeenCalledWith('/panel#ab12/left');
    open.mockRestore();
  });

  it('asks again every few seconds while the tab is in view', async () => {
    vi.useFakeTimers({ toFake: ['setInterval'] });
    try {
      changes();
      await act(async () => {});
      const asked = () => server.calls.length;
      expect(asked()).toBe(1);
      await act(async () => { vi.advanceTimersByTime(3000); });
      expect(asked()).toBe(2);
      Object.defineProperty(document, 'hidden', { value: true, configurable: true });
      await act(async () => { vi.advanceTimersByTime(3000); });
      expect(asked()).toBe(2);
    } finally {
      Object.defineProperty(document, 'hidden', { value: false, configurable: true });
      vi.useRealTimers();
    }
  });
});

describe('Changes', () => {
  const tree = (files: ChangedFile[]) => render(<Changes files={files} />).container;
  const rows = (el: Element) =>
    [...el.querySelectorAll('summary, li.file > button')].map(r => [...r.children].map(c => c.textContent!.trim()).filter(Boolean).join(' '));

  it('says when no file changed yet', () => {
    expect(tree([]).textContent).toContain('No files changed yet.');
  });

  it('lists folders first, by name, then files, each folder counting the lines of all below it', () => {
    const el = tree([file('z.md', 1, 0, 'A'), file('src/b.ts', 3, 1), file('src/a.ts', 2, 0), file('docs/x.md', 0, 4, 'D')]);
    expect(rows(el)).toEqual(['docs −4', 'D x.md −4', 'src +5 −1', 'M b.ts +3 −1', 'M a.ts +2', 'A z.md +1']);
    expect(within(el.querySelector('.head')!).getByText('+6')).toBeTruthy();
  });

  it('shows a folder that holds only one folder together with it', () => {
    const el = tree([file('web/src/lib/a.ts'), file('web/src/lib/b.ts')]);
    expect(rows(el)[0]).toBe('web/src/lib +2');
    expect(el.querySelector('summary')!.getAttribute('title')).toBe('web/src/lib');
  });

  it('marks a binary file as such, and says what each status means', () => {
    const el = tree([file('logo.png', null, null, 'A'), file('odd', 1, 0, 'R')]);
    expect(rows(el)).toEqual(['A logo.png binary', 'R odd +1']);
    expect(el.querySelector('.st.A')!.getAttribute('title')).toBe('Added');
    expect(el.querySelector('.st.R')!.getAttribute('title')).toBe('R');
  });
});

describe('FileDiff', () => {
  const DIFF = 'diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1,4 +1,3 @@\n a\n-b\n-c\n+B\n d\n\\ No newline at end of file\n';
  let wide = true;
  let server: ReturnType<typeof serve>;
  const ROUTE = 'GET /api/sessions/ab12/plugins/git-workspace/commands/diff?arg=f';
  beforeEach(() => {
    vi.stubGlobal('matchMedia', () => ({ matches: wide, addEventListener() {}, removeEventListener() {} }));
    server = serve({ [ROUTE]: { result: DIFF } });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
  });
  afterEach(() => vi.unstubAllGlobals());
  const show = (f = file('f', 1, 2)) => render(<FileDiff session="ab12" file={f} />);
  const table = (el: Element) => [...el.querySelectorAll('tr')].map(r => [...r.children].map(c => c.textContent).join('|'));

  it('reads hunks after the file header, a line starting with --- or +++ inside one being a line', () => {
    const two = 'diff --git a/f b/f\n--- a/f\n+++ b/f\n@@ -1 +1 @@ def f():\n--- x\n++++ y\n@@ -10,2 +10 @@\n 9\n-10\n';
    expect(diffRows(two, false).map(r => (typeof r === 'string' ? r : `${(r as { kind: string }).kind}:${(r as { text: string }).text}:${(r as { old: number }).old ?? (r as { new: number }).new}`)))
      .toEqual(['@@ -1 +1 @@ def f():', 'del:-- x:1', 'add:+++ y:1', '@@ -10,2 +10 @@', 'same:9:10', 'del:10:11']);
  });

  it('pairs old lines with new ones side by side, numbered, each hunk under its header', () => {
    const at = (l: unknown) => l && (l as { text: string }).text;
    expect(diffRows(DIFF, true).map(r => (Array.isArray(r) ? r.map(at) : r))).toEqual(
      ['@@ -1,4 +1,3 @@', ['a', 'a'], ['b', 'B'], ['c', null], ['d', 'd']]);
    expect(diffRows(DIFF, false).map(r => (typeof r === 'string' ? r : [(r as { kind: string }).kind, (r as { text: string }).text])))
      .toEqual(['@@ -1,4 +1,3 @@', ['same', 'a'], ['del', 'b'], ['del', 'c'], ['add', 'B'], ['same', 'd']]);
  });

  it('shows side by side on a desk, one column with removed lines above added ones on a smaller screen', async () => {
    wide = true;
    const el = show().container;
    await vi.waitFor(() => expect(el.querySelector('table.split')).toBeTruthy());
    expect(table(el)).toEqual(['@@ -1,4 +1,3 @@', '1|a|1|a', '2|b|2|B', '3|c||', '4|d|3|d']);
    wide = false;
    const one = show().container;
    await vi.waitFor(() => expect(one.querySelector('table.unified')).toBeTruthy());
    expect(table(one)).toEqual(['@@ -1,4 +1,3 @@', '1|a', '2|b', '3|c', '2|B', '4|d']);
    wide = true;
  });

  it('shows 1000 rows at first, and 1000 more on each click', async () => {
    const big = '@@ -0,0 +1,2500 @@\n' + Array.from({ length: 2500 }, (_, n) => `+${n}\n`).join('');
    server.routes[ROUTE] = { result: big };
    const el = show(file('f', 2500, 0)).container;
    await vi.waitFor(() => expect(el.querySelectorAll('tr').length).toBe(1001));
    fireEvent.click(screen.getByRole('button', { name: 'Show 1000 more lines' }));
    expect(el.querySelectorAll('tr').length).toBe(2001);
    fireEvent.click(screen.getByRole('button', { name: 'Show 1000 more lines' }));
    expect(el.querySelectorAll('tr').length).toBe(2501);
    expect(screen.queryByRole('button', { name: 'Show 1000 more lines' })).toBeNull();
  });

  it('asks the server nothing for a binary file, nor for one with more than 10,000 lines changed', () => {
    expect(show(file('f', null, null)).container.textContent).toContain('Binary file');
    expect(show(file('f', 6000, 4001)).container.textContent).toContain('too large to show');
    expect(server.calls).toEqual([]);
    show(file('f', 6000, 4000));
    expect(server.calls.length).toBe(1);
  });

  it('says so when the diff cannot be fetched', async () => {
    server.routes[ROUTE] = { result: null };
    const el = show().container;
    await vi.waitFor(() => expect(el.textContent).toContain('could not be fetched'));
    server.routes[ROUTE] = new Error('gone');
    const failed = show().container;
    await vi.waitFor(() => expect(failed.textContent).toContain('could not be fetched'));
  });

  it('asks once: the file stays as it was when clicked', async () => {
    const el = show();
    await vi.waitFor(() => expect(el.container.querySelector('table')).toBeTruthy());
    el.rerender(<FileDiff session="ab12" file={file('f', 9, 9)} />);
    expect(server.calls.length).toBe(1);
  });
});

describe('DiffPage', () => {
  afterEach(() => vi.unstubAllGlobals());
  const narrow = () => vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }));

  it("draws the file's diff as the changed-files list has it, its tab named after the file (WEB-195, WEB-201)", async () => {
    narrow();
    const server = serve({
      [ROUTE]: { result: [file('web/b.ts', 1, 1)] },
      'GET /api/sessions/ab12/plugins/git-workspace/commands/diff?arg=web%2Fb.ts': { result: '@@ -1 +1 @@\n-x\n+y\n' },
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    const setTitle = vi.fn();
    render(<DiffPage session={session({ id: 'ab12' })} arg="web/b.ts" tools={[]} setTitle={setTitle} />);
    await vi.waitFor(() => expect(screen.getByRole('region', { name: 'Diff of web/b.ts' }).textContent).toContain('y'));
    expect(setTitle).toHaveBeenCalledWith('b.ts');
    expect(screen.queryByRole('button', { name: 'Close the diff' })).toBeNull();
  });

  it('asks for the diff of a file the list no longer has all the same', async () => {
    narrow();
    const server = serve({
      [ROUTE]: { result: [] },
      'GET /api/sessions/ab12/plugins/git-workspace/commands/diff?arg=gone.py': { result: '@@ -1 +0,0 @@\n-x\n' },
    });
    vi.stubGlobal('fetch', vi.fn(server.fetch));
    render(<DiffPage session={session({ id: 'ab12' })} arg="gone.py" tools={[]} setTitle={() => {}} />);
    await vi.waitFor(() => expect(screen.getByRole('region', { name: 'Diff of gone.py' }).textContent).toContain('x'));
  });
});
