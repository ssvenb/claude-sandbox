// The page's unit tests: tests/web/unit/*.test.ts, beside the server's, and the plugins' and agents'
// page code's (tests/plugins/unit, tests/agents/unit), run from here so they import the page's
// modules (as @ui/…) and its packages as the page does.
import { defineConfig, mergeConfig } from 'vitest/config';
import vite from './vite.config.ts';

const here = (path: string) => decodeURIComponent(new URL(path, import.meta.url).pathname);

export default mergeConfig(vite, defineConfig({
  // The packages are found here, not beside the tests, which have no node_modules of their own.
  resolve: { alias: [{ find: /^(react|react-dom|@testing-library\/[^/]+)(\/.*)?$/, replacement: here('node_modules/$1$2') }] },
  test: {
    root: '..',
    include: ['tests/web/unit/**/*.test.{ts,tsx}', 'tests/{plugins,agents}/unit/**/*.test.{ts,tsx}'],
    environment: 'jsdom',
    setupFiles: [here('vitest.setup.ts')],
    testTimeout: 20000,  // a small machine, shared
  },
}));
