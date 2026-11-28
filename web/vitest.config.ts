// The page's unit tests: tests/web/unit/*.test.ts, beside the server's, run from here so they
// import the page's modules (as @ui/…) and its packages as the page does.
import { defineConfig, mergeConfig } from 'vitest/config';
import vite from './vite.config.ts';

export default mergeConfig(vite, defineConfig({
  test: { root: '..', include: ['tests/web/unit/**/*.test.{ts,tsx}'], environment: 'jsdom' },
}));
