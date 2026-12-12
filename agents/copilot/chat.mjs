#!/usr/bin/env node
// Chat bridge (runs as 'node', started by launch.sh when the session is a web chat): Copilot CLI
// through the GitHub Copilot SDK instead of its TUI, speaking the sandbox's chat events on stdio
// (src/services/sandbox/container/chat-wire.mjs). The SDK drives the same `copilot` runtime the terminal would, over
// JSON-RPC, with its sessions, tools, skills and slash commands; only the screen is ours.

const lib = process.env.SANDBOX_LIB || '/usr/local/lib/sandbox';
const { emit, clip, commands, questions, images, attach } = await import(`${lib}/services/sandbox/container/chat-wire.mjs`);
const { sdk, executable } = await import(`${lib}/services/agent/container/chat-bridge.mjs`);

// The agent's CLI; without one, the page is told and the bridge ends.
const cli = (name, given) => executable(name, given).catch(e => {
  emit({ type: 'notice', level: 'error', text: e.message });
  process.exit(1);
});

emit({ type: 'hello', agent: 'copilot' });
const { CopilotClient, RuntimeConnection, approveAll } = await sdk('@github/copilot-sdk');

const cwd = process.cwd();
// The same session launch.sh names for the TUI, so a run resumes in either.
const name = `sandbox-${process.env.RUN_ID}`;
const briefing = process.env.AGENT_PROMPT || '';
const mcpServers = process.env.AGENT_MCP_SERVERS && Object.fromEntries(Object.entries(JSON.parse(process.env.AGENT_MCP_SERVERS))
  .map(([name, server]) => [name, { type: 'local', tools: ['*'], ...server }]));
const asking = questions();
const fail = text => emit({ type: 'notice', level: 'error', text });

// ---- what Copilot says, as chat events --------------------------------------------------------

let context = null, turnStarted = 0, model = null, replaying = false;
const json = v => { try { return typeof v === 'string' ? JSON.parse(v) : v; } catch { return v; } };

function on(event) {
  const d = event.data || {}, parent = d.parentToolCallId || undefined;
  switch (event.type) {
    case 'user.message':
      // What the host adds in a tag (a resumed run told to carry on) is not the user's.
      if (replaying && !/^\s*<[a-z-]+>/.test(d.content || '')) emit({ type: 'user', text: d.content });
      break;
    case 'assistant.message_delta':
      emit({ type: 'delta', id: d.messageId, kind: 'text', text: d.deltaContent, parent });
      break;
    case 'assistant.message':
      if (d.content) emit({ type: 'text', id: d.messageId, kind: 'text', text: d.content, parent });
      break;
    case 'assistant.reasoning_delta':
      emit({ type: 'delta', id: d.reasoningId, kind: 'thinking', text: d.deltaContent });
      break;
    case 'assistant.reasoning':
      if (d.content) emit({ type: 'text', id: d.reasoningId, kind: 'thinking', text: d.content });
      break;
    case 'tool.execution_start':
      emit({ type: 'tool', id: d.toolCallId, name: d.toolName, title: d.toolTitle, input: json(d.arguments) ?? {}, parent });
      break;
    case 'tool.execution_partial_result':
      emit({ type: 'result', id: d.toolCallId, output: clip(d.partialOutput), partial: true });
      break;
    case 'tool.execution_complete':
      emit({ type: 'result', id: d.toolCallId, error: !d.success,
             output: clip(d.success ? d.result?.detailedContent ?? d.result?.content ?? '' : d.error?.message ?? 'The tool failed.') });
      break;
    case 'assistant.turn_start':
      if (!replaying) {
        turnStarted ||= Date.now();
        emit({ type: 'status', state: 'working' });
      }
      break;
    case 'session.idle':
      if (!replaying) {
        asking.drop();
        emit({ type: 'turn', duration: turnStarted ? Date.now() - turnStarted : undefined, context });
        turnStarted = 0;
        emit({ type: 'status', state: 'idle' });
      }
      break;
    case 'session.usage_info':
      context = { used: d.currentTokens, max: d.tokenLimit };
      break;
    case 'session.model_change':
      emit({ type: 'model', id: model = d.newModel });
      break;
    case 'session.todos_changed':
      if (!replaying) todos();
      break;
    case 'session.error':
      if (!replaying) fail(d.message);
      break;
    case 'session.warning':
      if (!replaying) emit({ type: 'notice', level: 'warning', text: d.message });
      break;
    case 'session.compaction_start':
      if (!replaying) emit({ type: 'notice', level: 'info', text: 'Compacting the conversation…' });
      break;
    case 'session.compaction_complete':
      if (!replaying) emit({ type: 'notice', level: 'info', text: 'Conversation compacted.' });
      break;
    case 'commands.changed':
      if (!replaying) describe();
      break;
  }
}

