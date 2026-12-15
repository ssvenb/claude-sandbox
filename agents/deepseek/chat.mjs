#!/usr/bin/env node
// Chat bridge (runs as 'node', started by launch.sh; DeepSeek Harness has no terminal interface, so
// this is its only one): `dsh --profile acp` driven over the Agent Client Protocol, speaking the
// sandbox's chat events on stdio (src/services/sandbox/container/chat-wire.mjs). dsh's ACP agent
// reports each message once it is committed, not as it streams, so a block arrives whole.

import { spawn, spawnSync } from 'node:child_process';
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { Readable, Writable } from 'node:stream';

const lib = process.env.SANDBOX_LIB || '/usr/local/lib/sandbox';
const { emit, clip, commands, images, attach } = await import(`${lib}/services/sandbox/container/chat-wire.mjs`);
const { sdk, executable } = await import(`${lib}/services/agent/container/chat-bridge.mjs`);

const fail = text => emit({ type: 'notice', level: 'error', text });
const cli = await executable('dsh', process.env.DSH_CLI_PATH).catch(e => { fail(e.message); process.exit(1); });

emit({ type: 'hello', agent: 'deepseek' });
const acp = await sdk('@agentclientprotocol/sdk');

const cwd = process.cwd();
const home = process.env.DSH_HOME || `${process.env.HOME}/.dsh`;
const saved = `${home}/sandbox-session`;  // the run's conversation, for a resumed run (agent.py keeps ~/.dsh)
const wanted = process.env.DEEPSEEK_MODEL || 'deepseek-v4-pro';

// The plugins' MCP servers, as ACP takes them: dsh wants each command as an absolute path.
const which = name => name.startsWith('/') ? name
  : spawnSync('sh', ['-c', 'command -v "$1"', 'sh', name], { encoding: 'utf8' }).stdout?.trim() || name;
const mcpServers = Object.entries(JSON.parse(process.env.AGENT_MCP_SERVERS || '{}')).map(([name, s]) => ({
  name, command: which(s.command), args: s.args || [],
  env: Object.entries(s.env || {}).map(([name, value]) => ({ name, value: String(value) })) }));

// ---- what dsh says, as chat events ------------------------------------------------------------

let context, turnStarted = 0, options = [], offered = [];
const text = content => (content || []).map(c => c.content?.text ?? c.text ?? '').join('');

function update(u) {
  switch (u.sessionUpdate) {
    case 'agent_message_chunk':
      if (u.content?.type === 'text') emit({ type: 'delta', id: u.messageId, kind: 'text', text: u.content.text });
      break;
    case 'agent_thought_chunk':
      emit({ type: 'delta', id: `${u.messageId}:thinking`, kind: 'thinking', text: u.content?.text ?? '' });
      break;
    case 'tool_call':
      emit({ type: 'tool', id: u.toolCallId, name: u.title, input: u.rawInput ?? {} });
      break;
    case 'tool_call_update':
      if (u.status === 'completed' || u.status === 'failed')
        emit({ type: 'result', id: u.toolCallId, error: u.status === 'failed', output: clip(text(u.content)) });
      break;
    case 'usage_update':
      context = { used: u.used, max: u.size };
      break;
    case 'plan':
      emit({ type: 'todos', items: u.entries.map(e => ({ text: e.content,
        status: { in_progress: 'active', completed: 'done' }[e.status] || 'pending' })) });
      break;
    case 'config_option_update':
      describe(u.configOptions);
      break;
    // Its slash commands and skills, which the composer offers (WEB-80); a prompt starting with one runs it.
    case 'available_commands_update':
      offered = (u.availableCommands || []).map(c => ({ name: c.name, description: c.description || '', hint: c.input?.hint || '' }));
      describe();
      break;
  }
}

// ---- dsh ----------------------------------------------------------------------------------------

