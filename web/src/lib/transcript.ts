// A session's conversation, as its events left it. The events (api/events.ts) are kept as records,
// a column of them; each record carries a version that goes up whenever it, or anything inside
// it, changes, so drawing the page again redraws only what changed (see components/chat/Entry).
import type { AgentInfo, Answers, AskEvent, BackgroundTask, ChatEvent, PlanItem, Snapshot, ToolInput } from '../api/events';
import type { Picture, Session, SessionStatus } from '../api/types';

interface Base {
  key: number;
  /** Goes up whenever the record, or anything inside it, changes. */
  v: number;
  /** What holds it: the subagent call it belongs to, or the box a tool call is in. */
  up: ToolRecord | ToolsRecord | null;
}
export interface YouRecord extends Base {
  kind: 'you'; text: string; images?: Picture[]; files?: string[];
  /** The agent does not have it yet; since when, as this page knows (0: it waited already when the page came). */
  queued: boolean; since?: number;
  /** The session ended before the agent had it. */
  undelivered?: boolean;
  /** The page's own name for a message it sent: the server's event for it says so. */
  nonce?: string;
  /** On its way to the server, shown already. */
  sending?: boolean;
  /** Why it could not be sent, if it could not. */
  failed?: string;
}
export interface SayRecord extends Base { kind: 'say'; text: string; streaming: boolean }
export interface ThinkRecord extends Base { kind: 'think'; text: string; streaming: boolean }
/** A run of tool calls, in one box. */
export interface ToolsRecord extends Base { kind: 'tools'; list: ToolRecord[] }
export interface ToolRecord extends Base {
  kind: 'tool';
  /** The call's id, as the agent gave it. */
  call: string;
  name?: string;
  title?: string;
  input?: ToolInput;
  /** What a subagent said and did, inside the call that started it. */
  kids: Entry[];
  out: string;
  took: string;
  progress: string;
  done: boolean;
  error: boolean;
  /** The task the call waits on, while it can be sent to the background or stopped. */
  task?: string;
}
export interface AskRecord extends Base { kind: 'ask'; e: AskEvent; settled: boolean; answers?: Answers }
export interface TurnRecord extends Base { kind: 'turn'; text: string }
export interface NoteRecord extends Base { kind: 'note'; level: string; text: string }
export interface OverRecord extends Base { kind: 'over'; code: number; runId: string | null }

/** A record of the column. */
export type Entry = YouRecord | SayRecord | ThinkRecord | ToolsRecord | AskRecord | TurnRecord | NoteRecord | OverRecord;
type AnyRecord = Entry | ToolRecord;
type Block = SayRecord | ThinkRecord;
type Fields<R extends AnyRecord> = Omit<R, keyof Base | 'kind'> & { up?: Base['up'] };

/** The sandbox's own output while it starts: all of it, and its last line. */
export interface Boot {
  text: string;
  last: string;
}

const minutes = (seconds: number): string => `${Math.floor(seconds / 60)} min ${seconds % 60} s`;

// Something in a record changed: it, and whatever holds it, draw again.
function touch(r: AnyRecord | null): void {
  for (let at: AnyRecord | null = r; at; at = at.up) at.v++;
}

export class Transcript {
  session: Session | null = null;
  info: AgentInfo = {};
  /** A model or effort picked here, until the agent says it took it. */
  chosen: { model?: string; effort?: string } = {};
  status: SessionStatus = 'starting';
  ready = false;
  /** Its exit status, once it is over. */
  over: number | null = null;
  log: Entry[] = [];
  boot: Boot | null = null;
  todos: PlanItem[] | null = null;
  tasks: BackgroundTask[] = [];
  /** Something came that the reader should see (their own message, a question): the column
   *  follows its newest line again, wherever it was scrolled to. */
  wantsFollow = false;
  /** Its side chats, by id: each a conversation of its own, about this one. */
  sides = new Map<string, Transcript>();
  /** What it was first asked: a side chat is called that. */
  title = '';

