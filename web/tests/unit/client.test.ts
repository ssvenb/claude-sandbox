import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, del, message, post, put } from '@ui/api/client';

const server = (body: unknown, status = 200) => {
  const fetch = vi.fn(async (_path: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status }));
  vi.stubGlobal('fetch', fetch);
  return fetch;
};

describe('client', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('gives what the server answered', async () => {
    const fetch = server({ sessions: [] });
    expect(await api('/api/state')).toEqual({ sessions: [] });
    expect(fetch).toHaveBeenCalledWith('/api/state', undefined);
  });

  it("throws the server's error", async () => {
    server({ error: 'no such project' }, 404);
    await expect(api('/api/projects/x')).rejects.toThrow('no such project');
  });

  it('sends a body as JSON, and none when there is none', async () => {
    const fetch = server({});
    await post('/a', { n: 1 });
    await put('/b', [1]);
    await del('/c');
    expect(fetch.mock.calls).toEqual([
      ['/a', { method: 'POST', body: '{"n":1}', headers: { 'Content-Type': 'application/json' } }],
      ['/b', { method: 'PUT', body: '[1]', headers: { 'Content-Type': 'application/json' } }],
      ['/c', { method: 'DELETE' }],
    ]);
  });

  it('gives the message of whatever was thrown', () => {
    expect(message(new Error('broken'))).toBe('broken');
    expect(message('plain')).toBe('plain');
    expect(message(42)).toBe('42');
  });
});
