import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { deleteAfterAsking, stopAfterAsking } from '@ui/lib/sessionActions';
import { session } from '@testing/fixtures';
import { answering } from '@testing/notices';

// The server, as fetch sees it: each call's method and path, and what each path answers.
let calls: string[];
let answers: Record<string, { status?: number; body: unknown }>;

beforeEach(() => {
  calls = [];
  answers = { '/api/sessions/ab12/cleanup-offers': { body: { offers: [] } } };
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${path}${init?.body ? ' ' + init.body : ''}`);
    const a = answers[path] ?? { body: {} };
    return new Response(JSON.stringify(a.body), { status: a.status ?? 200 });
  }));
});
afterEach(() => vi.unstubAllGlobals());

// Asked in the page (lib/notices), never in a browser popup: the replies are given there.
const confirming = answering;

describe('sessionActions', () => {
  it('asks in the page, not in a browser popup', async () => {
    const confirm = vi.fn(), alert = vi.fn();
    vi.stubGlobal('confirm', confirm);
    vi.stubGlobal('alert', alert);
    const { asked } = confirming(true);
    answers['/api/sessions/ab12'] = { body: { failed: ['pr/1'] } };
    await deleteAfterAsking(session());
    expect(asked).toEqual(['Delete this session? [Cancel|Close Session]']);
    expect(confirm).not.toHaveBeenCalled();
    expect(alert).not.toHaveBeenCalled();
  });

  it('stops a session once you say yes', async () => {
    const { asked } = confirming(true);
    expect(await stopAfterAsking(session(), 'Stop it?')).toBe(true);
    expect(asked).toEqual(['Stop it?']);
    expect(calls).toEqual(['POST /api/sessions/ab12/stop']);
  });

  it('leaves a session running when you say no', async () => {
    confirming(false);
    expect(await stopAfterAsking(session(), 'Stop it?')).toBe(false);
    expect(calls).toEqual([]);
  });

  it('says why a session could not be stopped', async () => {
    const { said } = confirming(true);
    answers['/api/sessions/ab12/stop'] = { status: 500, body: { error: 'no such container' } };
    expect(await stopAfterAsking(session(), 'Stop it?')).toBe(true);
    expect(said).toEqual(['no such container']);
  });

  const DIALOG = 'Delete this session? [Cancel|Close Session]';

  it('shows the delete dialog for a running session and an ended one alike, its offers fetched first (WEB-294, WEB-234)', async () => {
    for (const s of [session(), session({ exit: 0 })]) {
      calls = [];
      const { asked } = confirming('Close Session');
      expect(await deleteAfterAsking(s)).toBe(true);
      expect(asked).toEqual([DIALOG]);
      expect(calls).toEqual(['GET /api/sessions/ab12/cleanup-offers', 'DELETE /api/sessions/ab12 {"tidy":[]}']);
    }
  });

  it('offers an option per offer naming one, and tidies up the one picked without asking about it (WEB-294, WEB-296)', async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { body: { offers: [
      { url: 'pr/1', ask: 'Close #1?', option: 'Close session and PR' }, { url: 'pr/2', ask: 'Close #2?', option: 'Close session and #2' }] } };
    const { asked } = confirming('Close session and #2');
    expect(await deleteAfterAsking(session())).toBe(true);
    expect(asked).toEqual(['Delete this session? [Cancel|Close Session|Close session and PR|Close session and #2]']);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":["pr/2"]}');
  });

  it('asks about each offer naming no option after the dialog, tidying up only the yeses and the option picked (WEB-297)', async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { body: { offers: [
      { url: 'pr/1', ask: 'Close #1?' }, { url: 'pr/3', ask: 'x', option: 'Close session and PR' }, { url: 'pr/2', ask: 'Close #2?' }] } };
    let { asked } = confirming('Close Session', false, true);
    expect(await deleteAfterAsking(session())).toBe(true);
    expect(asked).toEqual(['Delete this session? [Cancel|Close Session|Close session and PR]', 'Close #1?', 'Close #2?']);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":["pr/2"]}');
    ({ asked } = confirming('Close session and PR', true, false));
    expect(await deleteAfterAsking(session())).toBe(true);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":["pr/3","pr/1"]}');
  });

  it('keeps the session, and asks nothing more, on Cancel (WEB-295)', async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { body: { offers: [{ url: 'pr/1', ask: 'Close #1?' }] } };
    const { asked } = confirming(false);
    expect(await deleteAfterAsking(session({ exit: 0 }))).toBe(false);
    expect(asked).toEqual([DIALOG]);
    expect(calls).toEqual(['GET /api/sessions/ab12/cleanup-offers']);
  });

  it('offers Close Session alone when the offers cannot be had, and says what could not be tidied (WEB-298)', async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { status: 500, body: { error: 'down' } };
    answers['/api/sessions/ab12'] = { body: { failed: ['pr/1'] } };
    const { asked, said } = confirming('Close Session');
    expect(await deleteAfterAsking(session())).toBe(true);
    expect(asked).toEqual([DIALOG]);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":[]}');
    expect(said).toEqual(['Not done:\npr/1']);
  });

  it('says why a session could not be deleted', async () => {
    answers['/api/sessions/ab12'] = { status: 404, body: { error: 'unknown session' } };
    const { said } = confirming('Close Session');
    expect(await deleteAfterAsking(session({ exit: 0 }))).toBe(true);
    expect(said).toEqual(['unknown session']);
  });
});