  private blocks = new Map<string, Block>();
  private tools = new Map<string, ToolRecord>();
  private asks = new Map<string, AskRecord>();
  private users = new Map<string, YouRecord>();
  /** What this page sent, by nonce, until the server has it: shown from the moment it was sent. */
  private outbox = new Map<string, YouRecord>();
  /** Since when each message that waits does, by its id: a stream that reconnects draws the column anew. */
  private waits = new Map<string, number>();
  private restoring = false;
  private uid = 0;

  /** The whole session from nothing: on opening the page, and whenever the stream reconnects. */
  restore(snap: Snapshot): void {
    this.log = [];
    this.blocks.clear();
    this.tools.clear();
    this.asks.clear();
    this.users.clear();
    const unsent = [...this.outbox.values()];
    this.boot = null;
    this.over = null;
    this.session = snap.session;
    this.info = { ...snap.info };
    this.ready = snap.ready;
    this.status = snap.status;
    this.bootLine('');
    this.restoring = true;
    for (const e of snap.events) this.handle(e);
    this.restoring = false;
    for (const b of this.blocks.values()) b.streaming = false;
    // What is still on its way, or could not go, stays at the end: the server knows nothing of it yet.
    for (const r of unsent) if (this.outbox.get(r.nonce!) === r) { r.up = null; this.log.push(r); touch(r); }
    this.todos = snap.todos;
    this.tasks = snap.tasks ?? [];
    this.wantsFollow = true;
    this.sides.clear();
    for (const s of snap.sides ?? []) {
      const side = this.side(s.id);
      for (const e of s.events) side.handle({ ...e, side: undefined });
      side.settleBlocks();
      side.status = s.state;
    }
  }

  private side(id: string): Transcript {
    let side = this.sides.get(id);
    if (!side) {
      side = new Transcript();
      side.status = 'idle';
      this.sides.set(id, side);
    }
    return side;
  }

  handle(e: ChatEvent): void {
    if (e.side !== undefined) {
      if (e.type === 'side-closed') this.sides.delete(e.side);
      else this.side(e.side).handle({ ...e, side: undefined });
      return;
    }
    switch (e.type) {
      case 'boot': this.bootLine(e.text); break;
      case 'hello': this.info.agent = e.agent; break;
      case 'ready': { const { type: _, ...info } = e; Object.assign(this.info, info); this.ready = true; break; }
      case 'user': this.user(e); break;
      case 'sent': this.sent(e.id); break;
      case 'undelivered': this.undelivered(e.id); break;
      case 'text': this.block(e, false); break;
      case 'delta': this.block(e, true); break;
      case 'tool': this.settleBlocks(); this.tool(e); break;
      case 'result': this.result(e); break;
      case 'progress': this.progress(e); break;
      case 'foreground': { const t = this.tools.get(e.id); if (t && !t.done) { t.task = e.task; touch(t); } break; }
      case 'ask': this.settleBlocks(); this.ask(e); break;
      case 'asked': { const a = this.asks.get(e.id); if (a && !a.settled) this.settled(a, a.e.answers); break; }
      case 'turn': this.settleBlocks(); this.turn(e); break;
      case 'notice': this.place(this.record<NoteRecord>('note', { level: e.level || 'info', text: e.text })); break;
      case 'status': this.status = e.state; if (e.state !== 'working') this.settleBlocks(); break;
      case 'model': this.info.model = e.id; delete this.chosen.model; break;
      case 'effort': this.info.effort = e.level; delete this.chosen.effort; break;
      case 'todos': this.todos = e.items; break;
      case 'tasks': this.tasks = e.items ?? []; break;
      case 'side-closed': break;
      case 'exit':
        this.tasks = [];
        this.settleBlocks();
        this.ended(e.code);
        for (const side of this.sides.values()) { side.status = 'idle'; side.settleBlocks(); side.finish(true); }
        break;
    }
  }

  /** Its tool calls, subagents' too, in the conversation's order (WEB-282): what went in and what
   *  came back of each. */
  toolCalls(): { id: string; name?: string; input?: ToolInput; output: string; error: boolean; done: boolean }[] {
    return [...this.tools.values()].map(t => ({ id: t.call, name: t.name, input: t.input, output: t.out, error: t.error, done: t.done }));
  }

