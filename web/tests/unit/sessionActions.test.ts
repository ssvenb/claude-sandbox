import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { deleteAfterAsking, stopAfterAsking } from '@ui/lib/sessionActions';
import { session } from './fixtures';
import { answering } from './notices';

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
    await deleteAfterAsking(session(), 'Delete it?');
    expect(asked).toEqual(['Delete it?']);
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

  it("deletes a running session once you say yes, tidying up only what you said yes to", async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { body: { offers: [{ url: 'pr/1', ask: 'Close #1?' }, { url: 'pr/2', ask: 'Close #2?' }] } };
    const { asked } = confirming(true, false, true);
    expect(await deleteAfterAsking(session(), 'Delete it?')).toBe(true);
    expect(asked).toEqual(['Delete it?', 'Close #1?', 'Close #2?']);
    expect(calls).toEqual(['GET /api/sessions/ab12/cleanup-offers', 'DELETE /api/sessions/ab12 {"tidy":["pr/2"]}']);
  });

  it('deletes an ended session without asking first', async () => {
    const { asked } = confirming();
    expect(await deleteAfterAsking(session({ exit: 0 }), 'Delete it?')).toBe(true);
    expect(asked).toEqual([]);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":[]}');
  });

  it('keeps a running session you said no to', async () => {
    confirming(false);
    expect(await deleteAfterAsking(session(), 'Delete it?')).toBe(false);
    expect(calls).toEqual([]);
  });

  it('deletes all the same when the offers cannot be had, and says what could not be tidied', async () => {
    answers['/api/sessions/ab12/cleanup-offers'] = { status: 500, body: { error: 'down' } };
    answers['/api/sessions/ab12'] = { body: { failed: ['pr/1'] } };
    const { said } = confirming(true);
    expect(await deleteAfterAsking(session(), 'Delete it?')).toBe(true);
    expect(calls.at(-1)).toBe('DELETE /api/sessions/ab12 {"tidy":[]}');
    expect(said).toEqual(['Not done:\npr/1']);
  });

  it('says why a session could not be deleted', async () => {
    answers['/api/sessions/ab12'] = { status: 404, body: { error: 'unknown session' } };
    const { said } = confirming();
    expect(await deleteAfterAsking(session({ exit: 0 }), 'Delete it?')).toBe(true);
    expect(said).toEqual(['unknown session']);
  });
});