const child = spawn(cli, ['--profile', 'acp'], { cwd, stdio: ['pipe', 'pipe', 'inherit'] });
let stopping = false;
child.on('error', e => { fail(`DeepSeek Harness did not start: ${e.message}`); process.exit(1); });
child.on('exit', code => {
  if (stopping) return;
  fail(`DeepSeek Harness stopped (exit ${code}).`);
  process.exit(1);
});
let conn, sessionId, version;
try {
  conn = new acp.ClientSideConnection(() => ({
    sessionUpdate: async ({ update: u }) => update(u),
    // The sandbox is the boundary, not the prompts (danger-full-access asks none anyway).
    requestPermission: async ({ options }) => ({ outcome: { outcome: 'selected',
      optionId: (options.find(o => o.kind?.startsWith('allow')) || options[0]).optionId } }),
  }), acp.ndJsonStream(Writable.toWeb(child.stdin), Readable.toWeb(child.stdout)));
  version = (await conn.initialize({ protocolVersion: acp.PROTOCOL_VERSION, clientCapabilities: {} })).agentInfo?.version;
  let opened;
  if (process.env.RESUME === '1') {
    try {
      sessionId = readFileSync(saved, 'utf8').trim();
      opened = await conn.resumeSession({ sessionId, cwd, mcpServers });
    } catch {
      opened = null;  // none saved, or dsh no longer has it: the run starts a new conversation
    }
  }
  if (!opened) {
    opened = await conn.newSession({ cwd, mcpServers });
    sessionId = opened.sessionId;
    mkdirSync(home, { recursive: true });
    writeFileSync(saved, sessionId);
    options = opened.configOptions || [];
    const model = choices('model').find(c => modelId(c.id) === wanted || c.name === wanted);
    if (!model) emit({ type: 'notice', level: 'warning', text: `DeepSeek Harness offers no model ${wanted}.` });
    else if (model.id !== current('model')) opened = await conn.setSessionConfigOption({ sessionId, configId: 'model', value: model.id });
  }
  describe(opened.configOptions);
} catch (e) {
  fail(`DeepSeek Harness did not start: ${e.message}`);
  process.exit(1);
}

// Its models and efforts are config options; a model's value is the JSON of [provider, model].
function modelId(value) {
  try { return JSON.parse(value)[1]; } catch { return value; }
}
function choices(id) {
  const option = options.find(o => o.id === id);
  return (option?.options || []).flatMap(o => o.options || [o]).map(o => ({ id: o.value, name: o.name, description: o.description || '' }));
}
function current(id) {
  return options.find(o => o.id === id)?.currentValue;
}

// What it runs on, the models and efforts it offers (the composer's dropdowns, WEB-213, WEB-214) and its commands (WEB-80).
function describe(configOptions) {
  options = configOptions || options;
  emit({ type: 'ready', agent: 'deepseek', version, model: current('model'), models: choices('model'),
         effort: current('reasoning_effort') || '', efforts: choices('reasoning_effort').map(c => c.id), commands: offered });
}
emit({ type: 'status', state: 'idle' });

// One prompt at a time, as dsh takes them; each a turn.
let queue = Promise.resolve();
const set = (configId, value) => conn.setSessionConfigOption({ sessionId, configId, value }).then(r => describe(r.configOptions));

// A model or an effort: a pick in the composer, start_session's effort, or what a resumed run last
// ran with (WEB-216, SET-75). One it no longer offers leaves it on the model it started on (WEB-219).
let picks = Promise.resolve();
async function pick(c) {
  if (c.type === 'model' && typeof c.id === 'string') {
    // By its id, or by its name as a role names it (what a resumed run started on).
    const listed = choices('model'), found = listed.find(m => m.id === c.id || modelId(m.id) === c.id || m.name === c.id);
    if (listed.length && !found) {
      emit({ type: 'notice', level: 'warning', text: `The model ${modelId(c.id)} is no longer offered: this session runs on ${modelId(current('model'))}.` });
      emit({ type: 'model', id: current('model') });
      return;
    }
    const id = found?.id ?? c.id;
    if (id !== current('model')) await set('model', id);
    emit({ type: 'model', id });
  } else if (c.type === 'effort' && typeof c.level === 'string') {
    const efforts = choices('reasoning_effort').map(e => e.id);
    if (efforts.length && !efforts.includes(c.level)) {
      emit({ type: 'notice', level: 'warning', text: `DeepSeek Harness offers no reasoning effort ${c.level}.` });
      return;
    }
    await set('reasoning_effort', c.level);
    emit({ type: 'effort', level: c.level });
  }
}

await commands(async c => {
  if (c.type === 'prompt' && typeof c.text === 'string') {
    if (images(c).length) emit({ type: 'notice', level: 'warning', text: 'DeepSeek Harness takes no pictures over ACP: they were left out.' });
    const prompt = [{ type: 'text', text: await attach(c) }];
    queue = queue.then(async () => {
      emit({ type: 'status', state: 'working' });
      turnStarted = Date.now();
      try {
        const { stopReason } = await conn.prompt({ sessionId, prompt });
        if (!['end_turn', 'cancelled'].includes(stopReason)) emit({ type: 'notice', level: 'warning', text: `The turn ended: ${stopReason}.` });
      } catch (e) {
        fail(e.message);
      }
      emit({ type: 'turn', duration: Date.now() - turnStarted, context });
      emit({ type: 'status', state: 'idle' });
    });
  } else if (c.type === 'interrupt') {
    await conn.cancel({ sessionId });
  } else if (c.type === 'model' || c.type === 'effort') {
    await (picks = picks.catch(() => {}).then(() => pick(c)));  // in the order they came: an effort after its model
  }
});

await queue;
stopping = true;
child.kill();
process.exit(0);