  /** The answer given here to a question, shown in its place once it is settled. */
  answered(id: string, answers: Answers): void {
    const a = this.asks.get(id);
    if (a) { a.e.answers = answers; touch(a); }
  }

  private record<R extends AnyRecord>(kind: R['kind'], fields: Fields<R>): R {
    return { kind, key: ++this.uid, v: 0, up: null, ...fields } as unknown as R;
  }

  // Where an event's record goes: inside the subagent call it belongs to, else at the column's end.
  private place<R extends Entry>(r: R, parent?: string): R {
    const t = (parent !== undefined && this.tools.get(parent)) || null;
    r.up = t;
    (t ? t.kids : this.log).push(r);
    touch(t);
    return r;
  }

  private bootLine(text: string): void {
    this.boot ??= { text: '', last: '' };
    if (text) {
      this.boot.text += text + '\n';
      this.boot.last = text.split('\n').filter(Boolean).pop() ?? '';
    }
  }

  /** A message this page sends: in the column at once, turning until the server has it. */
  outgoing(nonce: string, text: string, images: Picture[], files: string[]): void {
    const r = this.place(this.record<YouRecord>('you', {
      text, images: images.length ? images : undefined, files: files.length ? files : undefined, queued: false, nonce, sending: true }));
    this.outbox.set(nonce, r);
    this.wantsFollow = true;
  }

  /** It could not be sent (`why`), or is on its way again (null). */
  sendFailed(nonce: string, why: string | null): void {
    const r = this.outbox.get(nonce);
    if (!r) return;
    r.sending = why === null;
    r.failed = why ?? undefined;
    touch(r);
  }

  /** A message that could not be sent, taken out of the column (to be written again). */
  unsend(nonce: string): void {
    const r = this.outbox.get(nonce);
    if (!r || r.sending) return;
    this.outbox.delete(nonce);
    const at = this.log.indexOf(r);
    if (at >= 0) this.log.splice(at, 1);
  }

  /** A message that waited for the agent has reached it: it goes after whatever came meanwhile
   *  (what a resumed run replayed while it booted) and before what still waits, as the server keeps it. */
  private sent(id: string): void {
    const r = this.users.get(id);
    if (!r) return;
    r.queued = false;
    this.waits.delete(id);
    if (this.log.includes(r)) {
      const waits = (e: Entry) => e !== r && e.kind === 'you' && (e.queued || !!e.sending || e.failed !== undefined);
      this.log = [...this.log.filter(e => e !== r && !waits(e)), r, ...this.log.filter(waits)];
    }
    touch(r);
  }

  /** The session ends, and the agent never had it: the run's next session gets it. */
  private undelivered(id: string): void {
    const r = this.users.get(id);
    if (!r) return;
    r.queued = false;
    r.undelivered = true;
    this.waits.delete(id);
    touch(r);
  }

  private waiting(e: { id?: string; queued?: boolean }): Pick<YouRecord, 'queued' | 'since'> {
    if (!e.queued) return { queued: false, since: undefined };
    const since = (e.id !== undefined ? this.waits.get(e.id) : undefined) ?? (this.restoring ? 0 : Date.now());
    if (e.id !== undefined) this.waits.set(e.id, since);
    return { queued: true, since };
  }

  private user(e: Extract<ChatEvent, { type: 'user' }>): void {
    // It is called what it was first asked.
    this.title ||= e.text.replace(/\s+/g, ' ').slice(0, 140) || (e.files?.length ? 'File' : 'Image');
    if (this.session && !this.session.title) this.session.title = this.title;
    // A message of this page's, already shown: the server has it now.
    const mine = e.nonce !== undefined ? this.outbox.get(e.nonce) : undefined;
    if (mine) this.outbox.delete(e.nonce!);
    if (mine && !this.restoring) {  // (a restore draws the column anew: the server's event takes its place)
      Object.assign(mine, { images: e.images ?? mine.images, files: e.files ?? mine.files, ...this.waiting(e), sending: false, failed: undefined });
      if (e.id) this.users.set(e.id, mine);
      touch(mine);
      return;
    }
    const r = this.place(this.record<YouRecord>('you', { text: e.text, images: e.images, files: e.files, ...this.waiting(e), undelivered: e.undelivered }));
    if (e.id) this.users.set(e.id, r);
    this.wantsFollow = true;
  }

