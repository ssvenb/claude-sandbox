import { act, fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChatHeader } from '@ui/components/chat/ChatHeader';
import { item, session } from '@testing/fixtures';

function header(over: Partial<Parameters<typeof ChatHeader>[0]> = {}) {
  const onStop = vi.fn(async () => {}), onDelete = vi.fn(async () => {});
  const props = {
    session: session({ project: '/code/demo', run_id: 'r1', title: 'Fix it' }), gone: false, info: { agent: 'an-agent', model: 'opus' },
    state: 'working' as const, items: [], bar: null, actions: null, onStop, onDelete, ...over,
  };
  return { onStop, onDelete, ...render(<ChatHeader {...props} />) };
}

describe('ChatHeader', () => {
  it('says which session this is, of which project, run and agent, and how it is doing', () => {
    const { container } = header();
    expect(container.querySelector('.who')!.textContent).toBe('Fix itdemo / r1 / an-agent, opus');
    expect(container.querySelector('.state')!.textContent).toBe('Working');
  });

  it('names the role it runs as after its run, its description on hover', () => {
    const { container } = header({ role: { name: 'coder', label: 'Coder', description: 'Writes it' } });
    const who = container.querySelector('.who span')!;
    expect([who.textContent, who.getAttribute('title')]).toEqual(['demo / r1 / Coder / an-agent, opus', 'Writes it']);
  });

  it("stops and deletes the session; an ended one only deletes", () => {
    const { onStop, onDelete, unmount } = header();
    fireEvent.click(screen.getByRole('button', { name: 'Stop session' }));
    fireEvent.click(screen.getByRole('button', { name: 'Delete session' }));
    expect([onStop.mock.calls.length, onDelete.mock.calls.length]).toEqual([1, 1]);
    unmount();
    const { container } = header({ state: null });
    expect(container.querySelector('.state')!.textContent).toBe('Ended');
    expect(screen.queryByRole('button', { name: 'Stop session' })).toBeNull();
  });

  it('spins its Stop and Delete buttons and ignores clicks on them until their action is done (WEB-278)', async () => {
    let done!: () => void;
    const hold = () => new Promise<void>(r => { done = r; });
    const onStop = vi.fn(hold), onDelete = vi.fn(hold);
    header({ onStop, onDelete });
    for (const [name, f] of [['Stop session', onStop], ['Delete session', onDelete]] as const) {
      const b = screen.getByRole('button', { name });
      fireEvent.click(b);
      fireEvent.click(b);
      expect([f.mock.calls.length, b.className, (b as HTMLButtonElement).disabled]).toEqual([1, expect.stringContaining('busy'), true]);
      await act(async () => done());
      expect(b.className).not.toContain('busy');
    }
  });

  it("shows the run's items, and what the plugins put in it", () => {
    header({ items: [item({ ref: '#3', url: 'https://pr' })], bar: <i>bar</i>, actions: <i>act</i>, start: <i>start</i>, end: <i>end</i> });
    expect(screen.getByRole('link', { name: /#3/ }).getAttribute('href')).toBe('https://pr');
    for (const t of ['bar', 'act', 'start', 'end']) expect(screen.getByText(t)).toBeTruthy();
  });

  it("keeps a link the same link when others come before it, so that a click on the demo's opens the demo", () => {
    const pr = item({ ref: '#3', url: 'https://pr' }), demo = item({ ref: 'demo', url: 'http://r1-5173.localhost/', port: 5173, run_id: 'r1', demo: true });
    const props = { session: session({ run_id: 'r1' }), gone: false, info: {}, state: 'working' as const, bar: null, actions: null, onStop: vi.fn(async () => {}), onDelete: vi.fn(async () => {}) };
    const { rerender } = render(<ChatHeader {...props} items={[demo]} />);
    const link = screen.getByRole('link', { name: /demo/ });
    rerender(<ChatHeader {...props} items={[pr, demo]} />);
    expect(link.isConnected && link.getAttribute('href')).toBe('http://r1-5173.localhost/');
    expect(screen.getByRole('link', { name: /demo/ })).toBe(link);
  });

  it('opens the row of buttons on a phone', () => {
    const { container } = header();
    fireEvent.click(screen.getByRole('button', { name: 'More' }));
    expect(container.querySelector('header')!.className).toBe('open');
  });

  it('says there is no session once it is gone, and nothing before it is known', () => {
    const { container, unmount } = header({ gone: true });
    expect(container.querySelector('.who')!.textContent).toBe('No session');
    unmount();
    expect(header({ session: null }).container.querySelector('header')!.childElementCount).toBe(0);
  });

  it("names a project group's session (an orchestrator) by its group, and the orchestrator that started one", () => {
    const { container, unmount } = header({ session: session({ project: '', group: 'work', run_id: 'ffffff', title: 'Split it up' }) });
    expect(container.querySelector('.who span')!.textContent).toBe('work (project group) / ffffff / an-agent, opus');
    unmount();
    const { container: child } = header({ startedBy: 'Started by orchestrator ffffff (Split it up)' });
    expect(child.querySelector('.who .parent')!.textContent).toBe('Started by orchestrator ffffff (Split it up)');
  });

  it("names beside its group the project a project group's run was started on, and the branch it works on once known (WEB-345)", () => {
    const names = (over: Parameters<typeof session>[0]) => {
      const { container, unmount } = header({ session: session({ project: '/code/proj', group: 'work', run_id: 'ffffff', ...over }) });
      const said = container.querySelector('.who span')!.textContent;
      unmount();
      return said;
    };
    expect(names({ branch: 'lead/x' })).toBe('work (project group) · proj · lead/x / ffffff / an-agent, opus');
    expect(names({ branch: '' })).toBe('work (project group) · proj / ffffff / an-agent, opus');
    expect(names({ project: '', branch: 'lead/x' })).toBe('work (project group) / ffffff / an-agent, opus');
  });
});
