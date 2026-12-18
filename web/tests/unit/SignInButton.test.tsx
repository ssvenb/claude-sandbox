import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SignIn, SignInRow } from '@ui/components/common/SignInButton';
import { serve } from './fixtures';
import { answering } from './notices';

let server: ReturnType<typeof serve>;
let notices: ReturnType<typeof answering>;
let tab: { location: { href: string }; close: () => void; opener?: unknown };
const dialog = (name: string) => screen.getByRole('heading', { name, hidden: true }).closest('dialog')!;
const button = (name: string) => screen.getAllByRole('button', { name, hidden: true });
/** What the dashboard always holds, and the agent's row in the Agents settings. */
const drawn = async () => {
  render(<><SignIn agent="claude" label="Sign in to Claude" /><SignInRow agent="claude" label="Sign in to Claude" /></>);
  await act(async () => {});
};

describe('SignIn', () => {
  beforeEach(() => {
    // jsdom's dialogs neither open nor close.
    HTMLDialogElement.prototype.showModal ??= function (this: HTMLDialogElement) { this.open = true; };
    HTMLDialogElement.prototype.close ??= function (this: HTMLDialogElement) { this.open = false; };
    server = serve({ 'GET /api/agents/claude/sign-in-status': { signedIn: true }, 'POST /api/agents/claude/sign-in': { warning: '' },
                     'POST /api/agents/claude/sign-in/start': { url: 'https://claude.com/x' } });
    vi.stubGlobal('fetch', server.fetch);
    notices = answering();
    tab = { location: { href: '' }, close: vi.fn(), opener: window };
    vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window);
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear(); });

  it("starts the sign-in with a POST, opens its page in a new tab, and asks for the code it ends on", async () => {
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to Claude')[0]!); });
    expect(window.open).toHaveBeenCalledWith('', '_blank');  // on the click: past the popup blocker
    expect(server.calls.map(c => c[0])).toContain('POST /api/agents/claude/sign-in/start');
    expect(server.calls.map(c => c[0])).not.toContain('GET /api/agents/claude/sign-in');
    expect(tab.location.href).toBe('https://claude.com/x');
    expect(tab.opener).toBeNull();  // no handle on the dashboard for the sign-in page
    expect(dialog('Sign in to Claude').open).toBe(true);
  });

  it('closes the tab and says why when the sign-in cannot start', async () => {
    server.routes['POST /api/agents/claude/sign-in/start'] = new Error('claude is not installed');
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to Claude')[0]!); });
    expect(tab.close).toHaveBeenCalled();
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('claude is not installed');
  });

  it('gives the link to open when no tab could be opened', async () => {
    vi.mocked(window.open).mockReturnValue(null);
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to Claude')[0]!); });
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('Open https://claude.com/x to sign in.');
  });

  it('sends the code, and closes once it is taken', async () => {
    await drawn();
    fireEvent.click(button('Sign in to Claude')[0]!);
    fireEvent.change(screen.getByRole('textbox', { name: 'Code', hidden: true }), { target: { value: 'abc' } });
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(server.calls).toContainEqual(['POST /api/agents/claude/sign-in', { code: 'abc' }]);
    expect(dialog('Sign in to Claude').open).toBe(false);
    expect(notices.info).toEqual(['Signed in on the server.']);
  });

  it("warns of the agent's follow-up that failed, signed in all the same (WEB-277)", async () => {
    server.routes['POST /api/agents/claude/sign-in'] = { warning: 'claude: the after-sign-in hook failed: no login' };
    await drawn();
    fireEvent.click(button('Sign in to Claude')[0]!);
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(dialog('Sign in to Claude').open).toBe(false);
    expect(notices.said).toEqual(['Signed in on the server, but claude: the after-sign-in hook failed: no login']);
    expect(notices.info).toEqual([]);  // a warning: it stays until dismissed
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

  it("says in the agent's row whether the server is signed in, again once a code was taken", async () => {
    server.routes['GET /api/agents/claude/sign-in-status'] = { signedIn: false };
    localStorage.setItem('sandbox:sign-in-declined:claude', '1');
    await drawn();
    expect(document.querySelector('.state')!.textContent).toBe('Signed out');
    expect(document.querySelector('.state')!.className).toBe('state fail');
    fireEvent.click(button('Sign in to Claude')[0]!);
    server.routes['GET /api/agents/claude/sign-in-status'] = { signedIn: true };
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    await act(async () => {});
    expect(document.querySelector('.state')!.textContent).toBe('Signed in');
  });

  it('says nothing of the state where the server cannot tell, and signs in only the agent asked for', async () => {
    server.routes['GET /api/agents/claude/sign-in-status'] = new Error('no CLI');
    render(<><SignIn agent="claude" label="Sign in to Claude" /><SignInRow agent="copilot" label="Sign in to Copilot" /></>);
    await act(async () => {});
    expect(document.querySelector('.state')).toBeNull();
    fireEvent.click(button('Sign in to Copilot')[0]!);
    expect(window.open).not.toHaveBeenCalled();
  });
});
