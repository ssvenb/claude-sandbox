// The session's tabs of their own (pages/Panel, pages/PluginPage), the session stood in for.
import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Transcript } from '@ui/lib/transcript';
import { session } from '@testing/fixtures';

const chat = vi.hoisted(() => ({ current: null as unknown }));
vi.mock('@ui/hooks/useChatSession', () => ({ useChatSession: () => chat.current }));
const plugins = vi.hoisted(() => ({ list: [] as unknown[] }));
vi.mock('@ui/plugins', () => ({ get PLUGINS() { return plugins.list; } }));

const { default: Panel } = await import('@ui/pages/Panel');
const { default: PluginPage } = await import('@ui/pages/PluginPage');
const { default: Chat } = await import('@ui/pages/Chat');

function live(fill: (t: Transcript) => void = () => {}, over: Parameters<typeof session>[0] = {}) {
  const t = new Transcript();
  t.session = session({ id: 'ab12', project: '/p/proj', plugins: ['shows'], run_plugins: ['shows'], ...over });
  fill(t);
  chat.current = {
    transcript: t, version: 1, gone: false, items: [], answer: vi.fn(), resume: vi.fn(), stopTask: vi.fn(), background: vi.fn(), resend: vi.fn(),
    askSide: vi.fn(), closeSide: vi.fn(), interruptSide: vi.fn(),
  };
  return t;
}

describe('the tabs of their own', () => {
  beforeEach(() => { plugins.list = []; });
  afterEach(() => { location.hash = ''; });

  it("shows the session's left panel: what its plugins put beside the chat, given its tool calls (WEB-97, WEB-282)", () => {
    location.hash = '#ab12/left';
    live(t => t.handle({ type: 'tool', id: 't1', name: 'Bash', output: 'done', done: true }));
    const seen = vi.fn();
    plugins.list = [{ name: 'shows', useChat: (s: unknown, tools: unknown) => { seen(s, tools); return { aside: <aside className="side">the list</aside>, bar: <b>bar</b> }; } }];
    render(<Panel />);
    expect(screen.getByText('the list')).toBeTruthy();
    expect(screen.queryByText('bar')).toBeNull();
    expect(seen).toHaveBeenCalledWith(expect.objectContaining({ id: 'ab12' }), [expect.objectContaining({ id: 't1', output: 'done' })]);
    expect(document.title).toBe('Changed files · Session 0a1b2c');
  });

  it("gives the session to the plugins its run started with alone, not to those its project's view lists (WEB-305, WEB-306)", () => {
    const seen = vi.fn();
    const part = (name: string) => ({ name, useChat: (s: unknown) => { seen(name, s); return { aside: s ? <i>{name} aside</i> : null, bar: s ? <b>{name} bar</b> : null }; } });
    plugins.list = [part('shows'), part('drawer')];
    location.hash = '#ab12/left';
    live(() => {}, { plugins: ['shows'], run_plugins: ['drawer'] });  // drawer its role's alone; shows not its run's
    const { unmount } = render(<Panel />);
    expect(screen.getByText('drawer aside')).toBeTruthy();
    expect(screen.queryByText('shows aside')).toBeNull();
    unmount();
    location.hash = '#ab12';
    render(<Chat />);
    expect(screen.getByText('drawer bar')).toBeTruthy();
    expect(screen.queryByText('shows bar')).toBeNull();
    expect(seen).toHaveBeenCalledWith('shows', null);
  });

  it("shows the session's side chats in its right panel, or says its agent takes none", () => {
    location.hash = '#ab12/right';
    live(t => { t.handle({ type: 'user', text: 'Fix it' }); });
    const { unmount } = render(<Panel />);
    expect(document.getElementById('sidechat')).toBeTruthy();
    expect(screen.getByRole('banner').textContent).toContain('Fix it');
    unmount();
    live(t => { t.ready = true; t.info = {}; });
    render(<Panel />);
    expect(screen.getByText("This session's agent takes no side chats.")).toBeTruthy();
  });

  it("draws a plugin's page for the session with its argument and tool calls, the tab named by it (WEB-283)", () => {
    location.hash = '#ab12/shows/page/web%2Fa.ts';
    live(t => t.handle({ type: 'tool', id: 't1', name: 'Bash', output: 'out', done: true }));
    const Page = vi.fn(({ arg, tools, setTitle }: { arg: string; tools: { output: string }[]; setTitle: (t: string) => void }) => {
      setTimeout(() => setTitle('a.ts'));
      return <p>{arg} {tools[0]!.output}</p>;
    });
    plugins.list = [{ name: 'shows', pages: { page: Page } }];
    render(<PluginPage />);
    expect(screen.getByText('web/a.ts out')).toBeTruthy();
    return vi.waitFor(() => expect(document.title).toBe('a.ts · Session 0a1b2c'));
  });

  it('says so for a page the plugin does not have', () => {
    location.hash = '#ab12/shows/nothing';
    live();
    plugins.list = [{ name: 'shows', pages: {} }];
    render(<PluginPage />);
    expect(screen.getByText('The plugin shows has no page nothing.')).toBeTruthy();
  });
});
