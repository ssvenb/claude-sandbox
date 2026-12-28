import { describe, expect, it } from 'vitest';
import type { ChatEvent, Snapshot } from '@ui/api/events';
import { Transcript, type AskRecord, type SayRecord, type ToolRecord, type ToolsRecord, type YouRecord } from '@ui/lib/transcript';
import { session } from '@testing/fixtures';

const fed = (...events: ChatEvent[]) => {
  const t = new Transcript();
  for (const e of events) t.handle(e);
  return t;
};
const kinds = (t: Transcript) => t.log.map(r => r.kind);
const snapshot = (over: Partial<Snapshot> = {}): Snapshot =>
  ({ type: 'snapshot', events: [], info: {}, todos: null, ready: true, status: 'idle', session: session(), ...over });
const toolOf = (t: Transcript, k = 0) => (t.log[k] as ToolsRecord).list;

describe('transcript', () => {
  it("keeps the sandbox's output while it starts, and its last line", () => {
    const t = fed({ type: 'boot', text: 'pulling image' }, { type: 'boot', text: 'starting\nready\n' });
    expect(t.boot).toEqual({ text: 'pulling image\nstarting\nready\n\n', last: 'ready' });
  });

  it('learns about the agent once it says hello, and once it is ready', () => {
    const t = fed({ type: 'hello', agent: 'an-agent' }, { type: 'ready', model: 'opus', commands: [{ name: 'compact' }] });
    expect(t.info).toEqual({ agent: 'an-agent', model: 'opus', commands: [{ name: 'compact' }] });
    expect(t.ready).toBe(true);
  });

  it("is titled by the first message, on one line", () => {
    const t = fed({ type: 'user', text: 'Fix\n  the   login' }, { type: 'user', text: 'and then this' });
    expect(t.title).toBe('Fix the login');
    expect(fed({ type: 'user', text: '', images: [{ type: 'image/png', data: '' }] }).title).toBe('Image');
    expect(fed({ type: 'user', text: '', files: ['a.txt'] }).title).toBe('File');
  });

  it("gives an untitled session the first message's title", () => {
    const t = new Transcript();
    t.session = session({ title: '' });
    t.handle({ type: 'user', text: 'Hello' });
    expect(t.session.title).toBe('Hello');
  });

  it('streams a block of text until its whole text comes', () => {
    const t = fed({ type: 'delta', id: 'b', text: 'Hel' }, { type: 'delta', id: 'b', text: 'lo' });
    const say = t.log[0] as SayRecord;
    expect(say).toMatchObject({ kind: 'say', text: 'Hello', streaming: true });
    t.handle({ type: 'text', id: 'b', text: 'Hello!' });
    expect(say).toMatchObject({ text: 'Hello!', streaming: false });
  });

  it('keeps thinking apart from what is said', () => {
    expect(kinds(fed({ type: 'delta', id: 'a', kind: 'thinking', text: 'hmm' }, { type: 'text', id: 'b', text: 'Yes' }))).toEqual(['think', 'say']);
  });

  it('stops a block turning once anything else comes', () => {
    const t = fed({ type: 'delta', id: 'a', kind: 'thinking', text: 'hmm' }, { type: 'delta', id: 'b', text: 'So' });
    expect(t.log.map(r => (r as SayRecord).streaming)).toEqual([false, true]);
    t.handle({ type: 'tool', id: 'c', name: 'Bash' });
    expect((t.log[1] as SayRecord).streaming).toBe(false);
    const u = fed({ type: 'delta', id: 'a', text: 'x' }, { type: 'status', state: 'idle' });
    expect((u.log[0] as SayRecord).streaming).toBe(false);
  });

  it('puts a run of tool calls in one box, and a new box after something else', () => {
    const t = fed(
      { type: 'tool', id: '1', name: 'Read' }, { type: 'tool', id: '2', name: 'Bash' },
      { type: 'text', id: 't', text: 'Now' }, { type: 'tool', id: '3', name: 'Edit' });
    expect(kinds(t)).toEqual(['tools', 'say', 'tools']);
    expect(toolOf(t).map(c => c.call)).toEqual(['1', '2']);
  });

  it("fills a call in as it goes: its input, its progress, then its output", () => {
    const t = fed({ type: 'tool', id: '1', name: 'Bash' }, { type: 'tool', id: '1', input: { command: 'make' } },
      { type: 'progress', id: '1', seconds: 75, text: 'compiling' });
    const call = toolOf(t)[0]!;
    expect(call).toMatchObject({ name: 'Bash', input: { command: 'make' }, took: '1 min 15 s', progress: 'compiling', done: false });
    t.handle({ type: 'progress', id: '1', seconds: 5 });
    expect(call.took).toBe('5 s');
    t.handle({ type: 'result', id: '1', output: 'built\n\n', error: true });
    expect(call).toMatchObject({ out: 'built', done: true, error: true });
    t.handle({ type: 'progress', id: '1', seconds: 99 });
    expect(call.took).toBe('5 s');
  });

  it('takes a partial result as not done, and a call with its output as done', () => {
    const t = fed({ type: 'tool', id: '1', name: 'Bash' }, { type: 'result', id: '1', output: 'half', partial: true });
    expect(toolOf(t)[0]).toMatchObject({ out: 'half', done: false });
    const u = fed({ type: 'tool', id: '1', name: 'Read', output: 'text' });
    expect(toolOf(u)[0]).toMatchObject({ out: 'text', done: true });
  });

  it('ignores what comes for a call it does not know', () => {
    const t = fed({ type: 'result', id: 'x', output: 'o' }, { type: 'progress', id: 'x', seconds: 1 }, { type: 'foreground', id: 'x', task: 't' });
    expect(t.log).toEqual([]);
  });

  it('offers the task a call waits on until the call is done', () => {
    const t = fed({ type: 'tool', id: '1', name: 'Bash' }, { type: 'foreground', id: '1', task: 'shell-1' });
    const call = toolOf(t)[0]!;
    expect(call.task).toBe('shell-1');
    t.handle({ type: 'result', id: '1', output: '' });
    expect(call.task).toBeUndefined();
    t.handle({ type: 'foreground', id: '1', task: 'shell-2' });
    expect(call.task).toBeUndefined();
  });

  it("puts what a subagent said and did inside the call that started it", () => {
    const t = fed({ type: 'tool', id: 'task', name: 'Task' }, { type: 'text', id: 'k', text: 'Looking', parent: 'task' },
      { type: 'tool', id: 'inner', name: 'Grep', parent: 'task' });
    expect(kinds(t)).toEqual(['tools']);
    const task = toolOf(t)[0]!;
    expect(task.kids.map(k => k.kind)).toEqual(['say', 'tools']);
    expect((task.kids[1] as ToolsRecord).list[0]!.call).toBe('inner');
  });

  it("marks a record, and what holds it, as changed", () => {
    const t = fed({ type: 'tool', id: 'task', name: 'Task' }, { type: 'tool', id: 'inner', name: 'Grep', parent: 'task' });
    const box = t.log[0] as ToolsRecord, task = box.list[0]!, inner = (task.kids[0] as ToolsRecord).list[0]!;
    const before = [box.v, task.v, inner.v];
    t.handle({ type: 'result', id: 'inner', output: 'found' });
    expect([box.v, task.v, inner.v].map((v, k) => v - before[k]!)).toEqual([1, 1, 1]);
  });

  it('sums a turn up in its time, cost and context, and ends its calls', () => {
    const t = fed({ type: 'tool', id: '1', name: 'Bash' }, { type: 'turn', duration: 125000, cost: 0.123, context: { used: 50, max: 200 } });
    expect(t.log.at(-1)).toMatchObject({ kind: 'turn', text: '2 min 5 s · $0.12 · 25% context' });
    expect(toolOf(t)[0]).toMatchObject({ done: true, error: false });
    expect(fed({ type: 'turn', duration: 200 }).log[0]).toMatchObject({ text: '1 s' });
    expect(fed({ type: 'turn' }).log).toEqual([]);
  });

  it("notes a turn's error", () => {
    expect(fed({ type: 'turn', error: 'rate limited' }).log).toMatchObject([{ kind: 'note', level: 'error', text: 'rate limited' }]);
    expect(fed({ type: 'notice', text: 'compacted' }).log).toMatchObject([{ kind: 'note', level: 'info', text: 'compacted' }]);
  });

  it('settles a question once it is answered, and follows to a new one', () => {
    const t = fed({ type: 'ask', id: 'q', questions: [{ question: 'Which?', options: [{ label: 'A' }] }] });
    const ask = t.log[0] as AskRecord;
    expect(ask.settled).toBe(false);
    expect(t.wantsFollow).toBe(true);
    t.answered('q', { 'Which?': 'A' });
    t.handle({ type: 'asked', id: 'q' });
    expect(ask).toMatchObject({ settled: true, answers: { 'Which?': 'A' } });
  });

  it('takes a question that came answered as settled', () => {
    const t = fed({ type: 'ask', id: 'q', questions: [], answers: null });
    expect(t.log[0]).toMatchObject({ settled: true, answers: null });
  });

  it('follows the status, the model, the effort, the plan and the tasks', () => {
    const t = new Transcript();
    t.chosen = { model: 'sonnet', effort: 'low' };
    t.handle({ type: 'status', state: 'question' });
    t.handle({ type: 'model', id: 'opus' });
    t.handle({ type: 'effort', level: 'high' });
    t.handle({ type: 'todos', items: [{ text: 'a', status: 'done' }] });
    t.handle({ type: 'tasks', items: [{ id: 't' }] });
    expect([t.status, t.info.model, t.info.effort, t.chosen, t.todos, t.tasks])
      .toEqual(['question', 'opus', 'high', {}, [{ text: 'a', status: 'done' }], [{ id: 't' }]]);
    t.handle({ type: 'tasks' });
    expect(t.tasks).toEqual([]);
  });

  it("ends with the session: its calls as failed, its tasks gone, and a line saying how", () => {
    const t = new Transcript();
    t.session = session({ run_id: 'r1' });
    t.handle({ type: 'tool', id: '1', name: 'Bash' });
    t.handle({ type: 'tasks', items: [{ id: 't' }] });
    t.handle({ type: 'exit', code: 137 });
    expect(t.over).toBe(137);
    expect(t.tasks).toEqual([]);
    expect(toolOf(t)[0]).toMatchObject({ done: true, error: true });
    expect(t.log.at(-1)).toMatchObject({ kind: 'over', code: 137, runId: 'r1' });
  });

  describe('messages', () => {
    it('moves a queued message after what came meanwhile once it reaches the agent', () => {
      const t = fed({ type: 'user', id: 'u', text: 'Next', queued: true }, { type: 'text', id: 'replay', text: 'earlier' });
      expect((t.log[0] as YouRecord).queued).toBe(true);
      t.handle({ type: 'sent', id: 'u' });
      expect(t.log.map(r => r.kind)).toEqual(['say', 'you']);
      expect((t.log[1] as YouRecord).queued).toBe(false);
    });

    it('puts a message the agent has before those that still wait, and one this page is sending', () => {
      const t = fed({ type: 'user', id: 'u1', text: 'one', queued: true }, { type: 'user', id: 'u2', text: 'two', queued: true }, { type: 'text', id: 'a', text: 'said' });
      t.outgoing('n3', 'three', [], []);
      t.handle({ type: 'sent', id: 'u1' });
      expect(t.log.map(r => (r as YouRecord).text)).toEqual(['said', 'one', 'two', 'three']);
      t.handle({ type: 'sent', id: 'u2' });
      expect(t.log.map(r => (r as YouRecord).text)).toEqual(['said', 'one', 'two', 'three']);
    });

    it('knows since when a message waits, also once the stream came back, and of one there before the page that it does', () => {
      const t = fed({ type: 'user', id: 'u1', text: 'one', queued: true });
      const since = (t.log[0] as YouRecord).since!;
      expect(Math.abs(Date.now() - since)).toBeLessThan(5000);
      t.restore(snapshot({ events: [{ type: 'user', id: 'u0', text: 'before', queued: true }, { type: 'user', id: 'u1', text: 'one', queued: true }] }));
      expect(t.log.map(r => (r as YouRecord).since)).toEqual([0, since]);
    });

    it('marks what the session ended without', () => {
      const t = fed({ type: 'user', id: 'u1', text: 'one', queued: true }, { type: 'undelivered', id: 'u1' }, { type: 'undelivered', id: 'none' });
      expect(t.log[0]).toMatchObject({ queued: false, undelivered: true });
    });

    it("shows a message this page sends at once, and takes the server's event for it as the same one", () => {
      const t = new Transcript();
      t.outgoing('n1', 'Hi', [], ['a.txt']);
      const mine = t.log[0] as YouRecord;
      expect(mine).toMatchObject({ text: 'Hi', files: ['a.txt'], sending: true });
      expect(mine.images).toBeUndefined();
      t.handle({ type: 'user', text: 'Hi', nonce: 'n1', id: 'u1', queued: true });
      expect(t.log).toEqual([mine]);
      expect(mine).toMatchObject({ sending: false, queued: true });
      t.handle({ type: 'sent', id: 'u1' });
      expect(mine.queued).toBe(false);
    });

    it('marks a message that could not be sent, sends it again, or takes it back', () => {
      const t = new Transcript();
      t.outgoing('n1', 'Hi', [], []);
      const mine = t.log[0] as YouRecord;
      t.sendFailed('n1', 'offline');
      expect(mine).toMatchObject({ sending: false, failed: 'offline' });
      t.sendFailed('n1', null);
      expect(mine).toMatchObject({ sending: true, failed: undefined });
      t.unsend('n1');
      expect(t.log).toEqual([mine]);  // not while it is on its way
      t.sendFailed('n1', 'offline');
      t.unsend('n1');
      expect(t.log).toEqual([]);
    });

    it("keeps what was not yet sent at the end of a restored column, and draws the server's for what was", () => {
      const t = new Transcript();
      t.outgoing('n1', 'Delivered', [], []);
      t.outgoing('n2', 'Pending', [], []);
      t.restore(snapshot({ events: [{ type: 'user', text: 'Delivered', nonce: 'n1' }, { type: 'text', id: 'a', text: 'ok' }] }));
      expect(t.log.map(r => (r as YouRecord).text)).toEqual(['Delivered', 'ok', 'Pending']);
      expect(t.log[0]).not.toHaveProperty('nonce');
      expect((t.log[2] as YouRecord).sending).toBe(true);
    });
  });

  describe('restore', () => {
    it('draws the whole session anew from a snapshot, nothing left streaming', () => {
      const t = fed({ type: 'text', id: 'old', text: 'gone' }, { type: 'exit', code: 0 });
      t.restore(snapshot({
        events: [{ type: 'boot', text: 'up' }, { type: 'delta', id: 'b', text: 'half' }],
        info: { model: 'opus' }, todos: [{ text: 'a', status: 'active' }], tasks: [{ id: 't' }], status: 'working', ready: false,
      }));
      expect(t.over).toBeNull();
      expect(t.log).toMatchObject([{ kind: 'say', text: 'half', streaming: false }]);
      expect(t.boot).toEqual({ text: 'up\n', last: 'up' });
      expect([t.info, t.todos, t.tasks, t.status, t.ready, t.wantsFollow])
        .toEqual([{ model: 'opus' }, [{ text: 'a', status: 'active' }], [{ id: 't' }], 'working', false, true]);
    });

    it('restores its side chats, each settled at the state the server kept', () => {
      const t = new Transcript();
      t.restore(snapshot({ sides: [{ id: 's', title: 'Why?', state: 'working', events: [{ type: 'user', text: 'Why?' }, { type: 'delta', id: 'd', text: 'Because' }] }] }));
      const side = t.sides.get('s')!;
      expect(side.status).toBe('working');
      expect(side.log).toMatchObject([{ kind: 'you', text: 'Why?' }, { kind: 'say', text: 'Because', streaming: false }]);
      expect(t.log).toEqual([]);
    });
  });

  describe('side chats', () => {
    it("keeps a side chat's events apart from the conversation, and forgets it once closed", () => {
      const t = fed({ type: 'user', text: 'What now?', side: 's' }, { type: 'text', id: 'a', text: 'This', side: 's' });
      expect(t.log).toEqual([]);
      const side = t.sides.get('s')!;
      expect(side.status).toBe('idle');
      expect(side.title).toBe('What now?');
      expect(kinds(side)).toEqual(['you', 'say']);
      t.handle({ type: 'side-closed', side: 's' });
      expect(t.sides.has('s')).toBe(false);
    });

    it('settles the side chats when the session ends', () => {
      const t = fed({ type: 'status', state: 'working', side: 's' }, { type: 'tool', id: '1', name: 'Read', side: 's' }, { type: 'exit', code: 0 });
      const side = t.sides.get('s')!;
      expect(side.status).toBe('idle');
      expect((side.log[0] as ToolsRecord).list[0] as ToolRecord).toMatchObject({ done: true, error: true });
    });
  });

  it("gives its tool calls, subagents' too, in the conversation's order, with what went in and came back (WEB-282)", () => {
    const t = fed(
      { type: 'tool', id: 't1', name: 'Bash', input: { command: 'ls' } },
      { type: 'tool', id: 't2', name: 'Task', input: { prompt: 'look' } },
      { type: 'tool', id: 't3', name: 'Read', input: { file_path: 'a' }, parent: 't2' },
      { type: 'result', id: 't3', output: 'inside\n' },
      { type: 'result', id: 't1', output: 'a b', error: true },
    );
    expect(t.toolCalls()).toEqual([
      { id: 't1', name: 'Bash', input: { command: 'ls' }, output: 'a b', error: true, done: true },
      { id: 't2', name: 'Task', input: { prompt: 'look' }, output: '', error: false, done: false },
      { id: 't3', name: 'Read', input: { file_path: 'a' }, output: 'inside', error: false, done: true },
    ]);
    t.restore(snapshot({ events: [{ type: 'tool', id: 'u1', name: 'shell', output: 'x', done: true }] }));
    expect(t.toolCalls().map(c => c.id)).toEqual(['u1']);
  });
});
