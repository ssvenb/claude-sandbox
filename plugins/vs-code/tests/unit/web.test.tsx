import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Session } from '@ui/api/types';
import { LEAVE } from '@ui/plugins';
import ui from '../../web/index';
import { serve, session } from '../../../../web/tests/unit/fixtures';
import { answering } from '../../../../web/tests/unit/notices';

const URL = '/plugins/vs-code/0a1b2c/?folder=%2Fworkspace';  // its run's VS Code
let said: string[];
let tab: { close: ReturnType<typeof vi.fn>; location: { replace: ReturnType<typeof vi.fn> } };

const button = (s: Session | null) => {
  const { result } = renderHook(() => ui.useChat!(s));
  return result.current;
};
const press = async () => {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'VS Code' })); });
};

describe('vs-code', () => {
  beforeEach(() => {
    tab = { close: vi.fn(), location: { replace: vi.fn() } };
    vi.spyOn(window, 'open').mockReturnValue(tab as unknown as Window);
    said = answering().said;
  });
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it("offers nothing while the run's checkout is not mirrored here", () => {
    expect(button(session({ workspace: null }))).toEqual({});
    expect(button(null)).toEqual({});
    expect(button(session({ workspace: '/home/me/mirror', run_id: null }))).toEqual({});  // no run, no VS Code of its own
  });

  it('offers nothing once the session has ended, though its mirror is there', () => {  // WEB-328
    const s = { workspace: '/home/me/mirror', run_id: '0a1b2c' };
    expect(button(session({ ...s, exit: 0 }))).toEqual({});
    expect(button(session({ ...s, exit: null }))).not.toEqual({});
  });

  it("offers nothing until the session's agent is ready", () => {  // WEB-334
    const s = { workspace: '/home/me/mirror', run_id: '0a1b2c' };
    expect(button(session({ ...s, status: 'starting' }))).toEqual({});
    expect(button(session({ ...s, status: 'question' }))).not.toEqual({});
  });

  it('opens VS Code on the mirrored checkout in a tab of its own, once it answers', async () => {
    const server = serve({ [`GET ${URL}`]: {} });
    vi.stubGlobal('fetch', server.fetch);
    render(<>{button(session({ workspace: '/home/me/mirror' })).actions}</>);
    await press();
    expect(window.open).toHaveBeenCalledWith('', 'code-/home/me/mirror');
    expect(tab.location.replace).toHaveBeenCalledWith(URL);
  });

  it('closes the tab and says why when VS Code does not answer', async () => {
    vi.stubGlobal('fetch', serve({ [`GET ${URL}`]: new Error('code is not installed') }).fetch);
    render(<>{button(session({ workspace: '/home/me/mirror' })).actions}</>);
    await press();
    expect(tab.close).toHaveBeenCalled();
    expect(said).toEqual(['code is not installed']);  // in the page, not in a browser popup
  });

  it('says what VS Code answered when it said nothing more', async () => {
    vi.stubGlobal('fetch', async () => new Response('Bad gateway', { status: 502 }));
    render(<>{button(session({ workspace: '/home/me/mirror' })).actions}</>);
    await press();
    expect(said).toEqual(['VS Code answered 502']);  // in the page, not in a browser popup
  });

  it('closes its tab as the page goes away with its session', async () => {
    vi.stubGlobal('fetch', serve({ [`GET ${URL}`]: {} }).fetch);
    function Page() { return <>{ui.useChat!(session({ workspace: '/home/me/mirror' })).actions}</>; }
    render(<Page />);
    await press();
    dispatchEvent(new Event(LEAVE));
    expect(tab.close).toHaveBeenCalled();
  });
});