async function todos() {
  try {
    const { rows } = await session.rpc.plan.readSqlTodos();
    emit({ type: 'todos', items: rows.map(r => ({ text: r.title || r.description || r.id,
      status: { in_progress: 'active', done: 'done', completed: 'done' }[r.status] || 'pending' })) });
  } catch {}
}

// ---- the session ------------------------------------------------------------------------------

const client = new CopilotClient({ connection: RuntimeConnection.forStdio({
  path: await cli('copilot', process.env.COPILOT_CLI_PATH) }) });

const config = {
  streaming: true,
  workingDirectory: cwd,
  // The briefing is context, not a task: it belongs in the system prompt, where it costs no turn.
  ...(briefing && { systemMessage: { mode: 'append', content: briefing } }),
  // The plugins' MCP servers, as launch.sh hands them the terminal's Copilot.
  ...(mcpServers && { mcpServers }),
  // The sandbox is the boundary, not the prompts: as `copilot --allow-all`.
  onPermissionRequest: approveAll,
  onUserInputRequest: async request => {
    const choices = request.choices || [];
    const answers = await asking.ask([{ question: request.question, header: '', multi: false,
      freeform: request.allowFreeform !== false, options: choices.map(label => ({ label, description: '' })) }]);
    const answer = answers ? String(Object.values(answers)[0] ?? '') : 'The user dismissed the question without answering.';
    return { answer, wasFreeform: !choices.includes(answer) };
  },
  onExitPlanModeRequest: async request => {
    const answers = await asking.ask([{ question: request.summary || 'Go ahead with this plan?', header: 'Plan',
      plan: request.planContent, multi: false, freeform: true,
      options: (request.actions || []).map(label => ({ label, description: label === request.recommendedAction ? 'Recommended' : '' })) }]);
    const said = answers && String(Object.values(answers)[0] ?? '');
    if (said && (request.actions || []).includes(said)) return { approved: true, selectedAction: said };
    return { approved: false, ...(said && { feedback: said }) };
  },
  onEvent: on,
};

let session;
try {
  await client.start();
  if (process.env.RESUME === '1') {
    try {
      replaying = true;  // its history arrives through getEvents below, not as live events
      session = await client.resumeSession(name, config);
      for (const event of await session.getEvents()) on(event);
    } catch {
      session = null;  // no session by that name: the run starts a new conversation
    }
    replaying = false;
  }
  session ||= await client.createSession({ ...config, sessionId: name, name });
} catch (e) {
  fail(`Copilot CLI did not start: ${e.message}`);
  process.exit(1);
}

// What it runs on and can do: its model and effort, the models it offers and each one's efforts (the
// composer's dropdowns, WEB-213, WEB-214: the efforts follow the model), its commands and skills.
let listed = [];
const effortsOf = id => listed.find(m => m.id === id)?.supportedReasoningEfforts || [];
async function describe() {
  const [status, models, list, current] = await Promise.all([
    client.getStatus().catch(() => ({})),
    client.listModels().catch(e => (emit({ type: 'notice', level: 'warning', text: `Could not list Copilot's models: ${e.message}` }), [])),
    session.rpc.commands.list({ includeBuiltins: true, includeSkills: true }).catch(() => ({ commands: [] })),
    session.rpc.model.getCurrent().catch(() => ({})),
  ]);
  listed = models;
  model = current.modelId || model;
  const info = models.find(m => m.id === model);
  emit({
    type: 'ready', agent: 'copilot', version: status.version, model,
    effort: current.reasoningEffort || info?.defaultReasoningEffort || '', efforts: effortsOf(model),
    models: models.map(m => ({ id: m.id, name: m.name, description: m.billing?.multiplier != null ? `${m.billing.multiplier}× premium requests` : '',
                               efforts: m.supportedReasoningEfforts || [] })),
    commands: (list.commands || []).map(c => ({ name: c.name, description: c.description, hint: c.input?.hint || '' })),
  });
}
await describe();
emit({ type: 'status', state: 'idle' });

