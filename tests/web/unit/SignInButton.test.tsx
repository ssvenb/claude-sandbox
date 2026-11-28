import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SignInButton } from '@ui/components/common/SignInButton';
import { serve } from './fixtures';

let server: ReturnType<typeof serve>;
const dialog = (name: string) => screen.getByRole('heading', { name, hidden: true }).closest('dialog')!;
const button = (name: string) => screen.getAllByRole('button', { name, hidden: true });
const drawn = async (onClick = vi.fn()) => {
  render(<SignInButton agent="claude" label="Sign in to Claude" icon={null} onClick={onClick} />);
  await act(async () => {});
  return onClick;
};

describe('SignInButton', () => {
  beforeEach(() => {
    // jsdom's dialogs neither open nor close.
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
    server = serve({ 'GET /api/agents/claude/sign-in-status': { signedIn: true }, 'POST /api/agents/claude/sign-in': {} });
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('alert', vi.fn());
    vi.spyOn(window, 'open').mockReturnValue(null);
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear(); });

  it("opens the sign-in page in a new tab, and asks for the code it ends on", async () => {
    const onClick = await drawn();
    fireEvent.click(button('Sign in to Claude')[0]!);
    expect(onClick).toHaveBeenCalled();
    expect(window.open).toHaveBeenCalledWith('/api/agents/claude/sign-in', '_blank');
    expect(dialog('Sign in to Claude').open).toBe(true);
  });

  it('sends the code, and closes once it is taken', async () => {
    await drawn();
    fireEvent.click(button('Sign in to Claude')[0]!);
    fireEvent.change(screen.getByRole('textbox', { name: 'Code', hidden: true }), { target: { value: 'abc' } });
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(server.calls.at(-1)).toEqual(['POST /api/agents/claude/sign-in', { code: 'abc' }]);
    expect(dialog('Sign in to Claude').open).toBe(false);
    expect(alert).toHaveBeenCalledWith('Signed in on the server.');
  });

  it('says why the code was not taken, and stays open', async () => {
    server.routes['POST /api/agents/claude/sign-in'] = new Error('wrong code');
    await drawn();
    fireEvent.click(button('Sign in to Claude')[0]!);
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('wrong code');
    expect(dialog('Sign in to Claude').open).toBe(true);
  });

  it('asks to sign in again when the server is signed out, and a No holds until it is signed in once more', async () => {
    server.routes['GET /api/agents/claude/sign-in-status'] = { signedIn: false };
    await drawn();
    expect(dialog('Signed out').open).toBe(true);
    fireEvent.click(button('Not now')[0]!);
    expect(dialog('Signed out').open).toBe(false);
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(dialog('Signed out').open).toBe(false);
    server.routes['GET /api/agents/claude/sign-in-status'] = { signedIn: true };
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    server.routes['GET /api/agents/claude/sign-in-status'] = { signedIn: false };
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(dialog('Signed out').open).toBe(true);
  });
});
