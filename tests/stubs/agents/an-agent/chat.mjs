// The stand-in's chat bridge: the sandbox's chat events on stdio (chat-wire.mjs), with no agent behind it. It answers each prompt with its text.
const lib = process.env.SANDBOX_LIB || '/usr/local/lib/sandbox';
const { emit, commands } = await import(`${lib}/services/sandbox/container/chat-wire.mjs`);

const models = [{ id: 'large', name: 'Large', efforts: ['low', 'high'] }, { id: 'small', name: 'Small' }];
let turn = 0, model = process.env.AN_AGENT_MODEL || 'large';

emit({ type: 'hello', agent: 'an-agent' });
emit({ type: 'ready', agent: 'an-agent', version: '1.0.0', model, commands: [], models, efforts: ['low', 'high'] });
emit({ type: 'status', state: 'idle' });

commands(command => {
  if (command.type === 'prompt') {
    emit({ type: 'status', state: 'working' });
    emit({ type: 'text', id: `answer-${++turn}`, kind: 'text', text: `You said: ${command.text}` });
    emit({ type: 'turn', duration: 1 });
    emit({ type: 'status', state: 'idle' });
  } else if (command.type === 'model') {
    if (!models.some(m => m.id === command.id)) emit({ type: 'notice', level: 'warning', text: `There is no model ${command.id}: it stays on ${model}.` });
    else emit({ type: 'model', id: model = command.id });
  }
});
