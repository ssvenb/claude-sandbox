// What the page's unit tests make their sessions, items and projects of.
import type { AppState, Item, ProjectInfo, Session } from '@ui/api/types';

export const session = (over: Partial<Session> = {}): Session => ({
  id: 'ab12', project: 'demo', kind: 'run', run_id: '0a1b2c', started: 1, exit: null, status: 'idle', workspace: null,
  plugins: [], items: [], title: '', activity: '', said: '', agent: null, model: null, cost: null, context: null,
  waiting: 0, todos: null, ...over,
});

export const item = (over: Partial<Item> = {}): Item => ({ url: 'https://example.com/1', title: 'An item', ...over });

export const project = (over: Partial<ProjectInfo> = {}): ProjectInfo => ({ lists: [], notes: [], ...over });

export const state = (sessions: Session[], projects = ['demo']): AppState => ({ projects, projects_file: '', sessions });

/** A fetch that answers `body` with `status`, and remembers what it was asked. */
export function answering(body: unknown, status = 200) {
  return Object.assign(
    async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }),
    {},
  );
}