// A slash command is the runtime's to run; what it answers decides what happens next.
async function slash(text) {
  const [, command, input = ''] = /^\/(\S+)\s*([\s\S]*)$/.exec(text);
  const done = await session.rpc.commands.invoke({ name: command, ...(input && { input }) });
  if (done.kind === 'text') emit({ type: 'text', id: `c${Date.now()}`, kind: 'text', text: done.markdown ? done.text : '```\n' + done.text + '\n```' });
  else if (done.kind === 'agent-prompt') await session.send({ prompt: done.prompt, displayPrompt: done.displayPrompt });
  else if (done.kind === 'completed') emit({ type: 'notice', level: 'info', text: done.message || `/${command} done.` });
  else if (done.kind === 'set-model' && done.model) await session.setModel(done.model);
  else emit({ type: 'notice', level: 'warning', text: `/${command} needs Copilot's terminal interface.` });
  if (done.kind !== 'agent-prompt') emit({ type: 'status', state: 'idle' });
}

// A model or an effort: a pick in the composer, start_session's effort, or what a resumed run last
// ran with (WEB-216, SET-54). One it no longer offers leaves it on the model it started on (WEB-219).
let picks = Promise.resolve();
async function pick(c) {
  if (c.type === 'model' && typeof c.id === 'string') {
    if (listed.length && !listed.some(m => m.id === c.id)) {
      emit({ type: 'notice', level: 'warning', text: `The model ${c.id} is no longer offered: this session runs on ${model}.` });
      emit({ type: 'model', id: model });
      return;
    }
    await session.setModel(c.id);
    emit({ type: 'model', id: model = c.id });
    // Its efforts are the model's: the one it runs at now, for the dropdown that follows the model.
    const current = await session.rpc.model.getCurrent().catch(() => ({}));
    const info = listed.find(m => m.id === model);
    emit({ type: 'effort', level: current.reasoningEffort || info?.defaultReasoningEffort || '' });
  } else if (c.type === 'effort' && typeof c.level === 'string') {
    const efforts = effortsOf(model);
    if (listed.some(m => m.id === model) && !efforts.includes(c.level)) {
      emit({ type: 'notice', level: 'warning', text: `The model ${model} offers no reasoning effort ${c.level}${efforts.length ? ` (it offers: ${efforts.join(', ')})` : ''}.` });
      return;
    }
    await session.rpc.model.setReasoningEffort({ reasoningEffort: c.level });
    emit({ type: 'effort', level: c.level });
  }
}

await commands(async c => {
  if (c.type === 'prompt' && typeof c.text === 'string') {
    emit({ type: 'status', state: 'working' });
    turnStarted ||= Date.now();
    try {
      if (/^\/\S/.test(c.text)) await slash(c.text);
      else {
        const attachments = images(c).map((p, i) => ({ type: 'blob', data: p.data, mimeType: p.type, displayName: `image ${i + 1}` }));
        await session.send({ prompt: await attach(c), ...(attachments.length && { attachments }) });
      }
    } catch (e) {
      fail(e.message);
      emit({ type: 'status', state: 'idle' });
    }
  } else if (c.type === 'interrupt') {
    asking.drop();
    await session.abort();
  } else if (c.type === 'answer') {
    asking.answer(c);
  } else if (c.type === 'model' || c.type === 'effort') {
    await (picks = picks.catch(() => {}).then(() => pick(c)));  // in the order they came: an effort after its model
  }
});

await session.disconnect().catch(() => {});
await client.stop().catch(() => {});
process.exit(0);
