import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// The web server hands out dist/ as it is (drivers/web/server/nginx.conf), from a checkout the web driver: index.html for the pages, the rest by its path.
// `npm run dev` serves the pages itself and hands /api (and what plugins serve themselves) to the
// Python server, which only answers its own origin: the proxy says it is that origin.
const SERVER = 'http://127.0.0.1:8787';

// What the proxy's bypass is given of node's request and response (the page has no node types).
type Request = { headers: { origin?: string; host?: string }; url?: string; socket: { end(data: string): void } };
type Response = { statusCode: number; end(body: string): void };

// Whether a request is from the development server's own pages (SEC-76): no Origin, or the Origin of
// the loopback name and port it was asked by. Another site, or another port on localhost, is not.
export function ownOrigin(req: Request): boolean {
  const origin = req.headers.origin;
  if (origin === undefined) return true;
  const host = req.headers.host ?? '';
  const name = host.replace(/:\d+$/, '');
  return ['localhost', '127.0.0.1', '[::1]'].includes(name) && origin === `http://${host}`;
}

// The proxy's bypass: a request of another origin is answered 403 here and never passed on (a
// WebSocket's handshake too: its socket is the request's). A string ends Vite's handling of it.
export function refuseOtherOrigins(req: Request, res: Response | undefined): string | undefined {
  if (ownOrigin(req)) return undefined;
  if (res) {
    res.statusCode = 403;
    res.end('Forbidden: another origin (SEC-76)\n');
  } else {
    req.socket.end('HTTP/1.1 403 Forbidden\r\nConnection: close\r\nContent-Length: 0\r\n\r\n');
  }
  return req.url ?? '/';
}

const toServer = {
  target: SERVER, changeOrigin: true, ws: true, headers: { origin: SERVER }, bypass: refuseOtherOrigins,
};

// The plugins' and agents' page code (src/plugins.ts) lives in ../plugins/*/web and ../agents/*/web,
// outside this package: it reaches the page's own modules as @ui/…, and React from here.
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: { '@ui': decodeURIComponent(new URL('./src', import.meta.url).pathname) },
    dedupe: ['react', 'react-dom'],
  },
  server: {
    proxy: { '/api': toServer, '/plugins': toServer },
    fs: { allow: ['.', '../plugins', '../agents'] },
  },
});
