import { beforeEach, describe, expect, it, vi } from 'vitest';
import * as server from '@ui/api/sessions';

// Each call as the server sees it: method, path and body.
let calls: [string, string, unknown][];
let answer: unknown;

beforeEach(() => {
  calls = [];
  answer = {};
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : init?.body;
    calls.push([init?.method ?? 'GET', path, body]);
    return typeof answer === 'function' ? (answer as () => Response)() : new Response(JSON.stringify(answer));
  }));
});

describe('sessions', () => {
  it('reads the state and a project', async () => {
    await server.getState();
    await server.getProject('my project');
    expect(calls).toEqual([['GET', '/api/state', undefined], ['GET', '/api/projects/my%20project', undefined]]);
  });

  it('starts, stops and deletes sessions, and asks what deleting one may tidy', async () => {
    await server.startSession({ project: 'demo', kind: 'run', task: 'Fix it' });
    await server.stopSession('a/b');
    await server.getOffers('ab12');
    await server.deleteSession('ab12', ['pr/1']);
    expect(calls).toEqual([
      ['POST', '/api/sessions', { project: 'demo', kind: 'run', task: 'Fix it' }],
      ['POST', '/api/sessions/a%2Fb/stop', undefined],
      ['GET', '/api/sessions/ab12/cleanup-offers', undefined],
      ['DELETE', '/api/sessions/ab12', { tidy: ['pr/1'] }],
    ]);
  });

  it("talks to a session's chat", async () => {
    expect(server.eventsUrl('ab12')).toBe('/api/sessions/ab12/events');
    await server.sendPrompt('ab12', 'hi', undefined, undefined, 'n1');
    await server.sendAnswer('ab12', 'q/1', { answers: { Which: 'A' } });
    await server.sendAnswer('ab12', 'q2', { cancel: true });
    await server.interruptSession('ab12');
    await server.interruptSession('ab12', 's1');
    await server.chooseModel('ab12', 'opus');
    await server.chooseEffort('ab12', 'high');
    await server.stopTask('ab12', 't 1');
    await server.backgroundTask('ab12', 'call1');
    expect(calls).toEqual([
      ['POST', '/api/sessions/ab12/messages', { text: 'hi', nonce: 'n1' }],
      ['POST', '/api/sessions/ab12/questions/q%2F1/answer', { answers: { Which: 'A' } }],
      ['POST', '/api/sessions/ab12/questions/q2/answer', { cancel: true }],
      ['POST', '/api/sessions/ab12/interrupt', undefined],
      ['POST', '/api/sessions/ab12/sides/s1/interrupt', undefined],
      ['PUT', '/api/sessions/ab12/model', { id: 'opus' }],
      ['PUT', '/api/sessions/ab12/effort', { level: 'high' }],
      ['DELETE', '/api/sessions/ab12/tasks/t%201', undefined],
      ['POST', '/api/sessions/ab12/calls/call1/background', undefined],
    ]);
  });

  it('opens a side chat or asks in one, and gives its id; and closes it', async () => {
    answer = { id: 's9' };
    expect(await server.askSide('ab12', null, 'why?')).toBe('s9');
    expect(await server.askSide('ab12', 's9', 'and?')).toBe('s9');
    await server.closeSide('ab12', 's9');
    expect(calls).toEqual([
      ['POST', '/api/sessions/ab12/sides', { text: 'why?' }],
      ['POST', '/api/sessions/ab12/sides/s9/messages', { text: 'and?' }],
      ['DELETE', '/api/sessions/ab12/sides/s9', undefined],
    ]);
  });

  it("gives what a plugin's command says about a session's run", async () => {
    answer = { result: [{ path: 'a' }] };
    expect(await server.askPlugin('ab12', 'cloner', 'changes')).toEqual([{ path: 'a' }]);
    expect(calls[0]![1]).toBe('/api/sessions/ab12/plugins/cloner/commands/changes');
    await server.askPlugin('ab12', 'cloner', 'diff', 'a b/&c.ts');
    expect(calls[1]![1]).toBe('/api/sessions/ab12/plugins/cloner/commands/diff?arg=a%20b%2F%26c.ts');
  });

  it("reads and saves a project's settings, and adds and deletes projects", async () => {
    await server.getConfig('demo');
    await server.saveConfig('demo', { agent: 'an-agent' });
    await server.addProject('demo', 'git@x:y.git', 'work');
    await server.deleteProject('demo');
    expect(calls).toEqual([
      ['GET', '/api/projects/demo/config', undefined],
      ['PUT', '/api/projects/demo/config', { agent: 'an-agent' }],
      ['POST', '/api/projects', { name: 'demo', repo: 'git@x:y.git', group: 'work' }],
      ['DELETE', '/api/projects/demo', undefined],
    ]);
  });

  it('reads and saves the authentications, and stores or deletes their files', async () => {
    const file = new Blob(['key']);
    await server.getAuth();
    await server.saveAuth({ work: {} });
    await server.putAuthFile('work', 'key file', file);
    await server.putAuthFile('work', 'key', null);
    expect(calls).toEqual([
      ['GET', '/api/auth', undefined],
      ['PUT', '/api/auth', { work: {} }],
      ['PUT', '/api/auth/work/files/key%20file', file],
      ['DELETE', '/api/auth/work/files/key', undefined],
    ]);
  });

  it("asks the server what it runs, and signs an agent in on it", async () => {
    await server.getServer();
    const said: unknown[] = [];
    const heard = { building: (text: string) => void said.push(text), link: (url: string, code?: string) => void said.push([url, code]) };
    const steps = [{ building: 'Step 1\n' }, { building: 'Step 2' }, { url: 'https://x' }].map(step => JSON.stringify(step)).join('\n');
    answer = () => new Response(steps.replace('}\n', '}\n\n'));
    expect(await server.startSignIn('an-agent', heard, new AbortController().signal)).toBe('');
    expect(said).toEqual(['Step 1\n', 'Step 2', ['https://x', undefined]]);
    answer = () => new Response(JSON.stringify({ building: 'x' }) + '\n' + JSON.stringify({ error: 'the image was not built' }) + '\n');
    await expect(server.startSignIn('an-agent', heard, new AbortController().signal)).rejects.toThrow('the image was not built');
    answer = () => new Response('');
    await expect(server.startSignIn('an-agent', heard, new AbortController().signal)).rejects.toThrow('start it again');
    // One that shows a code is through once the server says so (WEB-344).
    answer = () => new Response(JSON.stringify({ url: 'https://x', code: 'AB-CD' }) + '\n');
    await expect(server.startSignIn('an-agent', heard, new AbortController().signal)).rejects.toThrow('before the sign-in was through');
    expect(said.at(-1)).toEqual(['https://x', 'AB-CD']);
    answer = () => new Response(JSON.stringify({ url: 'https://x', code: 'AB-CD' }) + '\n' + JSON.stringify({ warning: 'its hook failed' }) + '\n');
    expect(await server.startSignIn('an-agent', heard, new AbortController().signal)).toBe('its hook failed');
    answer = {};
    await server.sendSignInCode('an-agent', '1234');
    await server.getSignInStatus('an-agent');
    expect(calls).toEqual([
      ['GET', '/api/server', undefined],
      ...Array(5).fill(['POST', '/api/agents/an-agent/sign-in/start', undefined]),
      ['POST', '/api/agents/an-agent/sign-in', { code: '1234' }],
      ['GET', '/api/agents/an-agent/sign-in-status', undefined],
    ]);
  });

  it("asks for the sandbox's own identity at Google, registers it, and has it checked", async () => {
    answer = {};
    await server.getGoogle();
    await server.registerWithGoogle('projects/1');
    await server.newSigningKey();
    await server.checkAtGoogle('cloud');
    await server.goOverToNewKey('cloud');
    expect(calls).toEqual([
      ['GET', '/api/google', undefined], ['PUT', '/api/google', { provider: 'projects/1' }], ['POST', '/api/google/keys', undefined],
      ['POST', '/api/google/checks', { entry: 'cloud' }], ['POST', '/api/google/change', { entry: 'cloud' }],
    ]);
  });
});
