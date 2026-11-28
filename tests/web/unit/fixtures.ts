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


/** An EventSource (jsdom has none) the test speaks for: `sources` are those open, the latest last. */
export class FakeEventSource extends EventTarget {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSED = 2;
  static sources: FakeEventSource[] = [];
  readyState = FakeEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((e: MessageEvent<string>) => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    super();
    FakeEventSource.sources.push(this);
  }
  close() {
    this.readyState = FakeEventSource.CLOSED;
    FakeEventSource.sources = FakeEventSource.sources.filter(s => s !== this);
  }
  open() {
    this.readyState = FakeEventSource.OPEN;
    this.onopen?.();
  }
  send(data: unknown, event?: string) {
    const e = new MessageEvent(event ?? 'message', { data: typeof data === 'string' ? data : JSON.stringify(data) });
    if (event) this.dispatchEvent(e);
    else this.onmessage?.(e);
  }
  fail(closed: boolean) {
    this.readyState = closed ? FakeEventSource.CLOSED : FakeEventSource.CONNECTING;
    this.onerror?.();
  }
}
