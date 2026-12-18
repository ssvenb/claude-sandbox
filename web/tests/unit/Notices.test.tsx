import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Notices } from '@ui/components/common/Notices';
import { ask, DELETE, INFO_FOR, notify } from '@ui/lib/notices';
import { shown } from './notices';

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
});
