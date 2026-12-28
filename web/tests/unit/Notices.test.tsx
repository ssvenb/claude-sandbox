import { readFileSync } from 'node:fs';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Notices } from '@ui/components/common/Notices';
import { ask, choose, DELETE, INFO_FOR, notify } from '@ui/lib/notices';
import { shown } from '@testing/notices';

/** The pages' own stylesheets, as written (vitest leaves a CSS import empty): all but base.css, the notices' own. */
const pages = ['chat', 'dashboard', 'settings'].map(n => readFileSync(`${import.meta.dirname}/../../src/styles/${n}.css`, 'utf8')).join('\n');

afterEach(() => vi.useRealTimers());

/** Asks in the page, as the UI does: the reply, once there is one. */
async function asking(text: string, opts?: Parameters<typeof ask>[1]) {
  let reply: boolean | undefined;
  await act(async () => { void ask(text, opts).then(r => { reply = r; }); });
  return () => reply;
}

describe('Notices', () => {
  it('asks in the page: its yes has the focus, and says yes', async () => {
    render(<Notices />);
    const reply = await asking('Delete the role coder?', DELETE);
    const card = screen.getByRole('alertdialog', { name: 'Confirm' });
    expect(card.textContent).toContain('Delete the role coder?');
    expect(card.className).toContain('danger');
    const yes = within(card).getByRole('button', { name: 'Delete' });
    expect(document.activeElement).toBe(yes);
    await act(async () => { fireEvent.click(yes); });
    expect(reply()).toBe(true);
    expect(screen.queryByRole('alertdialog')).toBeNull();
  });

  it('takes Cancel, and Escape, as a no', async () => {
    render(<Notices />);
    const first = await asking('Update?', { yes: 'Update' });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Cancel' })); });
    expect(first()).toBe(false);
    const second = await asking('Close the pull request?', { yes: 'Yes', no: 'No' });
    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    await act(async () => { screen.getByRole('button', { name: 'Yes' }).dispatchEvent(escape); });
    expect(second()).toBe(false);
    expect(escape.defaultPrevented).toBe(true);  // not the settings window's close, nor the chat's interrupt
  });

  it('gives the focus back once answered', async () => {
    render(<><button>Delete</button><Notices /></>);
    const before = screen.getByRole('button', { name: 'Delete' });
    before.focus();
    await asking('Delete it?');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Yes' })); });
    expect(document.activeElement).toBe(before);
  });

  it('shows an error until it is dismissed', async () => {
    vi.useFakeTimers();
    render(<Notices />);
    act(() => notify('Not done:\npr/1'));
    expect(screen.getByRole('alert').textContent).toBe('Not done:\npr/1');
    act(() => { vi.advanceTimersByTime(INFO_FOR * 3); });
    expect(shown()).toEqual(['Not done:\npr/1']);
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }));
    expect(shown()).toEqual([]);
  });

  it('shows information for a while', async () => {
    vi.useFakeTimers();
    render(<Notices />);
    act(() => notify('Signed in on the server.', 'info'));
    expect(screen.getByRole('status').textContent).toBe('Signed in on the server.');
    act(() => { vi.advanceTimersByTime(INFO_FOR); });
    expect(shown()).toEqual([]);
  });

  it('shows them in the host mounted last: the settings window while it is open, then the page again', async () => {
    const page = render(<div data-testid="page"><Notices /></div>);
    const settings = render(<div data-testid="settings"><Notices /></div>);
    act(() => notify('boom'));
    expect(within(screen.getByTestId('settings')).getByRole('alert')).toBeTruthy();
    expect(within(screen.getByTestId('page')).queryByRole('alert')).toBeNull();
    settings.unmount();
    expect(within(screen.getByTestId('page')).getByRole('alert').textContent).toBe('boom');
    page.unmount();
  });

  it('uses no browser popup', async () => {
    const popups = { alert: vi.fn(), confirm: vi.fn(), prompt: vi.fn() };
    Object.entries(popups).forEach(([k, f]) => vi.stubGlobal(k, f));
    render(<Notices />);
    await asking('Stop it?');
    act(() => notify('boom'));
    Object.values(popups).forEach(f => expect(f).not.toHaveBeenCalled());
    vi.unstubAllGlobals();
  });

  it('asks with options of its own: Cancel and Escape a no, each option its own answer', async () => {
    render(<Notices />);
    let picked: string | null | undefined;
    await act(async () => { void choose('Delete this session?', ['Close Session', 'Close session and PR']).then(p => { picked = p; }); });
    const card = screen.getByRole('alertdialog');
    expect(within(card).getAllByRole('button').map(b => b.textContent)).toEqual(['Cancel', 'Close Session', 'Close session and PR']);
    expect(document.activeElement).toBe(within(card).getByRole('button', { name: 'Close Session' }));
    await act(async () => { fireEvent.click(within(card).getByRole('button', { name: 'Close session and PR' })); });
    expect(picked).toBe('Close session and PR');
    await act(async () => { void choose('Delete this session?', ['Close Session']).then(p => { picked = p; }); });
    const escape = new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true });
    await act(async () => { screen.getByRole('button', { name: 'Close Session' }).dispatchEvent(escape); });
    expect(picked).toBeNull();
    await act(async () => { void choose('Delete this session?', ['Close Session']).then(p => { picked = p; }); });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Cancel' })); });
    expect(picked).toBeNull();
  });

  it("is styled by none of the pages' own rules: its cards stay opaque and whole on each page (WEB-299)", async () => {
    // A question's card was `notice ask`, and the chat's `.ask` (its agent's question, washed in
    // a translucent colour) drew it see-through over the chat's header on a phone; an information's
    // was `notice info`, and the settings' `.info` (an ⓘ button) shrank it to 18 px on the dashboard.
    render(<Notices />);
    await asking('Stop it?', DELETE);
    await act(async () => { void choose('Delete this session?', ['Close Session']); });
    act(() => notify('boom'));
    act(() => notify('done', 'info'));
    const shownHere = [...document.querySelectorAll('.notices, .notices *')];
    const selectors = [...pages.replace(/\/\*[^]*?\*\//g, '').matchAll(/([^{};]+)\{/g)].flatMap(m => m[1]!.split(',')).map(s => s.trim())
      .filter(s => s && !s.startsWith('@') && !s.startsWith(':where([data-page'));
    const hits = selectors.filter(sel => {
      try { return shownHere.some(e => e.matches(sel)); } catch { return false; }  // a keyframe's 50%, say
    });
    expect(hits).toEqual([]);
  });
});