  // A block streams until its whole text comes, or until anything else does: not every block gets
  // its whole text sent (thinking may come only as a stream), and it must not turn for ever.
  private settleBlocks(except?: Block): void {
    for (const b of this.blocks.values()) if (b.streaming && b !== except) { b.streaming = false; touch(b); }
  }

  private block(e: Extract<ChatEvent, { type: 'text' | 'delta' }>, streaming: boolean): void {
    let b = this.blocks.get(e.id);
    if (!b) {
      b = this.place(this.record<Block>(e.kind === 'thinking' ? 'think' : 'say', { text: '', streaming }), e.parent);
      this.blocks.set(e.id, b);
    }
    this.settleBlocks(b);
    b.text = streaming ? b.text + e.text : e.text;
    b.streaming = streaming;
    touch(b);
  }

  private tool(e: Extract<ChatEvent, { type: 'tool' }>): void {
    let t = this.tools.get(e.id);
    if (!t) {
      const into = (e.parent !== undefined && this.tools.get(e.parent)?.kids) || this.log;
      let box = into[into.length - 1];
      if (box?.kind !== 'tools') box = this.place(this.record<ToolsRecord>('tools', { list: [] }), e.parent);
      t = this.record<ToolRecord>('tool', { up: box, call: e.id, kids: [], out: '', took: '', progress: '', done: false, error: false });
      box.list.push(t);
      this.tools.set(e.id, t);
    }
    Object.assign(t, { name: e.name ?? t.name, title: e.title ?? t.title, input: e.input ?? t.input, progress: '' });
    if (e.done !== undefined || e.output !== undefined) this.result(e);
    else touch(t);
  }

  private result(e: { id: string; output?: unknown; error?: boolean; done?: boolean; partial?: boolean }): void {
    const t = this.tools.get(e.id);
    if (!t) return;
    t.done = e.done ?? !e.partial;
    if (t.done) t.task = undefined;
    t.error = !!e.error;
    t.out = String(e.output ?? '').replace(/\s+$/, '');
    touch(t);
  }

  private progress(e: Extract<ChatEvent, { type: 'progress' }>): void {
    const t = this.tools.get(e.id);
    if (!t || t.done) return;
    if (e.seconds) t.took = e.seconds >= 60 ? minutes(e.seconds) : `${e.seconds} s`;
    if (e.text) t.progress = e.text;
    touch(t);
  }

  // Nothing still runs once a turn, or the session, is over.
  private finish(error = false): void {
    for (const t of this.tools.values()) if (!t.done) { t.done = true; t.task = undefined; t.error ||= error; touch(t); }
  }

  private ask(e: AskEvent): void {
    const a = this.place(this.record<AskRecord>('ask', { e, settled: false }));
    this.asks.set(e.id, a);
    if (e.done || e.answers !== undefined) this.settled(a, e.answers);
    else this.wantsFollow = true;
  }

  private settled(a: AskRecord, answers: Answers | undefined): void {
    a.settled = true;
    a.answers = answers;
    touch(a);
  }

  private turn(e: Extract<ChatEvent, { type: 'turn' }>): void {
    const parts: string[] = [];
    if (e.duration) {
      parts.push(e.duration >= 60000 ? `${Math.floor(e.duration / 60000)} min ${Math.round((e.duration % 60000) / 1000)} s`
        : `${Math.max(1, Math.round(e.duration / 1000))} s`);
    }
    if (typeof e.cost === 'number') parts.push(`$${e.cost.toFixed(2)}`);
    if (e.context?.max) parts.push(`${Math.round((100 * e.context.used) / e.context.max)}% context`);
    if (e.error) this.place(this.record<NoteRecord>('note', { level: 'error', text: e.error }));
    if (parts.length) this.place(this.record<TurnRecord>('turn', { text: parts.join(' · ') }));
    this.finish();
  }

  private ended(code: number): void {
    this.over = code;
    this.finish(true);
    this.place(this.record<OverRecord>('over', { code, runId: this.session?.run_id ?? null }));
  }
}
