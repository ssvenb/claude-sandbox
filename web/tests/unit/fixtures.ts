// What the page's unit tests make their sessions, items and projects of.
import type { AppState, Item, ProjectInfo, Session } from '@ui/api/types';

export const session = (over: Partial<Session> = {}): Session => ({
  id: 'ab12', project: 'demo', kind: 'run', run_id: '0a1b2c', role: '', started: 1, exit: null, status: 'idle', workspace: null,
  plugins: [], run_plugins: [], items: [], title: '', activity: '', said: '', agent: null, model: null, cost: null, context: null,
  waiting: 0, todos: null, ...over,
});

export const item = (over: Partial<Item> = {}): Item => ({ url: 'https://example.com/1', title: 'An item', ...over });

export const project = (over: Partial<ProjectInfo> = {}): ProjectInfo => ({ lists: [], notes: [], ...over });

export const state = (sessions: Session[], projects = ['demo'], groups: string[] = [], project_groups: Record<string, string> = {}): AppState =>
  ({ projects, groups, project_groups, roles: [], projects_file: '', sessions });


/** An EventSource (jsdom has none) the test speaks for: `sources` are those open, the latest last. */
export class FakeEventSource {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static sources: FakeEventSource[] = [];
  readyState = FakeEventSource.CONNECTING;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    FakeEventSource.sources.push(this);
  }
  close() {
    this.readyState = FakeEventSource.CLOSED;
    FakeEventSource.sources = FakeEventSource.sources.filter(s => s !== this);
  }
  send(data: unknown) {
    this.onmessage?.(new MessageEvent('message', { data: typeof data === 'string' ? data : JSON.stringify(data) }));
  }
  fail(closed: boolean) {
    this.readyState = closed ? FakeEventSource.CLOSED : FakeEventSource.CONNECTING;
    this.onerror?.();
  }
}

type Route = unknown | ((body: unknown) => unknown);

/** The server, as fetch sees it: what each `METHOD path` answers (an Error: that error, as a 500),
 *  and each call it had, with its body. Anything else is a 404. */
export function serve(routes: Record<string, Route>) {
  const calls: [string, unknown][] = [];
  const fetch = async (path: string, init?: RequestInit) => {
    const key = `${init?.method ?? 'GET'} ${path}`;
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body;
    calls.push([key, body]);
    const json = (data: unknown, status = 200) => new Response(JSON.stringify(data), { status });
    if (!(key in routes)) return json({ error: 'not found: ' + key }, 404);
    const route = routes[key];
    const answer = typeof route === 'function' ? await route(body) : route;
    if (answer instanceof Response) return answer.clone();  // an answer of its own status: a refusal (409)
    return answer instanceof Error ? json({ error: answer.message }, 500) : json(answer);
  };
  return { fetch, calls, routes };
}

/** The server's refusal of a start, as it answers one for a branch's demo another session holds (DEV-84). */
export const REFUSED = 'The demo of branch fix/x of demo is held by another session: run aaaaaa, role coder, “Fix it”. Stop that session first, or start this one on another branch.';
export const refusal = (message = REFUSED) => new Response(JSON.stringify({ error: message }), { status: 409 });
