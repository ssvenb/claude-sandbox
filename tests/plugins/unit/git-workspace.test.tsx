import { act, render, renderHook, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Changes, type ChangedFile } from '../../../plugins/git-workspace/web/Changes';
import ui from '../../../plugins/git-workspace/web/index';
import { serve, session } from '../../web/unit/fixtures';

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
    [...el.querySelectorAll('summary, li.file')].map(r => [...r.children].map(c => c.textContent!.trim()).filter(Boolean).join(' '));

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
