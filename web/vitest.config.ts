// The page's unit tests (tests/unit/*.test.ts) and those of the plugins' and agents' page code
// (plugins/*/tests/unit, agents/*/tests/unit), run from here so they import the page's
// modules (as @ui/…) and its packages as the page does.
import { defineConfig, mergeConfig } from 'vitest/config';
import vite from './vite.config';

const here = (path: string) => decodeURIComponent(new URL(path, import.meta.url).pathname);

export default mergeConfig(vite, defineConfig({
  // The packages are found here, also for the plugins' and agents' tests, which have no node_modules.
  // What the pages' tests and theirs share is @testing/….
  resolve: { alias: [{ find: /^@testing\/(.*)$/, replacement: here('../tests/support/pages/$1') }, { find: /^(react|react-dom|@testing-library\/[^/]+)(\/.*)?$/, replacement: here('node_modules/$1$2') }] },
  test: {
    root: '..',
    include: ['web/tests/unit/**/*.test.{ts,tsx}', '{plugins,agents}/*/tests/unit/**/*.test.{ts,tsx}'],
    environment: 'jsdom',
    setupFiles: [here('vitest.setup.ts')],
    testTimeout: 20000,  // a small machine, shared
  },
}));
