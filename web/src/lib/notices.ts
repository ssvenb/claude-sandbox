// What the web UI asks and says in the page itself, never in a browser popup (alert, confirm,
// prompt): a question that waits for a yes or a no, and a message that does not wait. Both go
// into one list, which <Notices /> shows. Several hosts may be mounted at once (the page's, and
// the settings window's while it is open: a modal dialog makes the page under it inert); the one
// mounted last shows them all.

/** Something the UI asks: `answer` gets the reply. */
export interface Question {
  kind: 'ask';
  id: number;
  text: string;
  /** The yes button's word, e.g. "Delete". */
  yes: string;
  /** The no button's word. */
  no: string;
  /** A yes that destroys something: its button in the failure colour. */
  danger: boolean;
  answer: (yes: boolean) => void;
}
/** Something the UI asks with options of its own besides its no (the delete dialog, WEB-294):
 *  `answer` gets the option picked, or null for the no. */
export interface Choice {
  kind: 'choose';
  id: number;
  text: string;
  /** The options' labels, in order; the first has the focus. */
  options: string[];
  /** The no button's word. */
  no: string;
  answer: (picked: string | null) => void;
}
/** Something the UI says: an error stays until dismissed, information goes after a while. */
export interface Message {
  kind: 'error' | 'info';
  id: number;
  text: string;
}
export type Notice = Question | Choice | Message;

/** How long information stays on screen; an error stays until it is dismissed. */
export const INFO_FOR = 6000;

interface State { notices: Notice[]; host: number | undefined }
let state: State = { notices: [], host: undefined };
let hosts: number[] = [];
let ids = 0;
const listeners = new Set<() => void>();

function set(next: Partial<State>) {
  state = { ...state, ...next };
  listeners.forEach(l => l());
}

export const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};
export const snapshot = () => state;

/** Registers a host; the one registered last shows the notices. Returns its unregistering. */
export function host(): { id: number; leave: () => void } {
  const id = ++ids;
  hosts = [...hosts, id];
  set({ host: id });
  return { id, leave: () => { hosts = hosts.filter(h => h !== id); set({ host: hosts.at(-1) }); } };
}

/** A question's answers where a yes deletes something. */
export const DELETE = { yes: 'Delete', danger: true };

/** Takes a notice off the list (a question as answered no). */
export function dismiss(id: number) {
  const n = state.notices.find(n => n.id === id);
  if (!n) return;
  set({ notices: state.notices.filter(x => x !== n) });
  if (n.kind === 'ask') n.answer(false);
  if (n.kind === 'choose') n.answer(null);
}

/** Asks `text` in the page: resolves true on its yes, false on its no (or Escape). */
export function ask(text: string, { yes = 'Yes', no = 'Cancel', danger = false }: { yes?: string; no?: string; danger?: boolean } = {}): Promise<boolean> {
  return new Promise(resolve => {
    const id = ++ids;
    const answer = (y: boolean) => {
      set({ notices: state.notices.filter(n => n.id !== id) });
      resolve(y);
    };
    set({ notices: [...state.notices, { kind: 'ask', id, text, yes, no, danger, answer }] });
  });
}

/** Asks `text` in the page with `options` and a no: resolves to the option picked, or null on the
 *  no (or Escape). */
export function choose(text: string, options: string[], { no = 'Cancel' }: { no?: string } = {}): Promise<string | null> {
  return new Promise(resolve => {
    const id = ++ids;
    const answer = (picked: string | null) => {
      set({ notices: state.notices.filter(n => n.id !== id) });
      resolve(picked);
    };
    set({ notices: [...state.notices, { kind: 'choose', id, text, options, no, answer }] });
  });
}

/** Says `text` in the page, without waiting for anyone. */
export function notify(text: string, kind: 'error' | 'info' = 'error') {
  const id = ++ids;
  set({ notices: [...state.notices, { kind, id, text }] });
  if (kind === 'info') setTimeout(() => dismiss(id), INFO_FOR);
}
