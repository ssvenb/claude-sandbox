// vite.config.ts: the development server passes /api and /plugins on only from its own origin (SEC-76).
import { describe, expect, it, vi } from 'vitest';
import { ownOrigin, refuseOtherOrigins } from '../../vite.config';

const request = (host: string, origin?: string) => ({
  headers: { host, ...(origin === undefined ? {} : { origin }) }, url: '/api/state', socket: { end: vi.fn() },
});

describe('ownOrigin', () => {
  it('takes no Origin and the loopback name and port it was asked by', () => {
    expect(ownOrigin(request('localhost:5173'))).toBe(true);
    expect(ownOrigin(request('localhost:5173', 'http://localhost:5173'))).toBe(true);
    expect(ownOrigin(request('127.0.0.1:5173', 'http://127.0.0.1:5173'))).toBe(true);
    expect(ownOrigin(request('[::1]:5173', 'http://[::1]:5173'))).toBe(true);
  });

  it('refuses another site, another port on localhost, and a name that is not loopback', () => {
    expect(ownOrigin(request('localhost:5173', 'http://evil.example'))).toBe(false);
    expect(ownOrigin(request('localhost:5173', 'http://localhost:8080'))).toBe(false);
    expect(ownOrigin(request('localhost:5173', 'null'))).toBe(false);
    expect(ownOrigin(request('evil.example:5173', 'http://evil.example:5173'))).toBe(false);
  });
});

describe('refuseOtherOrigins', () => {
  it('lets its own origin through to the proxy', () => {
    expect(refuseOtherOrigins(request('localhost:5173', 'http://localhost:5173'), undefined)).toBeUndefined();
  });

  it('answers another origin 403 itself, over HTTP and on a WebSocket handshake', () => {
    const res = { statusCode: 200, end: vi.fn() };
    expect(refuseOtherOrigins(request('localhost:5173', 'http://evil.example'), res)).toBe('/api/state');
    expect(res.statusCode).toBe(403);
    expect(res.end).toHaveBeenCalled();
    const ws = request('localhost:5173', 'http://evil.example');
    expect(refuseOtherOrigins(ws, undefined)).toBe('/api/state');
    expect(ws.socket.end).toHaveBeenCalledWith(expect.stringMatching(/^HTTP\/1\.1 403 /));
  });
});
