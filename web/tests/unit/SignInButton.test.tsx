import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SignIn, SignInRow } from '@ui/components/common/SignInButton';
import { serve } from '@testing/fixtures';
import { answering } from '@testing/notices';

let server: ReturnType<typeof serve>;
let notices: ReturnType<typeof answering>;
let tab: { location: { href: string }; close: () => void; opener?: unknown };
const dialog = (name: string) => screen.getByRole('heading', { name, hidden: true }).closest('dialog')!;
/** Whether it is asked to sign in. */
const asked = () => { const h = screen.queryByRole('heading', { name: 'Signed out', hidden: true }); return !!h && h.closest('dialog')!.open; };
const button = (name: string) => screen.getAllByRole('button', { name, hidden: true });
/** What the dashboard always holds, and the agent's row in the Agents settings. */
const drawn = async () => {
  render(<><SignIn agent="an-agent" label="Sign in to An Agent" /><SignInRow agent="an-agent" label="Sign in to An Agent" /></>);
  await act(async () => {});
};

describe('SignIn', () => {
  beforeEach(() => {
    server = serve({ 'GET /api/sign-ins': { agents: [{ name: 'an-agent', code: 'asked', used: true }] }, 'GET /api/agents/an-agent/sign-in-status': { signedIn: true }, 'POST /api/agents/an-agent/sign-in': { warning: '' },
                     'POST /api/agents/an-agent/sign-in/start': { url: 'https://example.com/x' } });
    vi.stubGlobal('fetch', server.fetch);
    notices = answering();
    tab = { location: { href: '' }, close: vi.fn(), opener: window };
    vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window);
  });
  afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); localStorage.clear(); });

  it("starts the sign-in with a POST, opens its page in a new tab, and asks for the code it ends on", async () => {
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(window.open).toHaveBeenCalledWith('', '_blank');  // on the click: past the popup blocker
    expect(server.calls.map(c => c[0])).toContain('POST /api/agents/an-agent/sign-in/start');
    expect(server.calls.map(c => c[0])).not.toContain('GET /api/agents/an-agent/sign-in');
    expect(tab.location.href).toBe('https://example.com/x');
    expect(tab.opener).toBeNull();  // no handle on the dashboard for the sign-in page
    expect(dialog('Sign in to An Agent').open).toBe(true);
  });

  it('closes the tab and says why when the sign-in cannot start', async () => {
    server.routes['POST /api/agents/an-agent/sign-in/start'] = new Error('an-agent is not installed');
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(tab.close).toHaveBeenCalled();
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('an-agent is not installed');
  });

  it('gives the link to open when no tab could be opened', async () => {
    vi.mocked(window.open).mockReturnValue(null);
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(screen.getByRole('link', { name: 'sign-in page', hidden: true }).getAttribute('href')).toBe('https://example.com/x');
  });

  /** The server's answer to a start, a line at a time. */
  const steps = () => {
    let body: ReadableStreamDefaultController<Uint8Array>;
    server.routes['POST /api/agents/an-agent/sign-in/start'] = () => new Response(new ReadableStream({ start: c => { body = c; } }));
    return { say: (step: object) => act(async () => { body.enqueue(new TextEncoder().encode(JSON.stringify(step) + '\n')); await new Promise(r => setTimeout(r)); }),
             end: () => act(async () => { body.close(); await new Promise(r => setTimeout(r)); }) };
  };
  const signInButton = () => button('Sign in').find(b => (b as HTMLButtonElement).type === 'submit') as HTMLButtonElement;

  it('shows what the build of the image prints, with no empty tab, then the link (WEB-339)', async () => {
    const answer = steps();
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(tab.close).not.toHaveBeenCalled();
    await answer.say({ building: 'Step 1\n' });
    expect(tab.close).toHaveBeenCalled();
    await answer.say({ building: 'Step 2\n' });
    expect(screen.getByLabelText('What the build prints').textContent).toContain('Step 1\nStep 2\n');
    expect(dialog('Sign in to An Agent').textContent).toContain('image is being built first');
    expect(signInButton().disabled).toBe(true);
    expect(screen.queryByRole('link', { hidden: true })).toBeNull();
    await answer.say({ url: 'https://example.com/x' });
    await answer.end();
    const link = screen.getByRole('link', { name: 'sign-in page', hidden: true });
    expect(link.getAttribute('href')).toBe('https://example.com/x');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(tab.location.href).toBe('');
    expect(signInButton().disabled).toBe(false);
  });

  it('says that the image was not built, with what the build printed last (WEB-339)', async () => {
    const answer = steps();
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    await answer.say({ building: 'npm error network\n' });
    await answer.say({ error: 'the image was not built' });
    await answer.end();
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('the image was not built');
    expect(screen.getByLabelText('What the build prints').textContent).toContain('npm error network');
    expect(dialog('Sign in to An Agent').textContent).toContain('was not built');
  });

  it('takes no code before the server waits for one, which would refuse it', async () => {
    const answer = steps();
    await drawn();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(signInButton().disabled).toBe(true);
    await answer.say({ url: 'https://example.com/x' });
    await answer.end();
    expect(signInButton().disabled).toBe(false);
    await act(async () => { fireEvent.click(button('Cancel')[0]!); });
    steps();
    await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
    expect(signInButton().disabled).toBe(true);  // the one before is over
  });

  it('sends the code, and closes once it is taken', async () => {
    await drawn();
    fireEvent.click(button('Sign in to An Agent')[0]!);
    fireEvent.change(screen.getByRole('textbox', { name: 'Code', hidden: true }), { target: { value: 'abc' } });
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(server.calls).toContainEqual(['POST /api/agents/an-agent/sign-in', { code: 'abc' }]);
    expect(dialog('Sign in to An Agent').open).toBe(false);
    expect(notices.info).toEqual(['Signed in on the server.']);
  });

  it("warns of the agent's follow-up that failed, signed in all the same (WEB-277)", async () => {
    server.routes['POST /api/agents/an-agent/sign-in'] = { warning: 'an-agent: the after-sign-in hook failed: no login' };
    await drawn();
    fireEvent.click(button('Sign in to An Agent')[0]!);
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(dialog('Sign in to An Agent').open).toBe(false);
    expect(notices.said).toEqual(['Signed in on the server, but an-agent: the after-sign-in hook failed: no login']);
    expect(notices.info).toEqual([]);  // a warning: it stays until dismissed
  });

  it('says why the code was not taken, and stays open', async () => {
    server.routes['POST /api/agents/an-agent/sign-in'] = new Error('wrong code');
    await drawn();
    fireEvent.click(button('Sign in to An Agent')[0]!);
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('wrong code');
    expect(dialog('Sign in to An Agent').open).toBe(true);
  });

  it('asks to sign in again when the server is signed out, and a No holds until it is signed in once more', async () => {
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: false };
    await drawn();
    expect(asked()).toBe(true);
    fireEvent.click(button('Not now')[0]!);
    expect(asked()).toBe(false);
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(asked()).toBe(false);
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: true };
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: false };
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    expect(asked()).toBe(true);
  });

  it('asks nothing, and checks nothing, of an agent that no project group runs on its login (WEB-47)', async () => {
    server.routes['GET /api/sign-ins'] = { agents: [{ name: 'an-agent', code: 'asked', used: false }] };
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: false };
    render(<SignIn agent="an-agent" label="Sign in to An Agent" />);
    await act(async () => {});
    expect(asked()).toBe(false);
    expect(server.calls.map(c => c[0])).toEqual(['GET /api/sign-ins']);
  });

  describe('that shows a code (WEB-344)', () => {
    beforeEach(() => { server.routes['GET /api/sign-ins'] = { agents: [{ name: 'an-agent', code: 'shown', used: true }] }; });

    it("shows the code and the page's link, asks for none, and closes once it is through", async () => {
      const answer = steps();
      await drawn();
      await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
      expect(window.open).not.toHaveBeenCalled();
      expect(screen.queryByRole('textbox', { hidden: true })).toBeNull();
      await answer.say({ url: 'https://example.com/device', code: 'WDJB-MJHT' });
      expect(screen.getByLabelText('Code to type in').textContent).toBe('WDJB-MJHT');
      const link = screen.getByRole('link', { name: 'sign-in page', hidden: true });
      expect([link.getAttribute('href'), link.getAttribute('target')]).toEqual(['https://example.com/device', '_blank']);
      expect(screen.queryByRole('button', { name: 'Sign in', hidden: true })).toBeNull();
      expect(dialog('Sign in to An Agent').open).toBe(true);
      await answer.say({ warning: '' });
      await answer.end();
      expect(dialog('Sign in to An Agent').open).toBe(false);
      expect(notices.info).toEqual(['Signed in on the server.']);
    });

    it('says why it failed, and stays', async () => {
      const answer = steps();
      await drawn();
      await act(async () => { fireEvent.click(button('Sign in to An Agent')[0]!); });
      await answer.say({ url: 'https://example.com/device', code: 'WDJB-MJHT' });
      await answer.say({ error: 'the sign-in left no login' });
      await answer.end();
      expect(screen.getAllByRole('alert', { hidden: true }).map(a => a.textContent)).toContain('the sign-in left no login');
      expect(dialog('Sign in to An Agent').open).toBe(true);
      expect(screen.queryByLabelText('Code to type in')).toBeNull();
    });
  });

  it("says in the agent's row whether the server is signed in, again once a code was taken", async () => {
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: false };
    localStorage.setItem('sandbox:sign-in-declined:an-agent', '1');
    await drawn();
    expect(document.querySelector('.state')!.textContent).toBe('Signed out');
    expect(document.querySelector('.state')!.className).toBe('state fail');
    fireEvent.click(button('Sign in to An Agent')[0]!);
    server.routes['GET /api/agents/an-agent/sign-in-status'] = { signedIn: true };
    await act(async () => { fireEvent.submit(screen.getByRole('textbox', { name: 'Code', hidden: true }).closest('form')!); });
    await act(async () => {});
    expect(document.querySelector('.state')!.textContent).toBe('Signed in');
  });

  it('says nothing of the state where the server cannot tell, and signs in only the agent asked for', async () => {
    server.routes['GET /api/agents/an-agent/sign-in-status'] = new Error('no CLI');
    render(<><SignIn agent="an-agent" label="Sign in to An Agent" /><SignInRow agent="another-agent" label="Sign in to Copilot" /></>);
    await act(async () => {});
    expect(document.querySelector('.state')).toBeNull();
    fireEvent.click(button('Sign in to Copilot')[0]!);
    expect(window.open).not.toHaveBeenCalled();
  });
});
