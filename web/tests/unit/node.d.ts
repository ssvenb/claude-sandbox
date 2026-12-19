// What of Node the unit tests use, which vitest runs them in: the page's types have none of Node's.
declare module 'node:fs' {
  export function readFileSync(path: string, encoding: 'utf8'): string;
}
interface ImportMeta {
  /** The folder of the test's file (Node's, under vitest). */
  readonly dirname: string;
}
